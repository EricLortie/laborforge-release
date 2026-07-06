import React, { useMemo, useState } from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import MoneyIcon from '@mui/icons-material/AttachMoney'
import ModalityIcon from '@mui/icons-material/Category'
import ModelIcon from '@mui/icons-material/Memory'
import AgentIcon from '@mui/icons-material/SmartToy'
import TokenIcon from '@mui/icons-material/Token'
import TrendIcon from '@mui/icons-material/TrendingUp'
import WarningIcon from '@mui/icons-material/Warning'
import { Box, Grid, Skeleton, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import {
  ArcElement,
  BarElement,
  CategoryScale,
  Chart as ChartJS,
  Filler,
  Legend,
  LineElement,
  LinearScale,
  PointElement,
  Title,
  Tooltip as ChartTooltip
} from 'chart.js'
import { Bar, Doughnut, Line } from 'react-chartjs-2'
import { api } from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  GameAlert,
  GameBadge,
  GameButton,
  GameChartCard,
  GameDataTable,
  GameMetricCard,
  GamePanel,
  GameSelect,
  GameTabPanel,
  GameTabs,
  getGameChartColors,
  getGameChartOptions,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../components/game'
import type { GameTableColumn } from '../components/game'
import {
  useCostByAgent,
  useCostByModality,
  useCostByModel,
  useCostTimeSeries,
  useTokenAnalytics,
  useWorkflowCosts
} from '../hooks/useCostAnalytics'
/**
 * Cost Analytics Page (Gametheme)
 *
 * Ecosystem-scoped cost analytics dashboard using gametheme components.
 * This is part of the authenticated ecosystem backend, not the public /discover pages.
 *
 * Features:
 * - Summary metrics with trend indicators
 * - Cost breakdown by agent, model, modality
 * - Time series trends with period-over-period comparison
 * - Workflow cost tracking
 * - Token analytics with input/output breakdown
 */




// Register Chart.js components
ChartJS.register(
  CategoryScale,
  LinearScale,
  PointElement,
  LineElement,
  BarElement,
  ArcElement,
  Title,
  ChartTooltip,
  Legend,
  Filler
)

// =============================================================================
// TYPES
// =============================================================================

type RangeType = '7d' | '30d' | '90d'
type TabType = 'overview' | 'agents' | 'models' | 'modality' | 'workflows'

interface CostSummary {
  known_cost_usd: number
  estimated_cost_usd: number
  tracked_cost_usd: number
  unknown_cost_count: number
  record_count: number
  breakdown_by_provider: Record<string, number>
  unknown_units_by_type?: Record<string, number>
  pricing_status_counts?: Record<string, number>
  modality_counts?: Record<string, number>
  attribution_gaps?: {
    unattributed_records?: number
    orphan_records?: number
  }
}

// =============================================================================
// HELPER COMPONENTS
// =============================================================================

const MetricSkeleton: React.FC = () => (
  <Box
    sx={{
      p: 2,
      background: 'rgba(15, 20, 30, 0.8)',
      borderRadius: '12px',
      border: '1px solid rgba(255, 255, 255, 0.08)',
    }}
  >
    <Skeleton variant="circular" width={36} height={36} sx={{ bgcolor: 'rgba(255,255,255,0.05)' }} />
    <Skeleton variant="text" width="60%" height={32} sx={{ mt: 1, bgcolor: 'rgba(255,255,255,0.05)' }} />
    <Skeleton variant="text" width="40%" height={20} sx={{ bgcolor: 'rgba(255,255,255,0.05)' }} />
  </Box>
)

// =============================================================================
// MAIN COMPONENT
// =============================================================================

export default function CostAnalyticsPage() {
  const { id: ecosystemId, slug: ecosystemSlug, name: ecosystemName } = useEcosystem()

  const [currentTab, setCurrentTab] = useState<TabType>('overview')
  const [range, setRange] = useState<RangeType>('30d')

  // Common params for all queries
  const params = useMemo(
    () => ({
      scope: 'ecosystem' as const,
      ecosystem_id: ecosystemId,
      range,
    }),
    [ecosystemId, range]
  )

  // Fetch cost summary for unknown count
  const summaryQuery = useQuery({
    queryKey: ['costReportSummary', 'ecosystem', ecosystemId, range],
    queryFn: async () => {
      const res = await api.get<CostSummary>('/api/cost-report/summary', { params })
      return res.data
    },
    staleTime: 30_000,
  })

  // Analytics queries
  const timeSeriesQuery = useCostTimeSeries({
    ...params,
    granularity: 'day',
    include_comparison: true,
  })

  const byAgentQuery = useCostByAgent(params, true)
  const byModelQuery = useCostByModel(params, currentTab === 'overview' || currentTab === 'models')
  const tokenQuery = useTokenAnalytics(params, true)
  const workflowQuery = useWorkflowCosts(params, currentTab === 'overview' || currentTab === 'workflows')
  const modalityQuery = useCostByModality(params, currentTab === 'overview' || currentTab === 'modality')

  // Calculate summary values
  const totalCost = summaryQuery.data?.tracked_cost_usd ?? timeSeriesQuery.data?.comparison?.current_total ?? 0
  const knownSpend = summaryQuery.data?.known_cost_usd || 0
  const estimatedSpend = summaryQuery.data?.estimated_cost_usd || 0
  const previousCost = timeSeriesQuery.data?.comparison?.previous_total || 0
  const costChange = previousCost > 0 ? ((totalCost - previousCost) / previousCost) * 100 : 0
  const totalTokens = tokenQuery.data?.total_tokens || 0
  const unknownCount = summaryQuery.data?.unknown_cost_count || 0
  const unattributedCount = summaryQuery.data?.attribution_gaps?.unattributed_records || 0

  const isLoading =
    timeSeriesQuery.isLoading ||
    byAgentQuery.isLoading ||
    tokenQuery.isLoading ||
    summaryQuery.isLoading

  const hasError =
    timeSeriesQuery.isError ||
    byAgentQuery.isError ||
    byModelQuery.isError ||
    tokenQuery.isError ||
    workflowQuery.isError

  // Tab configuration
  const tabs = [
    { value: 'overview', label: 'Overview', icon: <TrendIcon /> },
    { value: 'agents', label: 'By Agent', icon: <AgentIcon /> },
    { value: 'models', label: 'By Model', icon: <ModelIcon /> },
    { value: 'modality', label: 'By Modality', icon: <ModalityIcon /> },
    { value: 'workflows', label: 'Workflows', icon: <WorkflowIcon /> },
  ]

  // Range options for select
  const rangeOptions = [
    { value: '7d', label: 'Last 7 days' },
    { value: '30d', label: 'Last 30 days' },
    { value: '90d', label: 'Last 90 days' },
  ]

  return (
    <Box
      sx={{ p: 3 }}
      data-game-component="cost-analytics-page"
      data-ecosystem-id={ecosystemId}
    >
      {/* Page Header */}
      <motion.div
        initial={{ opacity: 0, y: -20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
      >
        <Box sx={{ mb: 4 }}>
          <Typography
            variant="h4"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 700,
              color: 'var(--game-text-primary)',
              textShadow: '0 0 30px var(--game-primary-glow)',
              mb: 1,
            }}
          >
            Cost Analytics
          </Typography>
          <Typography
            variant="body2"
            sx={{ color: 'var(--game-text-muted)' }}
          >
            LLM usage costs, token analytics, and spending trends for {ecosystemName}
          </Typography>
        </Box>
      </motion.div>

      {/* Controls Bar */}
      <motion.div
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3, delay: 0.1 }}
      >
        <Box
          sx={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            mb: 3,
            flexWrap: 'wrap',
            gap: 2,
          }}
        >
          <GameTabs
            tabs={tabs}
            value={currentTab}
            onChange={(value) => setCurrentTab(value as TabType)}
            variant="contained"
            size="sm"
          />
          <Box sx={{ minWidth: 150 }}>
            <GameSelect
              value={range}
              onChange={(value) => setRange(value as RangeType)}
              options={rangeOptions}
              gameSize="sm"
              fullWidth
            />
          </Box>
        </Box>
      </motion.div>

      {/* Error Alert */}
      {hasError && (
        <Box sx={{ mb: 3 }}>
          <motion.div
            initial={{ opacity: 0, scale: 0.95 }}
            animate={{ opacity: 1, scale: 1 }}
          >
            <GameAlert
              severity="error"
              title="Data Load Error"
            >
              Failed to load some cost analytics data. Please try again.
            </GameAlert>
          </motion.div>
        </Box>
      )}

      {/* Summary Metrics */}
      <motion.div
        variants={staggerContainerVariants}
        initial="hidden"
        animate="visible"
      >
        <Grid container spacing={2} sx={{ mb: 4 }}>
          <Grid item xs={12} sm={6} md={3}>
            <motion.div variants={staggerItemVariants}>
              {isLoading ? (
                <MetricSkeleton />
              ) : (
                <GameMetricCard
                  value={totalCost}
                  label="Tracked Spend"
                  icon={<MoneyIcon />}
                  currency
                  trend={costChange > 0 ? 'up' : costChange < 0 ? 'down' : 'flat'}
                  trendValue={`${costChange >= 0 ? '+' : ''}${costChange.toFixed(1)}%`}
                  glowColor="var(--game-primary)"
                  tooltip={`Known $${knownSpend.toFixed(4)} + estimated $${estimatedSpend.toFixed(4)}. Unknown-priced activity is separate.`}
                />
              )}
            </motion.div>
          </Grid>
          <Grid item xs={12} sm={6} md={3}>
            <motion.div variants={staggerItemVariants}>
              {isLoading ? (
                <MetricSkeleton />
              ) : (
                <GameMetricCard
                  value={totalTokens}
                  label="Total Tokens"
                  icon={<TokenIcon />}
                  glowColor="#a855f7"
                  tooltip="Combined input + output tokens"
                />
              )}
            </motion.div>
          </Grid>
          <Grid item xs={12} sm={6} md={3}>
            <motion.div variants={staggerItemVariants}>
              {isLoading ? (
                <MetricSkeleton />
              ) : (
                <GameMetricCard
                  value={estimatedSpend}
                  label="Est. Spend"
                  icon={<TrendIcon />}
                  currency
                  glowColor={estimatedSpend > 0 ? '#f59e0b' : '#22c55e'}
                  tooltip="Tracked spend using fallback or estimated pricing"
                />
              )}
            </motion.div>
          </Grid>
          <Grid item xs={12} sm={6} md={3}>
            <motion.div variants={staggerItemVariants}>
              {isLoading ? (
                <MetricSkeleton />
              ) : (
                <GameMetricCard
                  value={unknownCount}
                  label="Unknown Pricing"
                  icon={<WarningIcon />}
                  glowColor={unknownCount > 0 ? '#f59e0b' : '#22c55e'}
                  tooltip="Messages with unpriced models"
                />
              )}
            </motion.div>
          </Grid>
        </Grid>
        {(unknownCount > 0 || unattributedCount > 0) && (
          <Box sx={{ mb: 3 }}>
            <GameAlert
              severity="warning"
              title="Cost Coverage Incomplete"
            >
              {unknownCount > 0 ? `${unknownCount} tracked provider call(s) have unknown pricing. ` : ''}
              {unattributedCount > 0 ? `${unattributedCount} tracked provider call(s) are missing primary attribution. ` : ''}
              Dashboard totals show tracked known + estimated spend only; unknown-priced activity may represent additional vendor spend.
            </GameAlert>
          </Box>
        )}
      </motion.div>

      {/* Tab Content */}
      <GameTabPanel value="overview" selectedValue={currentTab}>
        <OverviewTab
          timeSeriesData={timeSeriesQuery.data}
          agentData={byAgentQuery.data}
          modelData={byModelQuery.data}
          tokenData={tokenQuery.data}
          summaryData={summaryQuery.data}
          isLoading={isLoading}
          range={range}
        />
      </GameTabPanel>

      <GameTabPanel value="agents" selectedValue={currentTab}>
        <AgentsTab
          data={byAgentQuery.data}
          isLoading={byAgentQuery.isLoading}
          ecosystemSlug={ecosystemSlug}
        />
      </GameTabPanel>

      <GameTabPanel value="models" selectedValue={currentTab}>
        <ModelsTab
          data={byModelQuery.data}
          tokenData={tokenQuery.data}
          isLoading={byModelQuery.isLoading}
        />
      </GameTabPanel>

      <GameTabPanel value="modality" selectedValue={currentTab}>
        <ModalityTab
          data={modalityQuery.data}
          isLoading={modalityQuery.isLoading}
        />
      </GameTabPanel>

      <GameTabPanel value="workflows" selectedValue={currentTab}>
        <WorkflowsTab
          data={workflowQuery.data}
          isLoading={workflowQuery.isLoading}
        />
      </GameTabPanel>
    </Box>
  )
}

