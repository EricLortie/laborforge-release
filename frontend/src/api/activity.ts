import type {
  ActivityQueryParams,
  ActivityResponse,
  ActivityTableParams,
  ActivityTableResponse,
  PublicPlatformActivityParams,
  PublicPlatformActivityResponse,
  TraceBundle,
} from '../types/activity'
import { api } from './index'
/**
 * Activity API Client
 *
 * API functions for fetching activity data — both the public per-entity table
 * (`/api/public/.../activity/table`) and the authenticated, visibility-aware,
 * trace-correlated stream (`/api/activity`, `/api/traces/{id}`).
 */



/**
 * Build query string from activity table params.
 */
function buildActivityQueryString(params: ActivityTableParams): string {
  const searchParams = new URLSearchParams()

  if (params.page !== undefined) {
    searchParams.append('page', params.page.toString())
  }
  if (params.page_size !== undefined) {
    searchParams.append('page_size', params.page_size.toString())
  }
  if (params.sort_by) {
    searchParams.append('sort_by', params.sort_by)
  }
  if (params.sort_order) {
    searchParams.append('sort_order', params.sort_order)
  }
  if (params.event_type) {
    searchParams.append('event_type', params.event_type)
  }
  if (params.category) {
    searchParams.append('category', params.category)
  }
  if (params.start_date) {
    searchParams.append('start_date', params.start_date)
  }
  if (params.end_date) {
    searchParams.append('end_date', params.end_date)
  }
  if (params.visitor_feed) {
    searchParams.append('visitor_feed', 'true')
  }

  return searchParams.toString()
}

/**
 * Get paginated activity table for an ecosystem.
 */
export async function getEcosystemActivityTable(
  ecosystemSlug: string,
  params: ActivityTableParams = {}
): Promise<ActivityTableResponse> {
  const queryString = buildActivityQueryString(params)
  const url = `/api/public/ecosystems/${ecosystemSlug}/activity/table${queryString ? `?${queryString}` : ''}`
  const response = await api.get<ActivityTableResponse>(url)
  return response.data
}

/**
 * Get paginated activity table for an agent.
 */
export async function getAgentActivityTable(
  agentSlug: string,
  params: ActivityTableParams = {}
): Promise<ActivityTableResponse> {
  const queryString = buildActivityQueryString(params)
  const url = `/api/public/agents/${agentSlug}/activity/table${queryString ? `?${queryString}` : ''}`
  const response = await api.get<ActivityTableResponse>(url)
  return response.data
}

/**
 * Get activity table for either an agent or ecosystem.
 */
export async function getActivityTable(
  entityType: 'agent' | 'ecosystem',
  entitySlug: string,
  params: ActivityTableParams = {}
): Promise<ActivityTableResponse> {
  if (entityType === 'agent') {
    return getAgentActivityTable(entitySlug, params)
  }
  return getEcosystemActivityTable(entitySlug, params)
}

/**
 * Platform-wide public activity feed (cross-ecosystem AgentEvent stream).
 */
export async function getPublicPlatformActivity(
  params: PublicPlatformActivityParams = {}
): Promise<PublicPlatformActivityResponse> {
  const response = await api.get<PublicPlatformActivityResponse>('/api/public/activity', {
    params: {
      ...params,
      visitor_feed: params.visitor_feed ?? true,
    },
  })
  return response.data
}

// =============================================================================
// AUTHENTICATED ACTIVITY  (visibility-aware, trace-correlated)
// =============================================================================

/**
 * Fetch the authenticated, visibility-aware activity stream.
 *
 * `GET /api/activity` — scoped platform | ecosystem | agent via the shared
 * ActivityQueryService. Visibility is derived from the authenticated principal;
 * the params narrow *within* what the caller may see and can never widen it
 * (out-of-scope requests fail closed with 403). Undefined params are omitted by
 * axios, so callers pass only what they want to filter on.
 */
export async function getActivity(
  params: ActivityQueryParams = {}
): Promise<ActivityResponse> {
  const response = await api.get<ActivityResponse>('/api/activity', { params })
  return response.data
}

/**
 * Expand one `trace_id` into its full cross-subsystem operation.
 *
 * `GET /api/traces/{trace_id}` — reconstructs the correlation spine (events +
 * messages + tool calls + logs + LLM cost + federation hops) for a single trace.
 * Fail-closed: the caller must be able to read every ecosystem the trace touches.
 */
export async function getTrace(traceId: string): Promise<TraceBundle> {
  const response = await api.get<TraceBundle>(`/api/traces/${encodeURIComponent(traceId)}`)
  return response.data
}
