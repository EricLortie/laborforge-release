import {
  compareDesc,
  isThisWeek,
  isToday,
  isYesterday,
  startOfDay
} from 'date-fns'
import type { ActivityTableItem } from '../../../../types/activity'
/**
 * Time Grouping Utilities
 *
 * Functions for grouping activity items by time periods (Today, Yesterday, This Week, Earlier).
 */



export type TimeGroupKey = 'today' | 'yesterday' | 'thisWeek' | 'earlier'

export interface TimeGroup {
  key: TimeGroupKey
  label: string
  items: ActivityTableItem[]
}

/**
 * Get the time group key for a given timestamp.
 */
export function getTimeGroupKey(timestamp: string): TimeGroupKey {
  const date = new Date(timestamp)

  if (isToday(date)) return 'today'
  if (isYesterday(date)) return 'yesterday'
  if (isThisWeek(date, { weekStartsOn: 0 })) return 'thisWeek'
  return 'earlier'
}

/**
 * Get the display label for a time group.
 */
export function getTimeGroupLabel(key: TimeGroupKey): string {
  switch (key) {
    case 'today':
      return 'Today'
    case 'yesterday':
      return 'Yesterday'
    case 'thisWeek':
      return 'This Week'
    case 'earlier':
      return 'Earlier'
  }
}

/**
 * Group activity items by time period.
 * Items within each group are sorted by timestamp descending (most recent first).
 */
export function groupItemsByTime(items: ActivityTableItem[]): TimeGroup[] {
  const groups: Record<TimeGroupKey, ActivityTableItem[]> = {
    today: [],
    yesterday: [],
    thisWeek: [],
    earlier: [],
  }

  // Distribute items into groups
  for (const item of items) {
    const key = getTimeGroupKey(item.timestamp)
    groups[key].push(item)
  }

  // Sort items within each group by timestamp descending
  for (const key of Object.keys(groups) as TimeGroupKey[]) {
    groups[key].sort((a, b) =>
      compareDesc(new Date(a.timestamp), new Date(b.timestamp))
    )
  }

  // Build result array, only including non-empty groups
  const orderedKeys: TimeGroupKey[] = ['today', 'yesterday', 'thisWeek', 'earlier']
  const result: TimeGroup[] = []

  for (const key of orderedKeys) {
    if (groups[key].length > 0) {
      result.push({
        key,
        label: getTimeGroupLabel(key),
        items: groups[key],
      })
    }
  }

  return result
}

/**
 * Count items for today.
 */
export function countTodayItems(items: ActivityTableItem[]): number {
  return items.filter((item) => isToday(new Date(item.timestamp))).length
}
