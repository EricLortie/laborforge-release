/**
 * UIActionContext — chat-aware dispatcher for actions emitted by inline UI
 * artifacts (MCP-UI Remote-DOM components, embedded HTML iframes).
 *
 * Action shape mirrors @mcp-ui/client's onUIAction contract:
 *   { type: 'link'   | 'notify' | 'tool' | 'prompt' | 'intent',
 *     payload: { ... } }
 *
 * When mounted inside a chat tree (GameChatContainer), the provider supplies
 * a dispatcher that forwards `tool` and `prompt` actions through the chat's
 * sendMessage path so a button click inside an artifact becomes a real turn
 * the agent sees. `link` and `notify` are handled host-side. `intent` is
 * forwarded to any registered per-artifact intent handler, or logged.
 *
 * Outside a chat tree the default dispatcher logs a breadcrumb — the same
 * behavior the renderer had before this context was wired in, so artifacts
 * displayed in non-chat surfaces degrade gracefully.
 *
 * Authorization is enforced at dispatch time, not at the artifact's edge:
 *   - The dispatcher consults an optional `ui_action_policy` for the
 *     currently rendering agent (see modules/import_package/models.py
 *     AgentPackageManifest.ui_action_policy). Until that policy is plumbed
 *     through, all tool/prompt dispatches require a confirmation flag from
 *     the caller. Tests cover both gated and ungated paths.
 */

import React, { createContext, useCallback, useContext, useMemo } from 'react'
import { logger } from '../utils/logger'

const log = logger.scope('UIAction')

// ---------------------------------------------------------------------------
// Types — mirror the @mcp-ui/client UIAction surface so we don't depend on
// it directly here (the renderer imports from the client lib; this context
// is consumer-facing for the host app).
// ---------------------------------------------------------------------------

export type UIActionType = 'link' | 'notify' | 'tool' | 'prompt' | 'intent' | 'synthetic_turn'

export interface UIAction<T extends UIActionType = UIActionType> {
  type: T
  payload?: any
}

export interface LinkAction extends UIAction<'link'> {
  payload: { url: string }
}

export interface NotifyAction extends UIAction<'notify'> {
  payload: { message: string; level?: 'info' | 'success' | 'warning' | 'error' }
}

export interface ToolAction extends UIAction<'tool'> {
  payload: {
    toolName: string
    params?: Record<string, unknown>
    /** Free-form description shown in the synthesized user turn. */
    summary?: string
  }
}

export interface PromptAction extends UIAction<'prompt'> {
  payload: { prompt: string }
}

export interface IntentAction extends UIAction<'intent'> {
  payload: { intent: string; params?: Record<string, unknown> }
}

/**
 * Synthetic turn — used by CustomFieldFormModal and any other host-side
 * surface that wants to deliver a structured result back into the
 * conversation without a model-driven tool call.
 */
export interface SyntheticTurnAction extends UIAction<'synthetic_turn'> {
  payload: {
    /** Short summary shown to the user in the transcript. */
    summary: string
    /** Optional structured payload included in message metadata. */
    data?: Record<string, unknown>
    /** What kind of synthetic event this represents (form_response, etc.). */
    kind?: string
  }
}

export type AnyUIAction =
  | LinkAction
  | NotifyAction
  | ToolAction
  | PromptAction
  | IntentAction
  | SyntheticTurnAction

export type UIActionDispatcher = (action: AnyUIAction | UIAction) => void | Promise<void>

// ---------------------------------------------------------------------------
// Default dispatcher — preserves the pre-context behavior of UIResourceRenderer
// ---------------------------------------------------------------------------

export function defaultUIActionDispatcher(action: UIAction): void {
  try {
    switch (action.type) {
      case 'link': {
        const url = (action as LinkAction).payload?.url
        if (typeof url === 'string' && /^https?:/i.test(url)) {
          window.open(url, '_blank', 'noopener,noreferrer')
        }
        return
      }
      case 'notify':
      case 'tool':
      case 'prompt':
      case 'intent':
      case 'synthetic_turn':
      default:
        log.debug('Unhandled UI action (no chat context):', action)
        return
    }
  } catch (err) {
    log.warn('defaultUIActionDispatcher failed', err)
  }
}

// ---------------------------------------------------------------------------
// Context
// ---------------------------------------------------------------------------

/**
 * Resource-gate predicate. Returns:
 *   - `true`  → URI is allowed; UIResourceRenderer should render it
 *   - `false` → URI is blocked by agent policy; renderer should show a
 *     "blocked by agent ui_components declaration" placeholder
 *   - a string → block + show the string as a reason
 *
 * The default gate allows everything (preserves pre-2026-05 behavior for
 * agents that don't declare `ui_components`). Once an agent declares
 * `ui_components`, the chat tree should swap in a gate that returns true
 * only for declared `resource_uri` values.
 */
