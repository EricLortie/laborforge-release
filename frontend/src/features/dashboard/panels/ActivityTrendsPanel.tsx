import React, { useMemo } from 'react'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import { Box, Typography } from '@mui/material'
import { RawLineChart } from '../../../components/AnalyticsCharts'
import { GameAlert, GamePanel } from '../../../components/game'
import { PanelProps } from '../orchestrator/types'
import { buildGrowthChartData } from '../utils/chartHelpers'
/**
 * Activity Trends Panel
 *
 * Shows time-series data for activity growth (users, agents, conversations).
 * Available in both platform and ecosystem scopes.
 */



/**
 * ActivityTrendsPanel
 *
 * Visualizes platform or ecosystem growth over time using a line chart.
 */
export const ActivityTrendsPanel: React.FC<PanelProps> = ({ data, scope }) => {
  const { scopeType } = scope

  const growthChart = useMemo(
    () => buildGrowthChartData(data?.growth, scopeType === 'platform' ? 'platform' : 'ecosystem'),
    [data?.growth, scopeType]
  )

  if (!data?.growth || growthChart.labels.length === 0) {
    return (
      <GamePanel
        title="Activity Trends"
        icon={<TrendingUpIcon />}
        variant="default"
        glowColor="var(--game-primary)"
        agentId="activity-trends-panel"
        agentSection="analytics"
      >
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <GameAlert severity="info" variant="standard">
            No growth data available for the selected time range
          </GameAlert>
        </Box>
      </GamePanel>
    )
  }

  return (
    <GamePanel
      title="Activity Trends"
      icon={<TrendingUpIcon />}
      variant="default"
      glowColor="var(--game-primary)"
      agentId="activity-trends-panel"
      agentSection="analytics"
    >
      <RawLineChart
        data={growthChart}
        height={280}
      />
    </GamePanel>
  )
}

