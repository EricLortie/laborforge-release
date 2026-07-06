import { useMemo } from 'react'
import type { ActivityTableItem } from '../../../../types/activity'
import {
  computeActivityStats,
  computeAgentActivityCounts,
  type ActivityStats,
  type AgentActivityCount
} from '../utils/activityStats'
/**
 * useActivityStats Hook
 *
 * Computes summary statistics from activity data.
 */



export interface UseActivityStatsReturn {
  stats: ActivityStats
  agentLeaderboard: AgentActivityCount[]
}

/**
 * Hook for computing activity statistics.
 */
export function useActivityStats(
  items: ActivityTableItem[],
  totalFromApi: number
): UseActivityStatsReturn {
  const stats = useMemo(
    () => computeActivityStats(items, totalFromApi),
    [items, totalFromApi]
  )

  const agentLeaderboard = useMemo(
    () => computeAgentActivityCounts(items),
    [items]
  )

  return {
    stats,
    agentLeaderboard,
  }
}

export default useActivityStats