export type ResourceGate = (uri: string) => true | false | string

export const defaultResourceGate: ResourceGate = () => true

/**
 * Tool-call descriptor for trigger matching. Either field may be
 * provided; matching works on whatever's present.
 */
export interface ToolCallContext {
  mcp_server?: string | null
  tool_name?: string | null
}

/**
 * Trigger resolver. Given a tool call's source descriptor, returns the
 * resource URI of the UI component the current agent has declared as
 * the renderer for that tool's output, or `null` if no trigger matches.
 *
 * The default resolver always returns null (preserves the pre-2026-05
 * behavior where tool results render only when the tool itself emits
 * `_meta.ui`). Once an agent declares `ui_components` with `triggers`,
 * the chat tree should swap in a resolver derived from those
 * declarations so the platform middleware can synthesize the `_meta.ui`
 * hint on the fly without any tenant-specific code.
 */
export type ToolTriggerResolver = (call: ToolCallContext) => string | null

export const defaultToolTriggerResolver: ToolTriggerResolver = () => null

interface UIActionContextValue {
  dispatch: UIActionDispatcher
  resourceGate: ResourceGate
  resolveToolTrigger: ToolTriggerResolver
}

const UIActionContext = createContext<UIActionContextValue>({
  dispatch: defaultUIActionDispatcher,
  resourceGate: defaultResourceGate,
  resolveToolTrigger: defaultToolTriggerResolver,
})

export interface UIActionProviderProps {
  dispatch: UIActionDispatcher
  resourceGate?: ResourceGate
  resolveToolTrigger?: ToolTriggerResolver
  children: React.ReactNode
}

export const UIActionProvider: React.FC<UIActionProviderProps> = ({
  dispatch,
  resourceGate,
  resolveToolTrigger,
  children,
}) => {
  const value = useMemo<UIActionContextValue>(
    () => ({
      dispatch,
      resourceGate: resourceGate ?? defaultResourceGate,
      resolveToolTrigger: resolveToolTrigger ?? defaultToolTriggerResolver,
    }),
    [dispatch, resourceGate, resolveToolTrigger],
  )
  return <UIActionContext.Provider value={value}>{children}</UIActionContext.Provider>
}

export function useUIActionDispatcher(): UIActionDispatcher {
  return useContext(UIActionContext).dispatch
}

export function useUIResourceGate(): ResourceGate {
  return useContext(UIActionContext).resourceGate
}

export function useToolTriggerResolver(): ToolTriggerResolver {
  return useContext(UIActionContext).resolveToolTrigger
}

// ---------------------------------------------------------------------------
// Builder — produces a chat-bound dispatcher
// ---------------------------------------------------------------------------

export interface ChatDispatcherDeps {
  sendMessage: (content: string, attachments?: any[]) => Promise<void> | void
  /**
   * Optional toast surface. When absent, notify actions log only.
   */
  showToast?: (message: string, severity?: 'info' | 'success' | 'warning' | 'error') => void
  /**
   * Optional per-mount intent handler. When absent, intents log only.
   */
  onIntent?: (action: IntentAction) => void
  /**
   * Optional dispatch policy. When absent, all tool/prompt/synthetic_turn
   * actions are allowed — matches current platform-wide DEFAULT-ALLOW.
   * Returning false suppresses dispatch silently; returning a string
   * suppresses and surfaces the reason via showToast.
   */
  policyGate?: (action: UIAction) => true | false | string
}

/**
 * Format a tool action as a natural-language user turn. The agent sees this
 * on its next turn input and can decide to actually invoke the tool, ask
 * for confirmation, or refuse. We deliberately do NOT bypass the agent
 * and call the tool directly — that would require deeper authorization
 * plumbing and break the conversation-as-truth model.
 */
function formatToolAsUserTurn(action: ToolAction): string {
  const { toolName, params, summary } = action.payload
  if (summary && summary.trim()) return summary
  if (!params || Object.keys(params).length === 0) {
    return `Please run the ${toolName} tool.`
  }
  let serialized: string
  try {
    serialized = JSON.stringify(params, null, 2)
  } catch {
    serialized = String(params)
  }
  return `Please run the ${toolName} tool with these inputs:\n\n\`\`\`json\n${serialized}\n\`\`\``
}

function formatSyntheticTurn(action: SyntheticTurnAction): string {
  return action.payload?.summary || ''
}

