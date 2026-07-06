import React from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import RunningIcon from '@mui/icons-material/PlayArrow'
import PendingIcon from '@mui/icons-material/Schedule'
import { Box, Stack, Typography } from '@mui/material'
import LoadingSpinner from '../../../components/LoadingSpinner'
import { EmptyState } from '../components/InsightPrimitives'
import { useWorkflowStats } from '../hooks/useAnalyticsHooks'
import {
  formatCurrency,
  formatDuration,
  formatNumber,
  formatPercentage,
} from '../utils/formatters'
import {
  GameAlert,
  GameChip,
  GameDataTable,
  GameMetricCard,
  GamePanel,
  GameStatsGrid,
} from '../../../components/game'
import type { GameTableColumn } from '../../../components/game'

/**
 * Workflow Analytics Panel
 *
 * Workflow overview, executions, node performance, top workflows.
 * Migrated to game primitives — see
 * docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface WorkflowAnalyticsPanelProps {
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  density?: 'summary' | 'expanded'
}

interface NodeStatRow extends Record<string, unknown> {
  node_type: string
  execution_count: number
  success_rate: number
  average_duration_ms: number
  p95_duration_ms: number
  total_cost: number
}

interface WorkflowRow extends Record<string, unknown> {
  workflow_name: string
  execution_count: number
  success_rate: number
  average_duration_seconds: number
  total_cost: number
}

const successRateColor = (rate: number): 'success' | 'warning' | 'danger' => {
  if (rate >= 95) return 'success'
  if (rate >= 80) return 'warning'
  return 'danger'
}

const sectionLabelSx = {
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.85rem',
  color: 'var(--game-text-muted)',
  textTransform: 'uppercase' as const,
  letterSpacing: '0.05em',
  mb: 1,
}

export const WorkflowAnalyticsPanel: React.FC<WorkflowAnalyticsPanelProps> = ({
  ecosystemId,
  timeRange = '7d',
  density = 'summary',
}) => {
  const { data, isLoading, error } = useWorkflowStats({
    ecosystemId,
    timeRange,
    includeNodes: density === 'expanded',
    includeLeaderboard: density === 'expanded',
    includePromptGraphs: true,
  })

  if (isLoading) {
    return (
      <GamePanel
        title="Workflow Analytics"
        icon={<WorkflowIcon />}
        agentId="workflow-analytics-panel"
      >
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <LoadingSpinner message="Loading workflow analytics..." />
        </Box>
      </GamePanel>
    )
  }

  if (error) {
    return (
      <GamePanel
        title="Workflow Analytics"
        icon={<WorkflowIcon />}
        agentId="workflow-analytics-panel"
      >
        <GameAlert severity="error">
          Failed to load workflow analytics: {error.message}
        </GameAlert>
      </GamePanel>
    )
  }

  if (!data?.success || !data.data) {
    return (
      <GamePanel
        title="Workflow Analytics"
        icon={<WorkflowIcon />}
        agentId="workflow-analytics-panel"
      >
        <EmptyState
          title="No Workflow Data"
          description="No workflow analytics available for the selected time range."
        />
      </GamePanel>
    )
  }

  const {
    overview,
    execution_summary,
    node_stats,
    workflow_leaderboard,
    prompt_graph_overview,
  } = data.data

  const totalWorkflows = overview?.total_workflows ?? 0
  const activeWorkflows = overview?.active_workflows ?? 0
  const inactiveWorkflows = overview?.inactive_workflows ?? 0
  const totalExecutions = execution_summary?.total_executions ?? 0
  const successRate = execution_summary?.success_rate ?? 0
  const avgDurationSec = execution_summary?.average_duration_seconds ?? 0
  const totalCost = execution_summary?.total_cost ?? 0
  const completed = execution_summary?.completed ?? 0
  const failed = execution_summary?.failed ?? 0
  const running = execution_summary?.running ?? 0
  const pending = execution_summary?.pending ?? 0
  const executionsByTrigger = execution_summary?.executions_by_trigger ?? {}
  const hasTriggers = Object.keys(executionsByTrigger).length > 0

  const promptGraphTotal = prompt_graph_overview?.total_graphs ?? 0
  const promptGraphExecutions = prompt_graph_overview?.total_executions ?? 0
  const promptGraphAvgTokens = prompt_graph_overview?.average_tokens_per_execution ?? 0
  const promptGraphCost = prompt_graph_overview?.total_cost ?? 0
  const hasPromptGraphs = !!prompt_graph_overview

  const nodeRows = ((node_stats ?? []).slice(0, 10)) as unknown as NodeStatRow[]
  const workflowRows = ((workflow_leaderboard ?? []).slice(0, 10)) as unknown as WorkflowRow[]

  const nodeColumns: GameTableColumn<NodeStatRow>[] = [
    {
      key: 'node_type',
      label: 'Node Type',
      render: (_v, row) => (
        <Typography sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}>
          {row.node_type}
        </Typography>
      ),
    },
    {
      key: 'execution_count',
      label: 'Executions',
      align: 'right',
      render: (_v, row) => formatNumber(row.execution_count),
    },
    {
      key: 'success_rate',
      label: 'Success Rate',
      align: 'right',
      render: (_v, row) => (
        <GameChip
          label={formatPercentage(row.success_rate)}
          size="sm"
          color={successRateColor(row.success_rate)}
          variant="outlined"
        />
      ),
    },
    {
      key: 'average_duration_ms',
      label: 'Avg Duration',
      align: 'right',
      render: (_v, row) => formatDuration(row.average_duration_ms),
    },
    {
      key: 'p95_duration_ms',
      label: 'P95 Duration',
      align: 'right',
      render: (_v, row) => formatDuration(row.p95_duration_ms),
    },
    {
      key: 'total_cost',
      label: 'Cost',
      align: 'right',
      render: (_v, row) => formatCurrency(row.total_cost),
    },
  ]

  const workflowColumns: GameTableColumn<WorkflowRow>[] = [
    {
      key: 'workflow_name',
      label: 'Workflow Name',
      render: (_v, row) => (
        <Typography sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}>
          {row.workflow_name}
        </Typography>
      ),
    },
    {
      key: 'execution_count',
      label: 'Executions',
      align: 'right',
      render: (_v, row) => formatNumber(row.execution_count),
    },
    {
      key: 'success_rate',
      label: 'Success Rate',
      align: 'right',
      render: (_v, row) => (
        <GameChip
          label={formatPercentage(row.success_rate)}
          size="sm"
          color={successRateColor(row.success_rate)}
          variant="outlined"
        />
      ),
    },
    {
      key: 'average_duration_seconds',
      label: 'Avg Duration',
      align: 'right',
      render: (_v, row) => formatDuration(row.average_duration_seconds * 1000),
    },
    {
      key: 'total_cost',
      label: 'Total Cost',
      align: 'right',
      render: (_v, row) => formatCurrency(row.total_cost),
    },
  ]

  return (
    <GamePanel
      title="Workflow Analytics"
      subtitle={`Last ${timeRange} • ${formatNumber(totalWorkflows)} workflow definitions`}
      icon={<WorkflowIcon />}
      glowColor="var(--game-primary)"
      agentId="workflow-analytics-panel"
      agentSection="workflow-analytics"
    >
      <Stack spacing={3}>
        {/* KPI overview */}
        <GameStatsGrid density="comfortable" agentSection="workflow-kpis">
          <GameMetricCard
            value={totalWorkflows}
            label="Workflow Definitions"
            icon={<WorkflowIcon />}
            glowColor="var(--game-primary)"
            tooltip={`${activeWorkflows} active • ${inactiveWorkflows} inactive`}
          />
          <GameMetricCard
            value={totalExecutions}
            label="Workflow Runs"
            glowColor="var(--game-success)"
            tooltip={`${formatPercentage(successRate)} success rate`}
          />
          <GameMetricCard
            value={formatDuration(avgDurationSec * 1000)}
            label="Avg Duration"
            glowColor="var(--game-info)"
          />
          <GameMetricCard
            value={formatCurrency(totalCost)}
            label="Total Cost"
            glowColor="var(--game-warning)"
          />
        </GameStatsGrid>

        {/* Status + Triggers side-by-side */}
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: hasTriggers ? '1fr 1fr' : '1fr' },
          }}
        >
          <Box>
            <Typography sx={sectionLabelSx}>Execution Status</Typography>
            <Stack spacing={1}>
              {[
                { icon: <CheckCircleIcon fontSize="small" sx={{ color: 'var(--game-success)' }} />, label: 'Completed', value: completed, color: 'success' as const },
                { icon: <ErrorIcon fontSize="small" sx={{ color: 'var(--game-danger)' }} />, label: 'Failed', value: failed, color: 'danger' as const },
                { icon: <RunningIcon fontSize="small" sx={{ color: 'var(--game-info)' }} />, label: 'Running', value: running, color: 'info' as const },
                { icon: <PendingIcon fontSize="small" sx={{ color: 'var(--game-warning)' }} />, label: 'Pending', value: pending, color: 'warning' as const },
              ].map((row) => (
                <Box
                  key={row.label}
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                  }}
                >
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    {row.icon}
                    <Typography
                      sx={{ color: 'var(--game-text-primary)', fontSize: '0.9rem' }}
                    >
                      {row.label}
                    </Typography>
                  </Box>
                  <GameChip
                    label={formatNumber(row.value)}
                    size="sm"
                    color={row.color}
                    variant="outlined"
                  />
                </Box>
              ))}
            </Stack>
          </Box>

          {hasTriggers && (
            <Box>
              <Typography sx={sectionLabelSx}>Trigger Types</Typography>
              <Stack spacing={1}>
                {Object.entries(executionsByTrigger).map(([trigger, count]) => (
                  <Box
                    key={trigger}
                    sx={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                    }}
                  >
                    <Typography
                      sx={{
                        color: 'var(--game-text-primary)',
                        fontSize: '0.9rem',
                        textTransform: 'capitalize',
                      }}
                    >
                      {trigger}
                    </Typography>
                    <GameChip
                      label={formatNumber(count as number)}
                      size="sm"
                      variant="outlined"
                    />
                  </Box>
                ))}
              </Stack>
            </Box>
          )}
        </Box>

        {/* Prompt Graph Overview */}
        {hasPromptGraphs && (
          <Box>
            <Typography sx={sectionLabelSx}>Prompt Graphs</Typography>
            <GameStatsGrid density="compact" agentSection="workflow-prompt-graphs">
              <GameMetricCard
                value={promptGraphTotal}
                label="Total Graphs"
                size="sm"
                glowColor="var(--game-primary)"
              />
              <GameMetricCard
                value={promptGraphExecutions}
                label="Executions"
                size="sm"
                glowColor="var(--game-success)"
              />
              <GameMetricCard
                value={promptGraphAvgTokens}
                label="Avg Tokens"
                size="sm"
                glowColor="var(--game-info)"
              />
              <GameMetricCard
                value={formatCurrency(promptGraphCost)}
                label="Cost"
                size="sm"
                glowColor="var(--game-warning)"
              />
            </GameStatsGrid>
          </Box>
        )}

        {/* Node Performance Table */}
        {density === 'expanded' && nodeRows.length > 0 && (
          <Box>
            <Typography sx={sectionLabelSx}>Node Performance</Typography>
            <GameDataTable<NodeStatRow>
              columns={nodeColumns}
              data={nodeRows}
              getRowKey={(row, index) => `${row.node_type}-${index}`}
              size="sm"
              hoverable
              agentId="workflow-node-stats-table"
            />
          </Box>
        )}

        {/* Workflow Leaderboard Table */}
        {density === 'expanded' && workflowRows.length > 0 && (
          <Box>
            <Typography sx={sectionLabelSx}>Most Executed Workflows</Typography>
            <GameDataTable<WorkflowRow>
              columns={workflowColumns}
              data={workflowRows}
              getRowKey={(row, index) => `${row.workflow_name}-${index}`}
              size="sm"
              hoverable
              agentId="workflow-leaderboard-table"
            />
          </Box>
        )}
      </Stack>
    </GamePanel>
  )
}

export default WorkflowAnalyticsPanel
