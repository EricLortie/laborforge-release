/**
 * mcpResourceClient — thin frontend MCP client for ui:// resource fetches.
 *
 * Replaces the legacy ad-hoc `/mcp/{server}/ui/{component}` fetch with a
 * proper MCP `resources/read` call against `/api/mcp/{server}/resources/read`.
 * It caches resolved resources per (server, uri) so a re-render doesn't
 * re-fetch, lazily initializes a session header when one isn't yet present,
 * and falls back to the legacy proxy path when the new endpoint returns
 * 404 (allowing the frontend to ship before the backend route is universally
 * available).
 *
 * Note: this client is intentionally state-light. The shared MCPUIProvider
 * remains the authoritative store for tool catalogs and active tasks. We
 * keep resource I/O here so the renderer can resolve a URI without forcing
 * every chat surface to wrap itself in MCPUIProvider.
 */

import { logger } from '../utils/logger'

const log = logger.scope('mcpResourceClient')

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/**
 * Subset of the MCP 2025-11-25 resource shape the renderer cares about.
 * The full server response is `{ contents: [{ uri, mimeType, text|blob }] }`
 * but the renderer always reads the first content entry.
 */
export interface MCPResourceContent {
  uri: string
  mimeType: string
  text?: string
  blob?: string
}

export interface ResolvedResource {
  uri: string
  mimeType: string
  text?: string
  blob?: string
  /** Set when the resource was fetched from the legacy ui/{component} path. */
  legacy?: boolean
}

interface RawReadResponse {
  contents?: Array<{
    uri?: string
    mimeType?: string
    text?: string
    blob?: string
  }>
  // Some servers vend the resource directly without the wrapper.
  uri?: string
  mimeType?: string
  text?: string
  blob?: string
}

// ---------------------------------------------------------------------------
// Module state
// ---------------------------------------------------------------------------

const _sessionByServer: Map<string, string> = new Map()
const _resourceCache: Map<string, ResolvedResource> = new Map()
const _inflight: Map<string, Promise<ResolvedResource>> = new Map()

function cacheKey(serverName: string, uri: string): string {
  return `${serverName}::${uri}`
}

// Exported for tests to reset state between cases.
export function __resetMcpResourceClientForTests(): void {
  _sessionByServer.clear()
  _resourceCache.clear()
  _inflight.clear()
}

// ---------------------------------------------------------------------------
// Headers / URI helpers
// ---------------------------------------------------------------------------

function buildHeaders(serverName: string): Record<string, string> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
  }
  const ecosystemId =
    typeof localStorage !== 'undefined'
      ? localStorage.getItem('ecosystemId')
      : null
  if (ecosystemId) {
    headers['X-Ecosystem-ID'] = ecosystemId
  }
  const sessionId = _sessionByServer.get(serverName)
  if (sessionId) {
    headers['MCP-Session-Id'] = sessionId
  }
  return headers
}

function parseUiResourceUri(
  uri: string,
): { server: string; component: string } | null {
  if (!uri.startsWith('ui://')) return null
  const withoutScheme = uri.slice('ui://'.length)
  const slashIdx = withoutScheme.indexOf('/')
  if (slashIdx < 0) return null
  return {
    server: withoutScheme.slice(0, slashIdx),
    component: withoutScheme.slice(slashIdx + 1),
  }
}

function flattenResourceResponse(
  data: RawReadResponse,
  uri: string,
): ResolvedResource | null {
  // Preferred MCP 2025-11-25 shape.
  if (Array.isArray(data?.contents) && data.contents.length > 0) {
    const c = data.contents[0]
    if (!c || (!c.text && !c.blob)) return null
    return {
      uri: c.uri || uri,
      mimeType: c.mimeType || 'text/html',
      text: c.text,
      blob: c.blob,
    }
  }
  // Direct shape (some servers).
  if (data && (data.text || data.blob)) {
    return {
      uri: data.uri || uri,
      mimeType: data.mimeType || 'text/html',
      text: data.text,
      blob: data.blob,
    }
  }
  return null
}

// ---------------------------------------------------------------------------
// Session
// ---------------------------------------------------------------------------

/**
 * Lazily initialize a session for the given server. Quietly continues without
 * a session if initialization fails — the gateway accepts unsessioned reads
 * today as long as ecosystem membership is satisfied via the cookie auth.
 * Once the gateway tightens to session-only (Phase 3), this becomes a hard
 * dependency and failures here should surface.
 */