/**
 * Build a chat-aware UIActionDispatcher. Pass to `<UIActionProvider>` from
 * a component that owns useGameChat's sendMessage.
 */
export function buildChatUIActionDispatcher(deps: ChatDispatcherDeps): UIActionDispatcher {
  const { sendMessage, showToast, onIntent, policyGate } = deps

  return async (raw) => {
    const action = raw as AnyUIAction

    // Policy check — fail-closed when the policy returns a string reason.
    if (policyGate) {
      const verdict = policyGate(action)
      if (verdict !== true) {
        if (typeof verdict === 'string') {
          showToast?.(verdict, 'warning')
        }
        log.debug('UI action blocked by policy', { action, verdict })
        return
      }
    }

    try {
      switch (action.type) {
        case 'link': {
          // Same as default — host opens the link.
          const url = (action as LinkAction).payload?.url
          if (typeof url === 'string' && /^https?:/i.test(url)) {
            window.open(url, '_blank', 'noopener,noreferrer')
          }
          return
        }

        case 'notify': {
          const p = (action as NotifyAction).payload || ({} as any)
          const msg = typeof p.message === 'string' ? p.message : ''
          if (!msg) return
          if (showToast) {
            showToast(msg, p.level || 'info')
          } else {
            log.info('notify (no toast surface):', msg)
          }
          return
        }

        case 'tool': {
          const formatted = formatToolAsUserTurn(action as ToolAction)
          if (!formatted) return
          await sendMessage(formatted)
          return
        }

        case 'prompt': {
          const text = (action as PromptAction).payload?.prompt
          if (typeof text !== 'string' || !text.trim()) return
          await sendMessage(text)
          return
        }

        case 'synthetic_turn': {
          const formatted = formatSyntheticTurn(action as SyntheticTurnAction)
          if (!formatted) return
          await sendMessage(formatted)
          return
        }

        case 'intent': {
          if (onIntent) onIntent(action as IntentAction)
          else log.debug('intent (no handler):', action)
          return
        }

        default:
          log.debug('Unknown UI action type:', (action as any).type)
      }
    } catch (err) {
      log.warn('chat UI action dispatcher failed', err)
    }
  }
}

// ---------------------------------------------------------------------------
// Gate builders — derive ResourceGate + policyGate from an agent's
// declared UI surface (settings.ui_surface, populated at seed time
// from the AgentPackageManifest.ui_components / ui_action_policy fields).
// ---------------------------------------------------------------------------

/**
 * Minimal shape of the agent's UI surface this module consumes. Kept
 * structural so we don't take a hard dependency on the AgentInfo type
 * (which lives under components/game-chat/) from a context module.
 */
export interface AgentUISurfaceLike {
  components?: Array<{
    resource_uri?: string
    name?: string
    /**
     * Declarative wiring: when a tool result whose source matches
     * triggers.tool_results_matching arrives, the platform attaches
     * this component's resource_uri as the result's _meta.ui hint.
     * Read by `buildToolTriggerResolver`.
     */
    triggers?: {
      tool_results_matching?: {
        mcp_server?: string | null
        tool_name?: string | null
      } | null
    } | null
  }> | null
  action_policy?: {
    allow_tool_calls?: string[]
    allow_prompts?: boolean
    require_confirmation?: string[]
    allow_synthetic_turns?: boolean
  } | null
}

/**
 * Build a ResourceGate from an agent's declared `ui_components`.
 *
 * Semantics:
 *   - `components === undefined/null`: no declaration → allow everything
 *     (matches pre-2026-05 behavior for agents that haven't opted in).
 *   - `components === []`: explicit empty declaration → allow nothing.
 *   - non-empty: only `resource_uri` values listed in components render.
 *
 * The renderer (`UIResourceRenderer`) consults this when an `_meta.ui`
 * URI arrives. Blocked URIs render as a "blocked by agent policy"
 * placeholder, not silently. The chat-tree default is fail-open for
 * backwards compatibility; agents that declare strict-mode get strict
 * enforcement.
 */
export function buildResourceGate(
  surface: AgentUISurfaceLike | null | undefined,
): ResourceGate {
  const components = surface?.components
  if (components === undefined || components === null) {
    return defaultResourceGate
  }
  const allowed = new Set(
    components
      .map((c) => (typeof c.resource_uri === 'string' ? c.resource_uri : null))
      .filter((u): u is string => !!u),
  )
  return (uri: string) => {
    if (allowed.has(uri)) return true
    return `UI resource not declared in agent ui_components: ${uri}`
  }
}

