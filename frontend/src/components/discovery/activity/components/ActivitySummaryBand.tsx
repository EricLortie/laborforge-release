import React from 'react'
import CategoryIcon from '@mui/icons-material/Category'
import AgentsIcon from '@mui/icons-material/People'
import TotalIcon from '@mui/icons-material/Timeline'
import TodayIcon from '@mui/icons-material/TrendingUp'
import { GameMetricCard, GameStatsGrid } from '../../../game'
import { formatCategoryName } from '../utils/activityStats'
import type { ActivityStats } from '../utils/activityStats'
/**
 * ActivitySummaryBand Component
 *
 * Displays summary statistics using GameMetricCard tiles.
 */

export interface ActivitySummaryBandProps {
  stats: ActivityStats
}

export function ActivitySummaryBand({ stats }: ActivitySummaryBandProps) {
  return (
    <GameStatsGrid
      columns={{ xs: 1, sm: 2, md: 4 }}
      balanced
      density="compact"
      agentSection="activity-metrics"
    >
      <GameMetricCard
        value={stats.todayCount}
        label="Today's Activity"
        icon={<TodayIcon sx={{ fontSize: 18 }} />}
        animated={false}
        size="sm"
        agentId="metric-today"
      />
      <GameMetricCard
        value={stats.totalCount.toLocaleString()}
        label="Total Events"
        icon={<TotalIcon sx={{ fontSize: 18 }} />}
        animated={false}
        size="sm"
        agentId="metric-total"
      />
      <GameMetricCard
        value={stats.topCategory ? formatCategoryName(stats.topCategory) : '-'}
        label="Top Category"
        icon={<CategoryIcon sx={{ fontSize: 18 }} />}
        animated={false}
        size="sm"
        agentId="metric-category"
      />
      <GameMetricCard
        value={stats.activeAgentCount}
        label="Active Agents"
        icon={<AgentsIcon sx={{ fontSize: 18 }} />}
        animated={false}
        size="sm"
        agentId="metric-agents"
      />
    </GameStatsGrid>
  )
}

export default ActivitySummaryBand
