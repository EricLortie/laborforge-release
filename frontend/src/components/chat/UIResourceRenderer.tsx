/**
 * UIResourceRenderer — LaborForge wrapper around @mcp-ui/client's
 * UIResourceRenderer. Consumes MCP Apps (SEP-1865 / MCP-UI) resources
 * emitted by tools and renders them inline in the chat.
 *
 * Three content types are supported by the upstream SDK:
 *
 * 1. `text/html` — sandboxed iframe srcdoc.
 * 2. `text/uri-list` — sandboxed iframe with external URL src.
 * 3. `application/vnd.mcp-ui.remote-dom+javascript; framework=react` —
 *    remote-DOM (Shopify). Server ships JS that builds a component tree
 *    out of `ui-*` tag names; that tree is serialized from a Worker
 *    (inside a sandboxed iframe) and replayed in the host as real MUI
 *    components via our `laborforgeMuiLibrary` mapping. See
 *    [mcpUiLibrary.ts](./mcpUiLibrary.ts) for the MUI bindings and the
 *    security allowlist for props/events.
 *
 * Source of resource content — two paths supported:
 *
 *   (a) INLINE. Tool result carries the resource directly at
 *       `_meta.ui.content = { uri, mimeType, text | blob }` or
 *       `_meta.ui.content = { uri, mimeType, script, framework }` for
 *       remote-dom convenience. Nothing to fetch. This is the path the
 *       demo tool uses and the one we recommend for small UIs.
 *
 *   (b) DEREFERENCED. Tool result carries only a URI at
 *       `_meta.ui.resourceUri`. For HTML components served via the
 *       legacy UI resource manager, the frontend hits
 *       `/mcp/{server}/ui/{component_name}` (proxied by the API) to
 *       get the HTML body, then wraps it in a resource object for the
 *       upstream renderer.
 *
 *   A proper MCP `resources/read` path (Phase 2) is tracked in
 *   docs/architecture/mcp-tracking.md and will replace (b) once the
 *   frontend has a persistent MCP client session.
 */

import React, { useCallback, useEffect, useMemo, useState } from 'react'
import { Alert, AlertTitle, Box, CircularProgress, Typography } from '@mui/material'
import { UIResourceRenderer as McpUiResourceRenderer } from '@mcp-ui/client'
import {
  laborforgeMuiLibrary,
  laborforgeRemoteElements,
} from './mcpUiLibrary'
import {
  useUIActionDispatcher,
  useUIResourceGate,
  type ResourceGate,
  type UIActionDispatcher,
} from '../../contexts/UIActionContext'
import { readResource as readMcpResource } from '../../services/mcpResourceClient'

// ---------------------------------------------------------------------------
// ErrorBoundary — isolates the upstream Remote-DOM renderer
// ---------------------------------------------------------------------------
//
// The MCP-UI client component spins up a Worker-in-iframe sandbox, loads
// remote JS, and runs LangGraph-style receiver replay. Any of those steps
// can throw (bad script, CSP block, Worker init failure, version mismatch).
// Without a boundary, a throw inside that subtree unmounts the message
// ancestor and takes the whole conversation UI with it.

interface UIResourceErrorBoundaryState {
  error: Error | null
}

class UIResourceErrorBoundary extends React.Component<
  { children: React.ReactNode; resourceUri?: string },
  UIResourceErrorBoundaryState
> {
  state: UIResourceErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): UIResourceErrorBoundaryState {
    return { error }
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    // eslint-disable-next-line no-console
    console.error(
      '[UIResourceRenderer] Remote-DOM render failed',
      { resourceUri: this.props.resourceUri, error, info },
    )
  }

  render() {
    if (this.state.error) {
      return (
        <Alert severity="warning" variant="outlined" sx={{ my: 1 }}>
          <AlertTitle>UI resource failed to render</AlertTitle>
          <Typography variant="caption" component="div" sx={{ opacity: 0.85 }}>
            {this.props.resourceUri
              ? `Resource: ${this.props.resourceUri}`
              : 'Inline UI resource'}
          </Typography>
          <Typography variant="caption" component="div" sx={{ mt: 0.5, opacity: 0.65 }}>
            {this.state.error.message}
          </Typography>
        </Alert>
      )
    }
    return this.props.children
  }
}

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/**
 * Minimal shape we pass to the upstream renderer. Matches the fields it
 * reads from `EmbeddedResource['resource']`.
 */
interface ResourceShape {
  uri: string
  mimeType: string
  text?: string
  blob?: string
}

export interface InlineUIResourceContent {
  /** MIME type (e.g. "text/html" or "application/vnd.mcp-ui.remote-dom+javascript; framework=react"). */
  mimeType?: string
  /** HTML / script body when delivered inline. */
  text?: string
  /** Convenience field: some Python helpers emit remote-dom under `script`. */
  script?: string
  /** Convenience field: remote-dom `framework` selector (react/webcomponents). */
  framework?: 'react' | 'webcomponents'
  /** Base64 body for binary content. Rarely used for UI. */
  blob?: string
}