// =============================================================================
// TAB COMPONENTS
// =============================================================================

interface OverviewTabProps {
  timeSeriesData: any
  agentData: any
  modelData: any
  tokenData: any
  summaryData?: CostSummary
  isLoading: boolean
  range: RangeType
}

const OverviewTab: React.FC<OverviewTabProps> = ({
  timeSeriesData,
  agentData,
  modelData,
  tokenData,
  summaryData,
  isLoading,
  range,
}) => {
  const chartColors = getGameChartColors('#00d4ff', 8)

  // Time series chart data
  const timeSeriesChartData = useMemo(() => {
    const points = timeSeriesData?.series || []
    return {
      labels: points.map((p: any) => {
        const d = new Date(p.date)
        return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
      }),
      datasets: [
        {
          label: 'Cost (USD)',
          data: points.map((p: any) => p.cost_usd || 0),
          borderColor: chartColors[0],
          backgroundColor: `${chartColors[0]}20`,
          fill: true,
          tension: 0.4,
        },
      ],
    }
  }, [timeSeriesData, chartColors])

  // Top agents chart
  const topAgentsData = useMemo(() => {
    const agents = (agentData?.agents || []).slice(0, 5)
    return {
      labels: agents.map((a: any) => a.agent_name || 'Unknown'),
      datasets: [
        {
          label: 'Cost (USD)',
          data: agents.map((a: any) => a.total_cost_usd || 0),
          backgroundColor: chartColors.slice(0, 5),
          borderRadius: 6,
        },
      ],
    }
  }, [agentData, chartColors])

  // Token split chart
  const tokenSplitData = useMemo(() => {
    const input = tokenData?.total_input_tokens || 0
    const output = tokenData?.total_output_tokens || 0
    return {
      labels: ['Input Tokens', 'Output Tokens'],
      datasets: [
        {
          data: [input, output],
          backgroundColor: [chartColors[0], chartColors[1]],
          borderWidth: 0,
        },
      ],
    }
  }, [tokenData, chartColors])

  const chartOptions = getGameChartOptions('#00d4ff')
  const unknownUnits = summaryData?.unknown_units_by_type || {}
  const hasCoverageGaps = Boolean(
    (summaryData?.unknown_cost_count || 0) > 0 ||
    (summaryData?.attribution_gaps?.unattributed_records || 0) > 0
  )

  return (
    <motion.div
      variants={staggerContainerVariants}
      initial="hidden"
      animate="visible"
    >
      <Grid container spacing={3}>
        {hasCoverageGaps && (
          <Grid item xs={12}>
            <motion.div variants={staggerItemVariants}>
              <GamePanel>
                <Typography variant="h6" sx={{ color: 'var(--game-text-primary)', mb: 1 }}>
                  Spend Coverage
                </Typography>
                <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                  Known tracked spend: ${(summaryData?.known_cost_usd || 0).toFixed(4)}.
                  {' '}Estimated tracked spend: ${(summaryData?.estimated_cost_usd || 0).toFixed(4)}.
                  {' '}Unknown-priced records: {summaryData?.unknown_cost_count || 0}.
                  {' '}Unattributed records: {summaryData?.attribution_gaps?.unattributed_records || 0}.
                </Typography>
                {Object.keys(unknownUnits).length > 0 && (
                  <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mt: 2 }}>
                    {Object.entries(unknownUnits).slice(0, 6).map(([key, value]) => (
                      <GameBadge key={key} variant="soft" severity="warning">
                        {`${key}: ${Math.round(value)}`}
                      </GameBadge>
                    ))}
                  </Box>
                )}
              </GamePanel>
            </motion.div>
          </Grid>
        )}
        {/* Cost Trends */}
        <Grid item xs={12} lg={8}>
          <motion.div variants={staggerItemVariants}>
            <GameChartCard
              title="Cost Trends"
              subtitle={`Last ${range}`}
              icon={<TrendIcon />}
              loading={isLoading}
              height={300}
            >
              <Line data={timeSeriesChartData} options={chartOptions as any} />
            </GameChartCard>
          </motion.div>
        </Grid>

        {/* Token Split */}
        <Grid item xs={12} sm={6} lg={4}>
          <motion.div variants={staggerItemVariants}>
            <GameChartCard
              title="Token Distribution"
              subtitle="Input vs Output"
              icon={<TokenIcon />}
              loading={isLoading}
              height={300}
              glowColor="#a855f7"
            >
              <Doughnut
                data={tokenSplitData}
                options={{
                  ...chartOptions,
                  cutout: '65%',
                  plugins: {
                    ...chartOptions.plugins,
                    legend: {
                      ...chartOptions.plugins?.legend,
                      position: 'bottom' as const,
                    },
                  },
                } as any}
              />
            </GameChartCard>
          </motion.div>
        </Grid>

        {/* Top Agents */}
        <Grid item xs={12} md={6}>
          <motion.div variants={staggerItemVariants}>
            <GameChartCard
              title="Top Agents by Cost"
              subtitle="Top 5 spending agents"
              icon={<AgentIcon />}
              loading={isLoading}
              height={280}
              glowColor="#22c55e"
            >
              <Bar
                data={topAgentsData}
                options={{
                  ...chartOptions,
                  indexAxis: 'y' as const,
                  plugins: {
                    ...chartOptions.plugins,
                    legend: { display: false },
                  },
                } as any}
              />
            </GameChartCard>
          </motion.div>
        </Grid>

        {/* Top Models */}
        <Grid item xs={12} md={6}>
          <motion.div variants={staggerItemVariants}>
            <TopModelsCard
              data={modelData}
              isLoading={isLoading}
              chartColors={chartColors}
              chartOptions={chartOptions}
            />
          </motion.div>
        </Grid>
      </Grid>
    </motion.div>
  )
}