export async function ensureSession(
  serverName: string,
  apiBase = '/api/mcp',
): Promise<string | null> {
  const existing = _sessionByServer.get(serverName)
  if (existing) return existing

  try {
    const response = await fetch(`${apiBase}/${serverName}/initialize`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'include',
      body: JSON.stringify({
        protocolVersion: '2025-11-25',
        clientInfo: {
          name: 'LaborForge Frontend (mcpResourceClient)',
          version: '1.0.0',
        },
      }),
    })
    if (!response.ok) {
      log.debug(
        `initialize returned ${response.status} for server=${serverName} — proceeding sessionless`,
      )
      return null
    }
    const data = await response.json()
    const sessionId =
      data?.sessionId ||
      (typeof crypto !== 'undefined' && (crypto as any).randomUUID
        ? (crypto as any).randomUUID()
        : null)
    if (sessionId) {
      _sessionByServer.set(serverName, sessionId)
    }
    return sessionId
  } catch (err) {
    log.debug(`initialize failed for server=${serverName}`, err)
    return null
  }
}

// ---------------------------------------------------------------------------
// Resource read
// ---------------------------------------------------------------------------

async function fetchViaResourcesRead(
  serverName: string,
  uri: string,
  apiBase: string,
): Promise<ResolvedResource | null> {
  const url = `${apiBase}/${serverName}/resources/read?uri=${encodeURIComponent(uri)}`
  const response = await fetch(url, {
    method: 'GET',
    headers: buildHeaders(serverName),
    credentials: 'include',
  })
  if (response.status === 404) {
    // 404 here means the gateway hasn't shipped the new route yet OR the
    // resource doesn't exist. We let the caller decide whether to fall
    // back; signal "no route" by returning null and rely on the legacy
    // path for graceful migration.
    return null
  }
  if (!response.ok) {
    throw new Error(
      `resources/read failed: ${response.status} ${response.statusText}`,
    )
  }
  const data = (await response.json()) as RawReadResponse
  return flattenResourceResponse(data, uri)
}

async function fetchViaLegacyUiProxy(
  serverName: string,
  component: string,
  uri: string,
): Promise<ResolvedResource> {
  // Legacy path — kept for graceful migration. Once the new endpoint is
  // confirmed-deployed everywhere this path should be removed.
  const url = `/mcp/${serverName}/ui/${component}`
  const response = await fetch(url, { credentials: 'include' })
  if (!response.ok) {
    throw new Error(
      `Legacy UI proxy failed: ${response.status} ${response.statusText}`,
    )
  }
  const mimeType = response.headers.get('content-type') || 'text/html'
  if (mimeType.startsWith('text/uri-list')) {
    const text = (await response.text()).trim().split('\n')[0]
    return { uri, mimeType, text, legacy: true }
  }
  const text = await response.text()
  return { uri, mimeType, text, legacy: true }
}

/**
 * Resolve a ui:// resource for display. Cached per (server, uri).
 *
 * Resolution order:
 *   1. Cache hit → return
 *   2. /api/mcp/{server}/resources/read (preferred — MCP 2025-11-25)
 *   3. Legacy /mcp/{server}/ui/{component} (only when step 2 returns 404)
 *
 * Throws on hard failure. Returns the resolved resource on success.
 */
export async function readResource(
  uri: string,
  options: { apiBase?: string } = {},
): Promise<ResolvedResource> {
  const parsed = parseUiResourceUri(uri)
  if (!parsed) {
    throw new Error(`Not a ui:// resource URI: ${uri}`)
  }
  const apiBase = options.apiBase ?? '/api/mcp'
  const key = cacheKey(parsed.server, uri)
  const cached = _resourceCache.get(key)
  if (cached) return cached

  const inflight = _inflight.get(key)
  if (inflight) return inflight

  const promise = (async (): Promise<ResolvedResource> => {
    try {
      // Initialize the session opportunistically — don't block on failure.
      await ensureSession(parsed.server, apiBase)

      const primary = await fetchViaResourcesRead(parsed.server, uri, apiBase)
      if (primary) {
        _resourceCache.set(key, primary)
        return primary
      }
      // Primary returned 404 → fall back to legacy proxy path so existing
      // servers without the new gateway route keep rendering.
      const legacy = await fetchViaLegacyUiProxy(
        parsed.server,
        parsed.component,
        uri,
      )
      _resourceCache.set(key, legacy)
      return legacy
    } finally {
      _inflight.delete(key)
    }
  })()
  _inflight.set(key, promise)
  return promise
}

/**
 * Drop a cached resource — used after subscriptions notify a change.
 */
export function invalidateResource(uri: string): void {
  for (const [k, v] of _resourceCache.entries()) {
    if (v.uri === uri || k.endsWith(`::${uri}`)) {
      _resourceCache.delete(k)
    }
  }
}