export interface UIResourceMeta {
  /** MCP resource URI (e.g. "ui://admin/dashboard"). Optional when content is inline. */
  resourceUri?: string
  /** When present, content is inline and no fetch is needed. */
  content?: InlineUIResourceContent
  /** Hint-only MIME when the tool only emits a URI. */
  mimeType?: string
}

export interface UIResourceRendererProps {
  /** Parsed `_meta.ui` object from the tool result, or null to render nothing. */
  uiMeta: UIResourceMeta | null | undefined
  /** Optional max height for the rendered panel (iframe paths only). */
  maxHeight?: number | string
  /**
   * Optional override for the action dispatcher. When omitted the renderer
   * pulls from UIActionContext — that's the production path. Tests pass
   * this directly to assert dispatch shape without standing up a provider.
   */
  onUIAction?: UIActionDispatcher
  /**
   * Optional override for the resource gate. When omitted the renderer
   * pulls from UIActionContext — production path. Tests pass this
   * directly to assert gate behavior without standing up a provider.
   *
   * Returning `false` or a string from the gate causes the renderer to
   * show a "blocked by policy" placeholder instead of fetching the
   * resource — closes the security loop on agent `ui_components`
   * declarations.
   */
  resourceGate?: ResourceGate
}

// ---------------------------------------------------------------------------
// Inline → Resource: builds a Resource shape from `_meta.ui.content`
// ---------------------------------------------------------------------------

function buildResourceFromInline(
  uri: string,
  inline: InlineUIResourceContent,
): ResourceShape {
  // Normalize MIME: if the author passed `script` + `framework` we infer
  // the remote-dom MIME; otherwise trust the supplied mimeType or default
  // to text/html.
  let mimeType = inline.mimeType
  if (!mimeType) {
    if (inline.script) {
      const fw = inline.framework || 'react'
      mimeType = `application/vnd.mcp-ui.remote-dom+javascript; framework=${fw}`
    } else {
      mimeType = 'text/html'
    }
  }

  // Prefer `text` if present; otherwise use `script` body.
  const text = inline.text ?? inline.script

  return {
    uri,
    mimeType,
    text,
    blob: inline.blob,
  }
}

// ---------------------------------------------------------------------------
// URI → Resource (dereferenced path)
// ---------------------------------------------------------------------------

async function fetchResource(uri: string): Promise<ResourceShape> {
  // Phase 2: go through the proper MCP `resources/read` path via the
  // mcpResourceClient. The client maintains per-server sessions, caches
  // resolved resources, and falls back to the legacy `/mcp/{server}/ui/{component}`
  // proxy when a server hasn't yet rolled the gateway endpoint.
  const resolved = await readMcpResource(uri)
  return {
    uri: resolved.uri,
    mimeType: resolved.mimeType,
    text: resolved.text,
    blob: resolved.blob,
  }
}

// ---------------------------------------------------------------------------
// Action handling
//
// Actions emitted by the embedded UI (Remote-DOM components, sandboxed HTML)
// are forwarded to the UIActionContext. Inside a chat tree the context
// resolves to a chat-bound dispatcher that turns `tool` and `prompt`
// actions into real conversation turns. Outside a chat tree the default
// dispatcher logs a breadcrumb so non-chat surfaces degrade gracefully.
// ---------------------------------------------------------------------------

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

