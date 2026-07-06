import { useMemo } from 'react'
import type { ActivityTableItem } from '../../../../types/activity'
import { groupItemsByTime, type TimeGroup } from '../utils/timeGrouping'
/**
 * useActivityTimeGroups Hook
 *
 * Computes time-grouped activity items from raw data.
 */



export interface UseActivityTimeGroupsReturn {
  timeGroups: TimeGroup[]
  hasGroups: boolean
}

/**
 * Hook for grouping activity items by time period.
 */
export function useActivityTimeGroups(
  items: ActivityTableItem[]
): UseActivityTimeGroupsReturn {
  const timeGroups = useMemo(() => groupItemsByTime(items), [items])

  return {
    timeGroups,
    hasGroups: timeGroups.length > 0,
  }
}

export default useActivityTimeGroups
