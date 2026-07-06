/** Canonical Chat Session HUD payload (schema v1). */

export type ChatSessionHUDSurface = 'public' | 'authenticated'

export type ContextStatus = 'ok' | 'unavailable' | 'loading'

export type AgentHealthStatus = 'healthy' | 'degraded' | 'disabled'

export interface ChatSessionHUDContext {
  current_tokens: number
  model_context_limit: number
  usage_percentage: number
  tools_count: number
  file_count: number
  status: ContextStatus
}

export interface ChatSessionHUDChatQuota {
  policy: string
  limit_per_hour: number
  limit_per_day: number
  remaining: number | null
  resets_at: string | null
  rate_limited: boolean
}

export interface ChatSessionHUDActionQuota {
  current_action_points: number
  max_action_points: number
  usage_percentage: number
  quota_exhausted: boolean
  suspended: boolean
  quota_profile: string
}

export interface ChatSessionHUDAgent {
  health_status: AgentHealthStatus
  health_reason: string | null
  operating_mode: string | null
  chat_policy: string | null
}

export interface ChatSessionHUDCapabilities {
  show_context_meter: boolean
  show_chat_quota: boolean
  show_action_quota: boolean
  show_operating_modes: boolean
  show_presentation_modes: boolean
  show_voice_controls: boolean
  show_cost_metrics: boolean
}

export interface ChatSessionHUDCost {
  /** Total dollar cost for the conversation, or null when unknown/unpriced. */
  total_cost_usd: number | null
  /** known = exact, partial = some turns unpriced, estimated = catalog estimate, unknown. */
  pricing_status: 'known' | 'partial' | 'estimated' | 'unknown'
  /** cost_records = authoritative, estimated_from_messages = catalog fallback. */
  source: 'cost_records' | 'estimated_from_messages'
  currency: string
  total_tokens: number
  priced_count: number
  unknown_count: number
  /** Breakdown folded into total_cost_usd. */
  llm_cost_usd?: number | null
  search_cost_usd?: number | null
}

export interface ChatSessionHUDVoice {
  enabled: boolean
  backend: string | null
  active_mode: string | null
  realtime_available: boolean
  missing_requirements: string[]
}

export interface ChatSessionHUD {
  schema_version: number
  queried_at: string
  surface: ChatSessionHUDSurface
  context: ChatSessionHUDContext
  chat_quota: ChatSessionHUDChatQuota
  action_quota: ChatSessionHUDActionQuota | null
  agent: ChatSessionHUDAgent
  capabilities: ChatSessionHUDCapabilities
  voice: ChatSessionHUDVoice
  cost: ChatSessionHUDCost | null
}

/** Backward-compatible stats slice derived from HUD context. */
export interface ConversationStatsFromHUD {
  current_tokens?: number
  model_context_limit?: number
  tools_count?: number
  file_count?: number
  context_usage_percentage?: number
}

export function conversationStatsFromHUD(
  hud: ChatSessionHUD | null | undefined,
): ConversationStatsFromHUD | null {
  if (!hud?.context) return null
  const ctx = hud.context
  return {
    current_tokens: ctx.current_tokens,
    model_context_limit: ctx.model_context_limit,
    tools_count: ctx.tools_count,
    file_count: ctx.file_count,
    context_usage_percentage: ctx.usage_percentage,
  }
}
