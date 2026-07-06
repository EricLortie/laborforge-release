import React from 'react'
import AnalyticsIcon from '@mui/icons-material/Analytics'
import DataUsageIcon from '@mui/icons-material/DataUsage'
import ErrorIcon from '@mui/icons-material/Error'
import SpeedIcon from '@mui/icons-material/Speed'
import { Box, Grid, Typography } from '@mui/material'
import { RawBarChart } from '../../../components/AnalyticsCharts'
import { GameMetricCard, GamePanel } from '../../../components/game'
import { PanelProps } from '../orchestrator/types'
import { objectToBarData } from '../utils/chartHelpers'
import { formatNumber, formatPercentage } from '../utils/formatters'
/**
 * Log Stats Panel
 *
 * Shows log-level statistics and performance metrics.
 * Available in both platform and ecosystem scopes.
 */



/**
 * LogStatsPanel
 *
 * Displays log-level distribution and performance metrics
 * like error rates and response time percentiles.
 */
export const LogStatsPanel: React.FC<PanelProps> = ({ data }) => {
  const logStats = data.logStats

  if (!logStats) {
    return null
  }

  const logLevels = logStats.log_levels ?? {}
  const performanceMetrics = logStats.performance_metrics ?? {}

  return (
    <GamePanel
      title="Log Statistics"
      icon={<AnalyticsIcon />}
      variant="default"
      glowColor="var(--game-secondary)"
      agentId="log-stats-panel"
      agentSection="analytics"
    >
      <Grid container spacing={3}>
        {/* Log level distribution */}
        <Grid item xs={12} md={6}>
          <Typography
            variant="subtitle2"
            sx={{
              mb: 2,
              color: 'rgba(255, 255, 255, 0.7)',
              fontFamily: '"Rajdhani", sans-serif',
              fontWeight: 600,
            }}
          >
            Log Level Distribution
          </Typography>
          <RawBarChart
            data={objectToBarData(logLevels)}
            height={200}
          />
        </Grid>

        {/* Performance metrics */}
        <Grid item xs={12} md={6}>
          <Typography
            variant="subtitle2"
            sx={{
              mb: 2,
              color: 'rgba(255, 255, 255, 0.7)',
              fontFamily: '"Rajdhani", sans-serif',
              fontWeight: 600,
            }}
          >
            Performance Metrics
          </Typography>

          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
            {performanceMetrics.error_rate !== undefined && (
              <GameMetricCard
                label="Error Rate"
                value={formatPercentage(performanceMetrics.error_rate)}
                icon={<ErrorIcon />}
                size="sm"
                glowColor={performanceMetrics.error_rate > 0.05 ? '#ef4444' : '#22c55e'}
                agentId="metric-error-rate"
              />
            )}

            {performanceMetrics.p95_response_time !== undefined && (
              <GameMetricCard
                label="P95 Response Time"
                value={`${Math.round(performanceMetrics.p95_response_time)} ms`}
                icon={<SpeedIcon />}
                size="sm"
                glowColor={performanceMetrics.p95_response_time > 1000 ? '#f59e0b' : '#00d4ff'}
                agentId="metric-p95-response"
              />
            )}

            {performanceMetrics.total_requests !== undefined && (
              <GameMetricCard
                label="Total Requests"
                value={formatNumber(performanceMetrics.total_requests)}
                icon={<DataUsageIcon />}
                size="sm"
                glowColor="var(--game-primary)"
                agentId="metric-total-requests"
              />
            )}
          </Box>
        </Grid>
      </Grid>
    </GamePanel>
  )
}