interface TopModelsCardProps {
  data: any
  isLoading: boolean
  chartColors: string[]
  chartOptions: any
}

const TopModelsCard: React.FC<TopModelsCardProps> = ({
  data,
  isLoading,
  chartColors,
  chartOptions,
}) => {
  const topModelsData = useMemo(() => {
    const models = (data?.models || []).slice(0, 5)
    return {
      labels: models.map((m: any) => {
        const name = m.model_name || 'Unknown'
        return name.length > 20 ? name.slice(0, 20) + '...' : name
      }),
      datasets: [
        {
          label: 'Cost (USD)',
          data: models.map((m: any) => m.total_cost_usd || 0),
          backgroundColor: chartColors.slice(0, 5),
          borderRadius: 6,
        },
      ],
    }
  }, [data, chartColors])

  return (
    <GameChartCard
      title="Top Models by Cost"
      subtitle="Top 5 spending models"
      icon={<ModelIcon />}
      loading={isLoading}
      height={280}
      glowColor="#f59e0b"
    >
      <Bar
        data={topModelsData}
        options={{
          ...chartOptions,
          indexAxis: 'y' as const,
          plugins: {
            ...chartOptions.plugins,
            legend: { display: false },
          },
        } as any}
      />
    </GameChartCard>
  )
}

