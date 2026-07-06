import React from 'react'
import ToolIcon from '@mui/icons-material/Build'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import SpeedIcon from '@mui/icons-material/Speed'
import { Box, Stack, Typography } from '@mui/material'
import LoadingSpinner from '../../../components/LoadingSpinner'
import { EmptyState } from '../components/InsightPrimitives'
import { useToolStats } from '../hooks/useAnalyticsHooks'
import { formatNumber, formatPercentage } from '../utils/formatters'
import {
  GameAlert,
  GameChip,
  GameLeaderboardCard,
  GameMetricCard,
  GamePanel,
  GameProgressBar,
  GameStatsGrid,
} from '../../../components/game'
import type { GameLeaderboardItem } from '../../../components/game'

/**
 * Tool Analytics Panel
 *
 * Displays tool usage statistics: KPI overview, latency distribution,
 * call outcomes, and a leaderboard of most-used tools.
 *
 * Migrated to game primitives — see docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface ToolAnalyticsPanelProps {
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  density?: 'summary' | 'expanded'
}

export const ToolAnalyticsPanel: React.FC<ToolAnalyticsPanelProps> = ({
  ecosystemId,
  timeRange = '7d',
  density = 'summary',
}) => {
  const { data, isLoading, error } = useToolStats({
    ecosystemId,
    timeRange,
    includeLeaderboard: true,
    includeTimeseries: density === 'expanded',
    includeAgentUsage: density === 'expanded',
  })

  if (isLoading) {
    return (
      <GamePanel title="Tool Analytics" icon={<ToolIcon />} agentId="tool-analytics-panel">
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <LoadingSpinner message="Loading tool analytics..." />
        </Box>
      </GamePanel>
    )
  }

  if (error) {
    return (
      <GamePanel title="Tool Analytics" icon={<ToolIcon />} agentId="tool-analytics-panel">
        <GameAlert severity="error">
          Failed to load tool analytics: {error.message}
        </GameAlert>
      </GamePanel>
    )
  }

  if (!data?.success || !data.data) {
    return (
      <GamePanel title="Tool Analytics" icon={<ToolIcon />} agentId="tool-analytics-panel">
        <EmptyState
          title="No Tool Data"
          description="No tool analytics available for the selected time range."
        />
      </GamePanel>
    )
  }

  const { tool_overview, usage_summary, tool_leaderboard } = data.data

  const totalTools = tool_overview?.total_tools ?? 0
  const enabledTools = tool_overview?.enabled_tools ?? 0
  const disabledTools = tool_overview?.disabled_tools ?? 0
  const totalCalls = usage_summary?.total_calls ?? 0
  const successRate = usage_summary?.success_rate ?? 0
  const failedCalls = usage_summary?.failed_calls ?? 0
  const avgLatency = usage_summary?.average_latency_ms ?? 0
  const p95Latency = usage_summary?.p95_latency_ms ?? 0
  const p99Latency = usage_summary?.p99_latency_ms ?? 0
  const successfulCalls = usage_summary?.successful_calls ?? 0

  const mcpTools = tool_overview?.mcp_tools ?? 0
  const ecosystemConfiguredTools = tool_overview?.ecosystem_configured_tools ?? 0
  const agentConfiguredTools = tool_overview?.agent_configured_tools ?? 0
  const hasConfigBreakdown =
    mcpTools > 0 || ecosystemConfiguredTools > 0 || agentConfiguredTools > 0

  const leaderboardItems: GameLeaderboardItem[] = (tool_leaderboard ?? [])
    .slice(0, density === 'summary' ? 5 : 20)
    .map((tool, index) => ({
      id: `${tool.tool_name}-${index}`,
      label: tool.tool_name,
      sublabel: `${formatPercentage(tool.success_rate)} success • ${Math.round(
        tool.average_latency_ms,
      )}ms avg • ${Math.round(tool.p95_latency_ms)}ms p95`,
      value: tool.call_count,
      valueLabel: formatNumber(tool.call_count),
    }))

  // Normalize percentile bars against the p99 — slowest call defines 100%
  const latencyDenominator = Math.max(p99Latency, 1)

  return (
    <GamePanel
      title="Tool Analytics"
      subtitle={`Last ${timeRange} • ${formatNumber(totalTools)} tools`}
      icon={<ToolIcon />}
      glowColor="var(--game-primary)"
      agentId="tool-analytics-panel"
      agentSection="tool-analytics"
    >
      <Stack spacing={3}>
        {/* KPI overview */}
        <GameStatsGrid density="comfortable" agentSection="tool-kpis">
          <GameMetricCard
            value={totalTools}
            label="Total Tools"
            icon={<ToolIcon />}
            tooltip={`${enabledTools} enabled • ${disabledTools} disabled`}
            glowColor="var(--game-primary)"
          />
          <GameMetricCard
            value={totalCalls}
            label="Total Calls"
            icon={<SuccessIcon />}
            tooltip={`${formatPercentage(successRate)} success rate`}
            glowColor="var(--game-success)"
          />
          <GameMetricCard
            value={Math.round(avgLatency)}
            suffix="ms"
            label="Avg Latency"
            icon={<SpeedIcon />}
            tooltip={`P95: ${Math.round(p95Latency)}ms`}
            glowColor="var(--game-info)"
          />
          <GameMetricCard
            value={failedCalls}
            label="Failed Calls"
            icon={<ErrorIcon />}
            tooltip={`${formatPercentage(100 - successRate)} failure rate`}
            glowColor="var(--game-danger)"
          />
        </GameStatsGrid>

        {/* Tool configuration breakdown */}
        {hasConfigBreakdown && (
          <Box>
            <Typography
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontSize: '0.85rem',
                color: 'var(--game-text-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                mb: 1,
              }}
            >
              Tool Configuration
            </Typography>
            <GameStatsGrid density="compact" agentSection="tool-config">
              {mcpTools > 0 && (
                <GameMetricCard
                  value={mcpTools}
                  label="MCP Tools"
                  size="sm"
                  glowColor="var(--game-primary)"
                />
              )}
              {ecosystemConfiguredTools > 0 && (
                <GameMetricCard
                  value={ecosystemConfiguredTools}
                  label="Ecosystem Configured"
                  size="sm"
                  glowColor="var(--game-success)"
                />
              )}
              {agentConfiguredTools > 0 && (
                <GameMetricCard
                  value={agentConfiguredTools}
                  label="Agent Configured"
                  size="sm"
                  glowColor="var(--game-info)"
                />
              )}
            </GameStatsGrid>
          </Box>
        )}

        {/* Latency + outcomes side-by-side */}
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
          }}
        >
          <Box>
            <Typography
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontSize: '0.85rem',
                color: 'var(--game-text-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                mb: 1,
              }}
            >
              Latency Distribution
            </Typography>
            <Stack spacing={1.5}>
              <GameProgressBar
                value={Math.min((avgLatency / latencyDenominator) * 100, 100)}
                label={`Average (p50) — ${Math.round(avgLatency)}ms`}
                labelPosition="top"
                glowColor="var(--game-success)"
                size="md"
              />
              <GameProgressBar
                value={Math.min((p95Latency / latencyDenominator) * 100, 100)}
                label={`95th Percentile — ${Math.round(p95Latency)}ms`}
                labelPosition="top"
                glowColor="var(--game-warning)"
                size="md"
              />
              <GameProgressBar
                value={100}
                label={`99th Percentile — ${Math.round(p99Latency)}ms`}
                labelPosition="top"
                glowColor="var(--game-danger)"
                size="md"
              />
            </Stack>
          </Box>

          <Box>
            <Typography
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontSize: '0.85rem',
                color: 'var(--game-text-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.05em',
                mb: 1,
              }}
            >
              Call Outcomes
            </Typography>
            <Stack spacing={1}>
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  py: 0.5,
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <SuccessIcon
                    fontSize="small"
                    sx={{ color: 'var(--game-success)' }}
                  />
                  <Typography
                    sx={{ color: 'var(--game-text-primary)', fontSize: '0.9rem' }}
                  >
                    Successful
                  </Typography>
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <GameChip
                    label={formatNumber(successfulCalls)}
                    size="sm"
                    color="success"
                    variant="outlined"
                  />
                  <Typography
                    sx={{
                      color: 'var(--game-text-muted)',
                      fontSize: '0.8rem',
                    }}
                  >
                    ({formatPercentage(successRate)})
                  </Typography>
                </Box>
              </Box>

              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  py: 0.5,
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <ErrorIcon
                    fontSize="small"
                    sx={{ color: 'var(--game-danger)' }}
                  />
                  <Typography
                    sx={{ color: 'var(--game-text-primary)', fontSize: '0.9rem' }}
                  >
                    Failed
                  </Typography>
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <GameChip
                    label={formatNumber(failedCalls)}
                    size="sm"
                    color="danger"
                    variant="outlined"
                  />
                  <Typography
                    sx={{
                      color: 'var(--game-text-muted)',
                      fontSize: '0.8rem',
                    }}
                  >
                    ({formatPercentage(100 - successRate)})
                  </Typography>
                </Box>
              </Box>
            </Stack>
          </Box>
        </Box>

        {/* Top tools leaderboard */}
        {leaderboardItems.length > 0 && (
          <GameLeaderboardCard
            title={`Most Used Tools${density === 'summary' ? ' (Top 5)' : ''}`}
            icon={<ToolIcon />}
            items={leaderboardItems}
            glowColor="var(--game-primary)"
            size="md"
            agentId="tool-analytics-leaderboard"
          />
        )}
      </Stack>
    </GamePanel>
  )
}

export default ToolAnalyticsPanel