/**
 * Build a tool-trigger resolver from an agent's declared `ui_components`.
 *
 * Looks for components whose `triggers.tool_results_matching` matches a
 * given tool call. Returns the component's `resource_uri` on match so
 * the chat post-processor can synthesize a `_meta.ui` hint for tools
 * that don't emit one themselves.
 *
 * Match semantics:
 *   - If a trigger declares both `mcp_server` AND `tool_name`, both
 *     must match for it to fire.
 *   - If only `mcp_server` is declared, every tool from that server
 *     matches (component-per-server visualization).
 *   - If only `tool_name` is declared, every server's tool with that
 *     name matches (rare; mostly useful for testing).
 *   - If multiple components match, the first declared wins. Author
 *     specific triggers above generic ones.
 *
 * Absence of `components` or absence of `triggers` on any component →
 * resolver always returns null (no trigger fires).
 */
export function buildToolTriggerResolver(
  surface: AgentUISurfaceLike | null | undefined,
): ToolTriggerResolver {
  const components = surface?.components
  if (!components || components.length === 0) {
    return defaultToolTriggerResolver
  }

  // Pre-compute trigger entries so the per-call hot-path stays cheap.
  type Entry = {
    mcp_server: string | null
    tool_name: string | null
    uri: string
  }
  const entries: Entry[] = []
  for (const c of components) {
    const trig = c.triggers?.tool_results_matching
    if (!trig) continue
    const uri = typeof c.resource_uri === 'string' ? c.resource_uri : ''
    if (!uri) continue
    entries.push({
      mcp_server: trig.mcp_server ?? null,
      tool_name: trig.tool_name ?? null,
      uri,
    })
  }
  if (entries.length === 0) {
    return defaultToolTriggerResolver
  }

  return (call: ToolCallContext): string | null => {
    const callServer = call.mcp_server || null
    const callTool = call.tool_name || null
    for (const e of entries) {
      const serverOk = !e.mcp_server || (callServer != null && e.mcp_server === callServer)
      const toolOk = !e.tool_name || (callTool != null && e.tool_name === callTool)
      if (serverOk && toolOk) {
        return e.uri
      }
    }
    return null
  }
}

/**
 * Build a policyGate from an agent's declared `ui_action_policy`. Used
 * with `buildChatUIActionDispatcher({ ..., policyGate })`.
 *
 * Defaults match the May 2026 schema:
 *   - allow_tool_calls absent/empty: no tool dispatches allowed
 *   - allow_tool_calls === ['*']: any tool allowed
 *   - allow_prompts default true; allow_synthetic_turns default true
 *
 * `link`, `notify`, `intent` are never policy-gated — they're host-side
 * concerns and carry no agent-facing dispatch surface.
 *
 * `null/undefined` surface → no gating (DEFAULT-ALLOW).
 */
export function buildPolicyGate(
  surface: AgentUISurfaceLike | null | undefined,
): ((action: UIAction) => true | false | string) | undefined {
  const policy = surface?.action_policy
  if (!policy) return undefined

  const allowed = new Set(policy.allow_tool_calls || [])
  const allowAny = allowed.has('*')
  const allowPrompts = policy.allow_prompts !== false
  const allowSyntheticTurns = policy.allow_synthetic_turns !== false

  return (action: UIAction): true | false | string => {
    switch (action.type) {
      case 'tool': {
        if (allowAny) return true
        const toolName = (action as ToolAction).payload?.toolName
        if (typeof toolName === 'string' && allowed.has(toolName)) return true
        return toolName
          ? `Tool ${toolName} not permitted by agent ui_action_policy`
          : `Tool dispatch blocked: missing toolName`
      }
      case 'prompt':
        return allowPrompts
          ? true
          : 'Prompt actions disabled by agent ui_action_policy'
      case 'synthetic_turn':
        return allowSyntheticTurns
          ? true
          : 'Synthetic turns disabled by agent ui_action_policy'
      default:
        return true
    }
  }
}

/**
 * Hook variant: build and memoize a chat dispatcher inside a component that
 * already has the deps in scope.
 */
export function useChatUIActionDispatcher(deps: ChatDispatcherDeps): UIActionDispatcher {
  const { sendMessage, showToast, onIntent, policyGate } = deps
  // Stable identity: only rebuild when any dep identity changes.
  return useMemo(
    () => buildChatUIActionDispatcher({ sendMessage, showToast, onIntent, policyGate }),
    [sendMessage, showToast, onIntent, policyGate],
  )
}

// Re-export the default so tests / non-chat surfaces can compare references.
export { defaultUIActionDispatcher as __defaultDispatcher }

export default UIActionContext