// =============================================================================
// AGENTS TAB
// =============================================================================

interface AgentsTabProps {
  data: any
  isLoading: boolean
  ecosystemSlug: string
}

const AgentsTab: React.FC<AgentsTabProps> = ({ data, isLoading, ecosystemSlug }) => {
  const agents = data?.agents || []

  const columns: GameTableColumn<any>[] = [
    {
      key: 'agent_name',
      label: 'Agent',
      render: (value) => (
        <Typography
          sx={{
            fontFamily: 'var(--game-font-heading)',
            fontWeight: 600,
            color: 'var(--game-text-primary)',
          }}
        >
          {(value as string) || 'Unknown'}
        </Typography>
      ),
    },
    {
      key: 'total_cost_usd',
      label: 'Total Cost',
      align: 'right',
      sortable: true,
      render: (value) => (
        <Typography
          sx={{
            fontFamily: 'var(--game-font-body)',
            color: 'var(--game-primary)',
            fontWeight: 600,
          }}
        >
          ${((value as number) || 0).toFixed(4)}
        </Typography>
      ),
    },
    {
      key: 'total_tokens',
      label: 'Tokens',
      align: 'right',
      sortable: true,
      render: (value) => ((value as number) || 0).toLocaleString(),
    },
    {
      key: 'conversation_count',
      label: 'Conversations',
      align: 'right',
      sortable: true,
    },
    {
      key: 'message_count',
      label: 'Messages',
      align: 'right',
      sortable: true,
    },
  ]

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3 }}
    >
      <GamePanel
        title="Cost by Agent"
        subtitle={`${agents.length} agents with recorded costs`}
        icon={<AgentIcon />}
        glowColor="#22c55e"
      >
        <GameDataTable
          columns={columns}
          data={agents}
          getRowKey={(row) => row.agent_id || row.agent_name}
          loading={isLoading}
          emptyMessage="No agent cost data available"
          striped
          hoverable
        />
      </GamePanel>
    </motion.div>
  )
}

