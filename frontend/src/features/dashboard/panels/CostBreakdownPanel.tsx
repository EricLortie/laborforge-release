import React from 'react'
import PieChartIcon from '@mui/icons-material/PieChart'
import { Box, Typography } from '@mui/material'
import { RawDoughnutChart } from '../../../components/AnalyticsCharts'
import { GamePanel } from '../../../components/game'
import { PanelProps } from '../orchestrator/types'
import { objectToDoughnutData } from '../utils/chartHelpers'
/**
 * Cost Breakdown Panel
 *
 * Shows cost distribution by provider and ecosystem.
 * Available in both platform and ecosystem scopes (different views).
 */



/**
 * CostBreakdownPanel
 *
 * Visualizes cost distribution using doughnut charts.
 * Platform: shows by ecosystem and by provider
 * Ecosystem: shows by provider only
 */
export const CostBreakdownPanel: React.FC<PanelProps> = ({ data, scope }) => {
  const { scopeType, timeRange } = scope

  // Snapshot v2: allow windowed costs without refetching
  const windowedCosts = (data as any)?.costsByWindow?.[timeRange]
  const costs = windowedCosts || data.costs || {}

  const costByProvider = costs?.cost_by_provider ?? {}
  const costByEcosystem = costs?.cost_by_ecosystem ?? {}

  // Platform view shows both ecosystem and provider breakdown
  if (scopeType === 'platform') {
    return (
      <GamePanel
        title="Cost Breakdown"
        icon={<PieChartIcon />}
        variant="default"
        glowColor="var(--game-accent)"
        agentId="cost-breakdown-panel"
        agentSection="analytics"
      >
        <Box sx={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 3 }}>
          <Box>
            <Typography
              variant="subtitle2"
              sx={{
                mb: 2,
                color: 'var(--game-text-secondary)',
                fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
                fontWeight: 600,
              }}
            >
              By Ecosystem
            </Typography>
            <RawDoughnutChart
              data={objectToDoughnutData(costByEcosystem)}
              height={200}
            />
          </Box>

          <Box>
            <Typography
              variant="subtitle2"
              sx={{
                mb: 2,
                color: 'var(--game-text-secondary)',
                fontFamily: 'var(--game-font-heading, "Rajdhani", sans-serif)',
                fontWeight: 600,
              }}
            >
              By Provider
            </Typography>
            <RawDoughnutChart
              data={objectToDoughnutData(costByProvider)}
              height={200}
            />
          </Box>
        </Box>
      </GamePanel>
    )
  }

  // Ecosystem view shows provider breakdown only
  return (
    <GamePanel
      title="Cost by Provider"
      icon={<PieChartIcon />}
      variant="default"
      glowColor="var(--game-accent)"
      agentId="cost-provider-panel"
      agentSection="analytics"
    >
      <RawDoughnutChart
        data={objectToDoughnutData(costByProvider)}
        height={250}
      />
    </GamePanel>
  )
}
