import { useQuery, type UseQueryResult } from '@tanstack/react-query'
import { api } from '../api'

/**
 * Server-canonical agent ranking for a public content piece.
 *
 * Replaces the 4-query waterfall (`public-ecosystem-lite`,
 * `public-agent/admin`, `public-agent/{primarySlug}`,
 * `public-agent/{authorSlug}`) that the content-view sidebar used to
 * stitch together client-side. The backend now owns the
 * `author > primary > admin` ranking, the dedup logic, and the
 * visibility filter; the frontend just renders what comes back in
 * order.
 *
 * Endpoint: `GET /api/public/content/{id}/agents` — see
 * `modules/api/public/content.py::get_public_content_agents`.
 */

/** Roles surfaced by the endpoint, ordered most-to-least relevant. */
export type ContentAgentRole = 'author' | 'primary' | 'admin'

/**
 * Public agent payload shape — same as `/api/public/agents/{slug}`
 * (the canonical `build_public_agent_payload` output), plus `ecosystem`
 * enriched at the endpoint level so consumers can route conversation
 * creation + voice WebSocket targets without a second query.
 */
export interface ContentAgentPayload {
  id: number
  slug: string
  name: string
  display_name?: string | null
  avatar_url?: string | null
  chat_enabled: boolean
  can_chat?: boolean
  chat_policy?: string | null
  chat_rate_limits?: { per_hour?: number; per_day?: number } | null
  chat_unavailable_reason?: string | null
  is_platform_agent?: boolean
  avatar_enabled?: boolean
  ecosystem?: { id: number; slug: string; name: string }
}

export interface ContentAgentEntry {
  role: ContentAgentRole
  agent: ContentAgentPayload
}

export interface ContentAgentsResponse {
  content_id: number
  ecosystem_slug: string
  results: ContentAgentEntry[]
}

/**
 * React Query hook for the content-agents endpoint.
 *
 * `contentId` may be null/undefined while a parent query is still
 * resolving the content row; the query is disabled until it's a
 * positive integer to avoid a wasted request.
 */
export function useContentAgents(
  contentId: number | null | undefined,
): UseQueryResult<ContentAgentsResponse> {
  return useQuery<ContentAgentsResponse>({
    queryKey: ['public-content-agents', contentId],
    queryFn: async () => {
      const response = await api.get<ContentAgentsResponse>(
        `/api/public/content/${contentId}/agents`,
      )
      return response.data
    },
    enabled: typeof contentId === 'number' && contentId > 0,
    retry: 1,
    // The ranking is data-driven (server reads agent.enabled,
    // chat_policy, content.author, etc.). Cache aggressively per
    // session; the user clicking around won't materially change who
    // gets surfaced. Mutations on agent enable/disable invalidate
    // elsewhere — no need to refetch on focus.
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  })
}