// =============================================================================
// MODELS TAB
// =============================================================================

interface ModelsTabProps {
  data: any
  tokenData: any
  isLoading: boolean
}

const ModelsTab: React.FC<ModelsTabProps> = ({ data, tokenData, isLoading }) => {
  const models = data?.models || []

  const columns: GameTableColumn<any>[] = [
    {
      key: 'model_name',
      label: 'Model',
      render: (value, row) => (
        <Box>
          <Typography
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 600,
              color: 'var(--game-text-primary)',
              fontSize: '0.9rem',
            }}
          >
            {(value as string) || 'Unknown'}
          </Typography>
          {row.provider && (
            <Typography
              sx={{
                fontSize: '0.75rem',
                color: 'var(--game-text-muted)',
              }}
            >
              {row.provider}
            </Typography>
          )}
        </Box>
      ),
    },
    {
      key: 'total_cost_usd',
      label: 'Total Cost',
      align: 'right',
      sortable: true,
      render: (value) => (
        <Typography
          sx={{
            fontFamily: 'var(--game-font-body)',
            color: 'var(--game-primary)',
            fontWeight: 600,
          }}
        >
          ${((value as number) || 0).toFixed(4)}
        </Typography>
      ),
    },
    {
      key: 'total_tokens',
      label: 'Tokens',
      align: 'right',
      sortable: true,
      render: (value) => ((value as number) || 0).toLocaleString(),
    },
    {
      key: 'request_count',
      label: 'Requests',
      align: 'right',
      sortable: true,
    },
    {
      key: 'avg_cost_per_request',
      label: 'Avg/Request',
      align: 'right',
      render: (_, row) => {
        const avg = row.request_count > 0 ? row.total_cost_usd / row.request_count : 0
        return `$${avg.toFixed(6)}`
      },
    },
  ]

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3 }}
    >
      <GamePanel
        title="Cost by Model"
        subtitle={`${models.length} models with recorded costs`}
        icon={<ModelIcon />}
        glowColor="#f59e0b"
      >
        <GameDataTable
          columns={columns}
          data={models}
          getRowKey={(row) => `${row.provider}-${row.model_name}`}
          loading={isLoading}
          emptyMessage="No model cost data available"
          striped
          hoverable
        />
      </GamePanel>
    </motion.div>
  )
}

