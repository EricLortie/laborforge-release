import { UseQueryResult, useQuery } from '@tanstack/react-query'
import { getActivity, getTrace } from '../api/activity'
import type { ActivityQueryParams, ActivityResponse, TraceBundle } from '../types/activity'
/**
 * useActivity / useTrace
 *
 * React Query hooks for the authenticated, visibility-aware activity stream
 * (`/api/activity`) and the expand-trace bundle (`/api/traces/{id}`).
 *
 * Deliberately *controlled*: the page owns scope/filter/pagination state and
 * passes a fully-resolved params object. That keeps scope switching (platform →
 * ecosystem → agent) in one place and makes the query key trivially correct —
 * any param change is a new cache entry. (Contrast `usePublicActivity`, which
 * owns its own param state for the simpler per-entity public table.)
 */

/**
 * Fetch a page of authenticated activity.
 *
 * @param params  Fully-resolved query params (scope, ids, filters, pagination).
 * @param enabled Gate the request — e.g. ecosystem scope needs an ecosystem_id,
 *                agent scope needs an agent_id. Defaults to true.
 */
export function useActivity(
  params: ActivityQueryParams,
  enabled = true
): UseQueryResult<ActivityResponse, Error> {
  return useQuery<ActivityResponse, Error>({
    queryKey: ['activity', params],
    queryFn: () => getActivity(params),
    enabled,
    staleTime: 15000,
    refetchOnWindowFocus: false,
  })
}

/**
 * Expand a single trace. Disabled (no request) until a `traceId` is provided,
 * so this hook can be mounted unconditionally and driven by drawer state.
 */
export function useTrace(traceId: string | null): UseQueryResult<TraceBundle, Error> {
  return useQuery<TraceBundle, Error>({
    queryKey: ['trace', traceId],
    queryFn: () => getTrace(traceId as string),
    enabled: !!traceId,
    staleTime: 60000,
    refetchOnWindowFocus: false,
  })
}
