import type { ActivityTableItem } from '../../../../types/activity'
import { countTodayItems } from './timeGrouping'
/**
 * Activity Statistics Utilities
 *
 * Functions for computing summary statistics from activity data.
 */



export interface ActivityStats {
  todayCount: number
  totalCount: number
  topCategory: string | null
  activeAgentCount: number
}

export interface AgentActivityCount {
  agentSlug: string
  agentName: string
  agentAvatarUrl?: string
  count: number
}

/**
 * Compute summary statistics from activity items.
 */
export function computeActivityStats(
  items: ActivityTableItem[],
  totalFromApi: number
): ActivityStats {
  const todayCount = countTodayItems(items)

  // Count by category
  const categoryCounts = new Map<string, number>()
  for (const item of items) {
    const count = categoryCounts.get(item.category) || 0
    categoryCounts.set(item.category, count + 1)
  }

  // Find top category
  let topCategory: string | null = null
  let topCategoryCount = 0
  for (const [category, count] of categoryCounts.entries()) {
    if (count > topCategoryCount) {
      topCategory = category
      topCategoryCount = count
    }
  }

  // Count unique agents
  const agentSlugs = new Set<string>()
  for (const item of items) {
    if (item.agent_slug) {
      agentSlugs.add(item.agent_slug)
    }
  }

  return {
    todayCount,
    totalCount: totalFromApi,
    topCategory,
    activeAgentCount: agentSlugs.size,
  }
}

/**
 * Compute agent activity counts for leaderboard.
 */
export function computeAgentActivityCounts(
  items: ActivityTableItem[]
): AgentActivityCount[] {
  const agentMap = new Map<
    string,
    { name: string; avatarUrl?: string; count: number }
  >()

  for (const item of items) {
    if (item.agent_slug && item.agent_name) {
      const existing = agentMap.get(item.agent_slug)
      if (existing) {
        existing.count++
      } else {
        agentMap.set(item.agent_slug, {
          name: item.agent_name,
          avatarUrl: item.agent_avatar_url,
          count: 1,
        })
      }
    }
  }

  // Convert to array and sort by count descending
  const result: AgentActivityCount[] = []
  for (const [slug, data] of agentMap.entries()) {
    result.push({
      agentSlug: slug,
      agentName: data.name,
      agentAvatarUrl: data.avatarUrl,
      count: data.count,
    })
  }

  result.sort((a, b) => b.count - a.count)

  return result
}

/**
 * Format category name for display.
 */
export function formatCategoryName(category: string): string {
  return category.charAt(0).toUpperCase() + category.slice(1)
}
