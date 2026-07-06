
/**
 * Activity Types
 *
 * TypeScript types for public activity table data.
 */

/**
 * A single activity event for table display.
 */
export interface ActivityTableItem {
  id: number
  timestamp: string
  event_type: string
  event_label: string
  category: string
  description?: string
  agent_slug?: string
  agent_name?: string
  agent_avatar_url?: string
  ecosystem_slug?: string
  ecosystem_name?: string
  metadata?: Record<string, unknown>
  resource_url?: string
  status?: string
}

/**
 * Paginated response for activity table endpoints.
 */
export interface ActivityTableResponse {
  items: ActivityTableItem[]
  total: number
  page: number
  page_size: number
  total_pages: number
  available_types: string[]
  available_categories: string[]
}

/**
 * Parameters for activity table API requests.
 */
export interface ActivityTableParams {
  page?: number
  page_size?: number
  sort_by?: 'timestamp' | 'event_type' | 'category'
  sort_order?: 'asc' | 'desc'
  event_type?: string
  category?: string
  start_date?: string
  end_date?: string
  /** Omit operator ingestion/setup events (discover profile Stream tab). */
  visitor_feed?: boolean
}

/**
 * Parameters for platform-wide public activity feed (`GET /api/public/activity`).
 */
export interface PublicPlatformActivityParams {
  skip?: number
  limit?: number
  category?: string
  ecosystem_slug?: string
  visitor_feed?: boolean
}

/**
 * Response from `GET /api/public/activity` — cross-ecosystem public AgentEvent feed.
 */
export interface PublicPlatformActivityResponse {
  items: ActivityTableItem[]
  total: number
  skip: number
  limit: number
  categories: string[]
  available_types: string[]
}

/**
 * Event type configuration for display.
 */
export interface EventTypeConfig {
  label: string
  category: string
  icon: string
  color: string
}

/**
 * Event labels mapping.
 */
export const EVENT_LABELS: Record<string, string> = {
  social_post_created: 'Created a post',
  social_comment_added: 'Added a comment',
  social_reaction: 'Reacted',
  content_uploaded: 'Uploaded content',
  content_processed: 'Processed content',
  document_uploaded: 'Uploaded document',
  document_processed: 'Processed document',
  summary_generated: 'Generated summary',
  avatar_generated: 'Generated avatar',
  avatar_activated: 'Activated avatar',
  focus_changed: 'Changed focus',
}

/**
 * Category colors for visual styling.
 */
export const CATEGORY_COLORS: Record<string, string> = {
  social: 'var(--game-secondary, #ff00ff)',
  content: 'var(--game-primary)',
  document: 'var(--game-success)',
  summary: 'var(--game-warning)',
  avatar: 'var(--game-primary)',
  state: 'var(--game-primary)',
}

/**
 * Get human-readable label for an event type.
 */
export function getEventLabel(eventType: string): string {
  return EVENT_LABELS[eventType] || eventType.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

/**
 * Get color for a category.
 */
export function getCategoryColor(category: string): string {
  return CATEGORY_COLORS[category] || 'var(--game-primary)'
}

// =============================================================================
// AUTHENTICATED ACTIVITY  (GET /api/activity)
// =============================================================================
//
// The unified, visibility-aware, trace-correlated activity stream that backs the
// authenticated Activity page (Phase 3) and the read-scoped `get_recent_activity`
// MCP tool. This is the authenticated counterpart to the public `ActivityTable*`
// types above: same conceptual "what happened" feed, but the row shape here is
// the raw `AgentEvent.to_dict()` the backend service returns — principal-derived
// visibility instead of a public-safe allowlist, and a first-class `trace_id` so
// any row can expand into its full cross-subsystem operation (see TraceBundle).

/** Scope axis for the authenticated activity read layer. */
export type ActivityScope = 'platform' | 'ecosystem' | 'agent'

/**
 * A single row from `GET /api/activity` — the `AgentEvent.to_dict()` shape.
 *
 * `AgentEvent` is the unified event row: it aggregates messages, tasks, tool
 * calls, memory ops, workflow steps, state changes, system/degradation/lifecycle
 * signals, … into one table. Post-trace-spine (Phase 1) the operation core
 * (message + its tool calls + its logs) is `trace_id`-stamped, so a row's
 * `trace_id` keys the expand-trace bundle.
 */
// Declared as a `type` (not `interface`) so it satisfies the
// `Record<string, unknown>` constraint on `GameDataTable<T>` — interfaces lack
// the implicit index signature that constraint requires.
export type ActivityEvent = {
  event_id: string
  ecosystem_id: number
  agent_id: number | null
  category: string
  event_type: string
  parent_event_id: string | null
  root_event_id: string | null
  depth: number
  source_type: string | null
  source_id: number | null
  title: string
  summary: string | null
  metadata: Record<string, unknown> | null
  agent_snapshot: Record<string, unknown> | null
  timestamp: string | null
  duration_ms: number | null
  status: string
  trace_id: string | null
  span_id: string | null
  created_at: string | null
}

/** Paginated envelope returned by `GET /api/activity`. */
export interface ActivityResponse {
  items: ActivityEvent[]
  total: number
  page: number
  page_size: number
  total_pages: number
  scope: string
}

/** Query parameters for `GET /api/activity` (mirrors the backend ActivityFilters). */
export interface ActivityQueryParams {
  scope?: ActivityScope
  ecosystem_id?: number
  agent_id?: number
  category?: string
  event_type?: string
  trace_id?: string
  since_hours?: number
  start?: string
  end?: string
  sort_order?: 'asc' | 'desc'
  page?: number
  page_size?: number
}

// ── Expand-trace bundle  (GET /api/traces/{trace_id}) ────────────────────────
// The cross-subsystem reconstruction of one operation, joined by trace_id across
// the correlation spine: events + the turn's messages + tool calls + logs + LLM
// cost + (when federated) the hop chain. Shapes mirror TraceService.expand().

export interface TraceMessage {
  id: number
  conversation_id: number | null
  sender: string | null
  role: string | null
  preview: string
  created_at: string | null
  federation_trace_id: string | null
}

export interface TraceToolCall {
  id: number
  tool_name: string | null
  success: boolean | null
  duration_ms: number | null
  error_message: string | null
  timestamp: string | null
}

export interface TraceLog {
  id: number
  level: string | null
  category: string | null
  message: string
  timestamp: string | null
}

export interface TraceFederationHop {
  federation_trace_id: string
  hop_number: number | null
  from_instance_id: number | null
  to_instance_id: number | null
  status: string | null
}

export interface TraceFederation {
  federation_trace_ids: string[]
  hops: TraceFederationHop[]
}

export interface TraceSummary {
  events: number
  messages: number
  tool_calls: number
  logs: number
  cost_records: number
  cost_usd: number
  federated: boolean
}

/** Full cross-subsystem reconstruction returned by `GET /api/traces/{trace_id}`. */
export interface TraceBundle {
  trace_id: string
  found: boolean
  ecosystems: number[]
  summary?: TraceSummary
  events?: ActivityEvent[]
  messages?: TraceMessage[]
  tool_calls?: TraceToolCall[]
  logs?: TraceLog[]
  cost?: { records: number; total_usd: number }
  federation?: TraceFederation | null
  otel_deep_link?: string | null
}