// =============================================================================
// MODALITY TAB
// =============================================================================

interface ModalityTabProps {
  data: any
  isLoading: boolean
}

const ModalityTab: React.FC<ModalityTabProps> = ({ data, isLoading }) => {
  const modalities = data?.modalities || []
  const chartColors = getGameChartColors('#00d4ff', 8)

  const modalityChartData = useMemo(() => {
    return {
      labels: modalities.map((m: any) => m.modality || 'Unknown'),
      datasets: [
        {
          data: modalities.map((m: any) => m.total_cost_usd || 0),
          backgroundColor: chartColors.slice(0, modalities.length),
          borderWidth: 0,
        },
      ],
    }
  }, [modalities, chartColors])

  const chartOptions = getGameChartOptions('#00d4ff')

  const columns: GameTableColumn<any>[] = [
    {
      key: 'modality',
      label: 'Modality',
      render: (value) => {
        const modality = value as string
        return (
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <GameBadge
              variant="soft"
              severity={
                modality === 'llm'
                  ? 'info'
                  : modality === 'embedding'
                  ? 'success'
                  : 'warning'
              }
            >
              {(modality || 'unknown').toUpperCase()}
            </GameBadge>
          </Box>
        )
      },
    },
    {
      key: 'total_cost_usd',
      label: 'Total Cost',
      align: 'right',
      sortable: true,
      render: (value) => (
        <Typography
          sx={{
            fontFamily: 'var(--game-font-body)',
            color: 'var(--game-primary)',
            fontWeight: 600,
          }}
        >
          ${((value as number) || 0).toFixed(4)}
        </Typography>
      ),
    },
    {
      key: 'total_tokens',
      label: 'Tokens',
      align: 'right',
      sortable: true,
      render: (value) => ((value as number) || 0).toLocaleString(),
    },
    {
      key: 'request_count',
      label: 'Requests',
      align: 'right',
      sortable: true,
    },
  ]

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3 }}
    >
      <Grid container spacing={3}>
        <Grid item xs={12} md={5}>
          <GameChartCard
            title="Cost by Modality"
            subtitle="LLM, Embedding, TTS, etc."
            icon={<ModalityIcon />}
            loading={isLoading}
            height={300}
            glowColor="#a855f7"
          >
            <Doughnut
              data={modalityChartData}
              options={{
                ...chartOptions,
                cutout: '55%',
                plugins: {
                  ...chartOptions.plugins,
                  legend: {
                    ...chartOptions.plugins?.legend,
                    position: 'right' as const,
                  },
                },
              } as any}
            />
          </GameChartCard>
        </Grid>
        <Grid item xs={12} md={7}>
          <GamePanel
            title="Modality Breakdown"
            subtitle={`${modalities.length} modalities`}
            icon={<ModalityIcon />}
            glowColor="#a855f7"
          >
            <GameDataTable
              columns={columns}
              data={modalities}
              getRowKey={(row) => row.modality}
              loading={isLoading}
              emptyMessage="No modality cost data available"
              striped
              hoverable
            />
          </GamePanel>
        </Grid>
      </Grid>
    </motion.div>
  )
}

