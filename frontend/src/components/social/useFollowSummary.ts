import { useEffect } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getFollowSummary, getFollowSummaryBatch } from '../../api/social'
import type { FollowSummary } from '../../api/social'
import { useSession } from '../SessionManager'

type FollowTargetType = 'user' | 'agent' | 'ecosystem'

export function useFollowSummary(
  targetType: FollowTargetType,
  targetId: number,
  params: {
    acting_type?: 'user' | 'agent'
    acting_id?: number
  } = {}
) {
  // `/api/social/follows/summary` is auth-gated and returns 401/403 for
  // anonymous visitors. On the discover landing the page renders dozens of
  // agent cards each with a FollowButton, which turns into dozens of 401s
  // per load. Skip the query entirely when unauthenticated — the button
  // already renders its logged-out CTA from static state.
  const { isAuthenticated } = useSession()
  return useQuery({
    queryKey: ['follow-summary', targetType, targetId, params.acting_type, params.acting_id],
    queryFn: () =>
      getFollowSummary(targetType, targetId, {
        acting_type: params.acting_type,
        acting_id: params.acting_id,
      }),
    enabled: isAuthenticated && targetId > 0,
    staleTime: 15_000,
  })
}

/**
 * Prefetch follow summaries for a list of targets in a single request and
 * seed each one into the React Query cache under the same key shape that
 * `useFollowSummary` uses. Existing per-card consumers (e.g. `FollowButton`)
 * then find populated cache entries on mount and skip their individual
 * `GET /follows/summary` calls.
 *
 * Use this on list / grid surfaces where a row of FollowButtons would
 * otherwise produce N requests — `/discover`, the ecosystem listings, agent
 * leaderboards, anywhere a single page renders ≥3 follow targets at once.
 *
 * No-op when:
 *   - the viewer is unauthenticated (the per-target query is disabled too),
 *   - the target list is empty,
 *   - the seed has already happened for the same list (React Query's
 *     `staleTime` deduplicates the batch fetch itself for 15 s).
 */
export function usePrefetchFollowSummaries(
  targetType: FollowTargetType,
  targetIds: number[],
  params: {
    acting_type?: 'user' | 'agent'
    acting_id?: number
  } = {},
): void {
  const { isAuthenticated } = useSession()
  const queryClient = useQueryClient()
  const enabled = isAuthenticated && targetIds.length > 0
  const stableIdsKey = targetIds.join(',')

  const { data } = useQuery({
    queryKey: [
      'follow-summary-batch',
      targetType,
      stableIdsKey,
      params.acting_type,
      params.acting_id,
    ],
    queryFn: () =>
      getFollowSummaryBatch(targetType, targetIds, {
        acting_type: params.acting_type,
        acting_id: params.acting_id,
      }),
    enabled,
    staleTime: 15_000,
  })

  useEffect(() => {
    if (!data?.items) return
    for (const item of data.items) {
      if (!item.summary) continue
      queryClient.setQueryData<FollowSummary>(
        ['follow-summary', targetType, item.target_id, params.acting_type, params.acting_id],
        item.summary,
      )
    }
    // We deliberately only re-seed when the batch data identity changes —
    // not on every render of the consumer.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, targetType, params.acting_type, params.acting_id])
}