const UIResourceRenderer: React.FC<UIResourceRendererProps> = ({
  uiMeta,
  maxHeight = 400,
  onUIAction,
  resourceGate,
}) => {
  const [resource, setResource] = useState<ResourceShape | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [blocked, setBlocked] = useState<string | null>(null)

  // Prop overrides the context, so tests can assert dispatch directly.
  const contextDispatcher = useUIActionDispatcher()
  const dispatch = onUIAction ?? contextDispatcher

  // Resource gate: when the chat tree is mounted with an agent that has
  // a declared `ui_components` allow-list, only URIs in that list render.
  // The default gate (no provider, or agent has no declaration) allows
  // everything — preserves pre-2026-05 behavior for unaffected agents.
  const contextGate = useUIResourceGate()
  const gate = resourceGate ?? contextGate

  const handleAction = useCallback(
    async (action: unknown) => {
      try {
        await dispatch(action as any)
      } catch (err) {
        // Never let a dispatcher exception unmount the renderer's subtree.
        // eslint-disable-next-line no-console
        console.warn('[UIResourceRenderer] dispatch threw', err)
      }
    },
    [dispatch],
  )

  // Normalize inputs once per uiMeta change.
  const { inlineResource, fetchUri } = useMemo(() => {
    if (!uiMeta) return { inlineResource: null as ResourceShape | null, fetchUri: null as string | null }
    if (uiMeta.content) {
      const uri = uiMeta.resourceUri || 'ui://inline/content'
      return { inlineResource: buildResourceFromInline(uri, uiMeta.content), fetchUri: null }
    }
    if (uiMeta.resourceUri) {
      return { inlineResource: null, fetchUri: uiMeta.resourceUri }
    }
    return { inlineResource: null, fetchUri: null }
  }, [uiMeta])

  useEffect(() => {
    // Apply the resource gate up front. Inline content uses the
    // synthetic `ui://inline/content` URI which is gated as any other.
    // A blocked URI short-circuits the fetch — no network call, no
    // resource state, just a placeholder.
    const uriToCheck = inlineResource?.uri || fetchUri
    if (uriToCheck) {
      const verdict = gate(uriToCheck)
      if (verdict !== true) {
        setBlocked(
          typeof verdict === 'string'
            ? verdict
            : `UI resource blocked by agent policy: ${uriToCheck}`,
        )
        setResource(null)
        setLoading(false)
        setError(null)
        return
      }
      setBlocked(null)
    }

    if (inlineResource) {
      setResource(inlineResource)
      setError(null)
      setLoading(false)
      return
    }
    if (!fetchUri) {
      setResource(null)
      return
    }
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchResource(fetchUri)
      .then(r => {
        if (!cancelled) setResource(r)
      })
      .catch(err => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [inlineResource, fetchUri, gate])

  if (!uiMeta) return null

  if (blocked) {
    return (
      <Alert severity="info" variant="outlined" sx={{ my: 1 }}>
        <AlertTitle>UI resource not rendered</AlertTitle>
        <Typography variant="caption" component="div" sx={{ opacity: 0.85 }}>
          {blocked}
        </Typography>
        <Typography variant="caption" component="div" sx={{ mt: 0.5, opacity: 0.65 }}>
          The current agent did not declare this resource in its
          <code style={{ margin: '0 4px' }}>ui_components</code>
          allow-list.
        </Typography>
      </Alert>
    )
  }

  if (loading) {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 1 }}>
        <CircularProgress size={16} />
        <Typography variant="caption" color="text.secondary">
          Loading UI…
        </Typography>
      </Box>
    )
  }

  if (error) {
    return (
      <Alert severity="warning" variant="outlined" sx={{ my: 1 }}>
        UI resource failed to load: {error}
      </Alert>
    )
  }

  if (!resource) return null

  // Delegate to the upstream renderer. It auto-dispatches to the right
  // inner renderer based on `resource.mimeType`:
  //   - text/html or text/uri-list → sandboxed iframe
  //   - application/vnd.mcp-ui.remote-dom+javascript; framework=react →
  //     our MUI library-backed Remote-DOM renderer
  const heightPx = typeof maxHeight === 'number' ? maxHeight : 400

  return (
    <Box sx={{ my: 1, '& iframe': { maxHeight: `${heightPx}px`, width: '100%' } }}>
      <UIResourceErrorBoundary resourceUri={resource.uri}>
        <McpUiResourceRenderer
          resource={resource as any}
          onUIAction={handleAction}
          remoteDomProps={{
            library: laborforgeMuiLibrary,
            remoteElements: laborforgeRemoteElements,
          }}
        />
      </UIResourceErrorBoundary>
    </Box>
  )
}

export default UIResourceRenderer

// ---------------------------------------------------------------------------
// Meta extraction — used by MessageRenderer
// ---------------------------------------------------------------------------

/**
 * Extract the UI meta block from a tool result's ``_meta`` dict.
 *
 * Tool results carry UI hints under:
 *   ``_meta.ui.resourceUri`` — URI reference
 *   ``_meta.ui.content``     — inline resource content (our extension)
 *
 * Older servers may emit `meta.ui.*` (no underscore) — accept both.
 * Returns null when nothing renderable is present.
 */
export function extractUIResourceMeta(
  toolResult: Record<string, any> | undefined | null,
): UIResourceMeta | null {
  if (!toolResult) return null
  const meta = (toolResult as any)._meta ?? (toolResult as any).meta
  if (!meta || typeof meta !== 'object') return null
  const ui = (meta as any).ui
  if (!ui || typeof ui !== 'object') return null

  const out: UIResourceMeta = {}
  if (typeof ui.resourceUri === 'string' && ui.resourceUri) {
    out.resourceUri = ui.resourceUri
  }
  if (ui.content && typeof ui.content === 'object') {
    out.content = ui.content as InlineUIResourceContent
  }
  if (typeof ui.mimeType === 'string') {
    out.mimeType = ui.mimeType
  }

  return out.resourceUri || out.content ? out : null
}