// =============================================================================
// WORKFLOWS TAB
// =============================================================================

interface WorkflowsTabProps {
  data: any
  isLoading: boolean
}

const WorkflowsTab: React.FC<WorkflowsTabProps> = ({ data, isLoading }) => {
  const workflows = data?.workflows || []

  const columns: GameTableColumn<any>[] = [
    {
      key: 'workflow_name',
      label: 'Workflow',
      render: (value) => (
        <Typography
          sx={{
            fontFamily: 'var(--game-font-heading)',
            fontWeight: 600,
            color: 'var(--game-text-primary)',
          }}
        >
          {(value as string) || 'Unknown'}
        </Typography>
      ),
    },
    {
      key: 'total_cost_usd',
      label: 'Total Cost',
      align: 'right',
      sortable: true,
      render: (value) => (
        <Typography
          sx={{
            fontFamily: 'var(--game-font-body)',
            color: 'var(--game-primary)',
            fontWeight: 600,
          }}
        >
          ${((value as number) || 0).toFixed(4)}
        </Typography>
      ),
    },
    {
      key: 'execution_count',
      label: 'Executions',
      align: 'right',
      sortable: true,
    },
    {
      key: 'avg_cost_per_execution',
      label: 'Avg Cost/Run',
      align: 'right',
      render: (_, row) => {
        const avg =
          row.execution_count > 0 ? row.total_cost_usd / row.execution_count : 0
        return `$${avg.toFixed(4)}`
      },
    },
    {
      key: 'success_rate',
      label: 'Success Rate',
      align: 'right',
      render: (value) => {
        const rate = (value as number) || 0
        return (
          <Typography
            sx={{
              color:
                rate >= 0.9
                  ? 'var(--game-success)'
                  : rate >= 0.7
                  ? 'var(--game-warning)'
                  : 'var(--game-error)',
              fontWeight: 600,
            }}
          >
            {(rate * 100).toFixed(1)}%
          </Typography>
        )
      },
    },
  ]

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3 }}
    >
      <GamePanel
        title="Workflow Costs"
        subtitle={`${workflows.length} workflows with recorded costs`}
        icon={<WorkflowIcon />}
        glowColor="#3b82f6"
      >
        <GameDataTable
          columns={columns}
          data={workflows}
          getRowKey={(row) => row.workflow_id || row.workflow_name}
          loading={isLoading}
          emptyMessage="No workflow cost data available"
          striped
          hoverable
        />
      </GamePanel>
    </motion.div>
  )
}
