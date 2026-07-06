import React, { useMemo, useState } from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import BuildIcon from '@mui/icons-material/Build'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import ExtensionIcon from '@mui/icons-material/Extension'
import LanIcon from '@mui/icons-material/Lan'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import SpeedIcon from '@mui/icons-material/Speed'
import StorageIcon from '@mui/icons-material/Storage'
import TimelineIcon from '@mui/icons-material/Timeline'
import {
  Alert,
  Box,
  CircularProgress,
  Grid,
  LinearProgress,
  Stack,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'

import {
  getMCPServerDiagnostics,
  getMCPServerTools,
  listMCPServers,
  listMCPToolCalls,
  type MCPDiscoveredTool,
  type MCPServerInstance,
  type MCPToolCallLog,
} from '../api/mcpServers'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  GameButton,
  GameCard,
  GameChip,
  GameDataTable,
  GameMetricCard,
  GamePanel,
  GameSearchFilterPanel,
  GameTooltip,
  motion,
  staggerContainerVariants,
  staggerItemVariants,
  type GameTableColumn
} from '../components/game'

type ScopeFilter = 'all' | 'ecosystem' | 'shared' | 'platform'
type StatusFilter = 'all' | 'running' | 'degraded' | 'disabled'
type UsageFilter = 'all' | 'active' | 'quiet' | 'errors'

interface ServerAnalytics {
  calls: number
  successes: number
  failures: number
  avgLatencyMs: number | null
  lastUsedAt: string | null
}

interface ToolUsageRow {
  name: string
  description: string
  enabled: boolean
  calls: number
  successes: number
  failures: number
  successRate: number | null
  avgLatencyMs: number | null
  lastUsedAt: string | null
  argumentKeys: string[]
}

const STATUS_COLORS: Record<string, string> = {
  running: 'var(--game-success)',
  healthy: 'var(--game-success)',
  active: 'var(--game-success)',
  pending: 'var(--game-warning)',
  degraded: 'var(--game-warning)',
  error: 'var(--game-danger)',
  failed: 'var(--game-danger)',
  stopped: 'var(--game-danger)',
  disabled: 'var(--game-text-muted)',
}

function statusGlow(server: MCPServerInstance): string {
  if (!server.enabled) return STATUS_COLORS.disabled
  return STATUS_COLORS[server.status?.toLowerCase()] || 'var(--game-info)'
}

function getServerScope(server: MCPServerInstance, ecosystemId?: number | null): ScopeFilter {
  if (server.ecosystem_id === null || server.ecosystem_id === undefined) return 'platform'
  if (ecosystemId && Number(server.ecosystem_id) === Number(ecosystemId)) return 'ecosystem'
  return 'shared'
}

function serverScopeLabel(scope: ScopeFilter): string {
  if (scope === 'ecosystem') return 'Ecosystem'
  if (scope === 'shared') return 'Shared'
  if (scope === 'platform') return 'Platform'
  return 'All'
}

function formatNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return new Intl.NumberFormat().format(Math.round(value))
}

function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return `${value.toFixed(0)}%`
}

function formatLatency(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return `${Math.round(value)} ms`
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return 'No recent activity'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'No recent activity'
  return date.toLocaleString()
}

function getToolName(tool: MCPDiscoveredTool): string {
  return String(tool.tool_name || tool.name || 'unknown_tool')
}

function getToolDescription(tool: MCPDiscoveredTool): string {
  return String(tool.description || 'No tool description published yet.')
}

function getSchemaKeys(tool: MCPDiscoveredTool): string[] {
  const schema = (tool.input_schema || tool.inputSchema) as { properties?: Record<string, unknown> } | undefined
  if (!schema?.properties) return []
  return Object.keys(schema.properties).slice(0, 8)
}

function buildServerAnalytics(calls: MCPToolCallLog[]): Map<number, ServerAnalytics> {
  const grouped = new Map<number, MCPToolCallLog[]>()
  calls.forEach((call) => {
    const existing = grouped.get(call.mcp_instance_id) || []
    existing.push(call)
    grouped.set(call.mcp_instance_id, existing)
  })

  const result = new Map<number, ServerAnalytics>()
  grouped.forEach((items, instanceId) => {
    const latencies = items
      .map((item) => item.duration_ms)
      .filter((value): value is number => typeof value === 'number')
    const successes = items.filter((item) => item.success).length
    const lastUsedAt = items
      .map((item) => item.timestamp)
      .filter(Boolean)
      .sort()
      .at(-1) || null

    result.set(instanceId, {
      calls: items.length,
      successes,
      failures: items.length - successes,
      avgLatencyMs: latencies.length
        ? latencies.reduce((sum, value) => sum + value, 0) / latencies.length
        : null,
      lastUsedAt,
    })
  })
  return result
}

function buildToolRows(tools: MCPDiscoveredTool[], calls: MCPToolCallLog[]): ToolUsageRow[] {
  const callsByTool = new Map<string, MCPToolCallLog[]>()
  calls.forEach((call) => {
    const items = callsByTool.get(call.tool_name) || []
    items.push(call)
    callsByTool.set(call.tool_name, items)
  })

  const rowsByName = new Map<string, ToolUsageRow>()

  tools.forEach((tool) => {
    const name = getToolName(tool)
    const toolCalls = callsByTool.get(name) || []
    const latencies = toolCalls
      .map((call) => call.duration_ms)
      .filter((value): value is number => typeof value === 'number')
    const successes = toolCalls.filter((call) => call.success).length
    const argumentKeys = new Set<string>(getSchemaKeys(tool))
    toolCalls.forEach((call) => call.arguments_keys?.forEach((key) => argumentKeys.add(key)))

    rowsByName.set(name, {
      name,
      description: getToolDescription(tool),
      enabled: tool.enabled !== false,
      calls: toolCalls.length,
      successes,
      failures: toolCalls.length - successes,
      successRate: toolCalls.length ? (successes / toolCalls.length) * 100 : null,
      avgLatencyMs: latencies.length
        ? latencies.reduce((sum, value) => sum + value, 0) / latencies.length
        : null,
      lastUsedAt: toolCalls
        .map((call) => call.timestamp)
        .filter(Boolean)
        .sort()
        .at(-1) || null,
      argumentKeys: Array.from(argumentKeys).slice(0, 8),
    })
  })

  callsByTool.forEach((toolCalls, name) => {
    if (rowsByName.has(name)) return
    const latencies = toolCalls
      .map((call) => call.duration_ms)
      .filter((value): value is number => typeof value === 'number')
    const successes = toolCalls.filter((call) => call.success).length
    const argumentKeys = new Set<string>()
    toolCalls.forEach((call) => call.arguments_keys?.forEach((key) => argumentKeys.add(key)))
    rowsByName.set(name, {
      name,
      description: 'Observed in tool-call telemetry but not in the current discovery catalog.',
      enabled: true,
      calls: toolCalls.length,
      successes,
      failures: toolCalls.length - successes,
      successRate: toolCalls.length ? (successes / toolCalls.length) * 100 : null,
      avgLatencyMs: latencies.length
        ? latencies.reduce((sum, value) => sum + value, 0) / latencies.length
        : null,
      lastUsedAt: toolCalls
        .map((call) => call.timestamp)
        .filter(Boolean)
        .sort()
        .at(-1) || null,
      argumentKeys: Array.from(argumentKeys).slice(0, 8),
    })
  })

  return Array.from(rowsByName.values()).sort((a, b) => {
    if (b.calls !== a.calls) return b.calls - a.calls
    return a.name.localeCompare(b.name)
  })
}

export default function MCPServersPage() {
  const { instanceId } = useParams<{ instanceId?: string }>()
  const parsedInstanceId = instanceId ? Number(instanceId) : null

  if (parsedInstanceId && Number.isFinite(parsedInstanceId)) {
    return <MCPServerDetailPage instanceId={parsedInstanceId} />
  }

  return <MCPServerIndexPage />
}

function MCPServerIndexPage() {
  const navigate = useNavigate()
  const { slug, id: ecosystemId } = useEcosystem()
  const [search, setSearch] = useState('')
  const [scopeFilter, setScopeFilter] = useState<ScopeFilter>('all')
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const [usageFilter, setUsageFilter] = useState<UsageFilter>('all')

  const serversQuery = useQuery({
    queryKey: ['mcp-servers', 'ecosystem'],
    queryFn: () => listMCPServers({ includeDisabled: true }),
    staleTime: 30_000,
    refetchInterval: 60_000,
  })

  const callsQuery = useQuery({
    queryKey: ['mcp-tool-calls', 'index'],
    queryFn: () => listMCPToolCalls({ limit: 500 }),
    staleTime: 20_000,
    refetchInterval: 45_000,
  })

  const analyticsByServer = useMemo(
    () => buildServerAnalytics(callsQuery.data?.items || []),
    [callsQuery.data?.items]
  )

  const filteredServers = useMemo(() => {
    const query = search.trim().toLowerCase()
    return (serversQuery.data || []).filter((server) => {
      const scope = getServerScope(server, ecosystemId)
      const analytics = analyticsByServer.get(server.id)
      const haystack = [
        server.instance_name,
        server.definition_name,
        server.container_name,
        server.status,
        scope,
      ].filter(Boolean).join(' ').toLowerCase()

      if (query && !haystack.includes(query)) return false
      if (scopeFilter !== 'all' && scope !== scopeFilter) return false
      if (statusFilter === 'running' && !(server.enabled && ['running', 'healthy', 'active'].includes(server.status.toLowerCase()))) return false
      if (statusFilter === 'degraded' && !(server.enabled && !['running', 'healthy', 'active'].includes(server.status.toLowerCase()))) return false
      if (statusFilter === 'disabled' && server.enabled) return false
      if (usageFilter === 'active' && !(analytics && analytics.calls > 0)) return false
      if (usageFilter === 'quiet' && analytics?.calls) return false
      if (usageFilter === 'errors' && !(analytics && analytics.failures > 0)) return false
      return true
    })
  }, [analyticsByServer, ecosystemId, scopeFilter, search, serversQuery.data, statusFilter, usageFilter])

  const totals = useMemo(() => {
    const servers = serversQuery.data || []
    const calls = callsQuery.data?.items || []
    const latencies = calls
      .map((call) => call.duration_ms)
      .filter((value): value is number => typeof value === 'number')
    const successCount = calls.filter((call) => call.success).length

    return {
      servers: servers.length,
      running: servers.filter((server) => server.enabled && ['running', 'healthy', 'active'].includes(server.status.toLowerCase())).length,
      tools: servers.reduce((sum, server) => sum + (server.discovered_tool_count || 0), 0),
      calls: calls.length,
      successRate: calls.length ? (successCount / calls.length) * 100 : null,
      avgLatency: latencies.length ? latencies.reduce((sum, value) => sum + value, 0) / latencies.length : null,
    }
  }, [callsQuery.data?.items, serversQuery.data])

  const isLoading = serversQuery.isLoading || callsQuery.isLoading
  const error = serversQuery.error || callsQuery.error

  return (
    <Box sx={{ p: { xs: 2, md: 3 }, maxWidth: 1500, mx: 'auto', width: '100%' }}>
      <Stack direction={{ xs: 'column', md: 'row' }} alignItems={{ xs: 'stretch', md: 'center' }} justifyContent="space-between" gap={2} sx={{ mb: 3 }}>
        <Box>
          <Typography variant="overline" sx={{ color: 'var(--game-text-accent)', letterSpacing: 2 }}>
            Capability Surface
          </Typography>
          <Typography variant="h3" sx={{ fontFamily: 'var(--game-font-display)', fontWeight: 700 }}>
            MCP Servers
          </Typography>
          <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)', maxWidth: 760 }}>
            Live server inventory, discovered tools, and recent usage telemetry for the current ecosystem.
          </Typography>
        </Box>
        <Stack direction="row" gap={1} flexWrap="wrap">
          <GameButton
            variant="secondary"
            startIcon={<OpenInNewIcon />}
            onClick={() => navigate(`/ecosystem/${slug}/mcp-registry`)}
          >
            Registry
          </GameButton>
          <GameButton
            variant="primary"
            startIcon={isLoading ? <CircularProgress size={16} /> : <TimelineIcon />}
            onClick={() => {
              void serversQuery.refetch()
              void callsQuery.refetch()
            }}
            disabled={isLoading}
          >
            Refresh
          </GameButton>
        </Stack>
      </Stack>

      {isLoading && <LinearProgress sx={{ mb: 2 }} />}
      {error && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load MCP server telemetry.
        </Alert>
      )}

      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={totals.servers} label="Servers" icon={<StorageIcon />} glowColor="var(--game-primary)" />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={totals.running} label="Running" icon={<CheckCircleIcon />} glowColor="var(--game-success)" />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={totals.tools} label="Tools" icon={<BuildIcon />} glowColor="var(--game-info)" />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={totals.calls} label="Recent Calls" icon={<TimelineIcon />} glowColor="var(--game-secondary)" />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={formatPercent(totals.successRate)} label="Success Rate" icon={<CheckCircleIcon />} glowColor="var(--game-success)" />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={formatLatency(totals.avgLatency)} label="Avg Latency" icon={<SpeedIcon />} glowColor="var(--game-warning)" />
        </Grid>
      </Grid>

      <GameSearchFilterPanel
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder="Search MCP servers..."
        searchAriaLabel="Search MCP servers"
        wrapped
        cornerAccents
        sx={{ mb: 3 }}
        filters={[
          {
            key: 'scope',
            label: 'Scope',
            value: scopeFilter,
            onChange: (value) => setScopeFilter(value as ScopeFilter),
            options: [
              { value: 'all', label: 'All Scopes' },
              { value: 'ecosystem', label: 'Ecosystem' },
              { value: 'shared', label: 'Shared' },
              { value: 'platform', label: 'Platform' },
            ],
          },
          {
            key: 'status',
            label: 'Status',
            value: statusFilter,
            onChange: (value) => setStatusFilter(value as StatusFilter),
            options: [
              { value: 'all', label: 'All Statuses' },
              { value: 'running', label: 'Running' },
              { value: 'degraded', label: 'Needs Attention' },
              { value: 'disabled', label: 'Disabled' },
            ],
          },
          {
            key: 'usage',
            label: 'Usage',
            value: usageFilter,
            onChange: (value) => setUsageFilter(value as UsageFilter),
            options: [
              { value: 'all', label: 'Any Usage' },
              { value: 'active', label: 'Recently Active' },
              { value: 'quiet', label: 'No Recent Calls' },
              { value: 'errors', label: 'Has Errors' },
            ],
          },
        ]}
      />

      {filteredServers.length === 0 ? (
        <GameCard variant="outlined" cornerAccents>
          <Typography sx={{ color: 'var(--game-text-secondary)', textAlign: 'center', py: 4 }}>
            No MCP servers match the current filters.
          </Typography>
        </GameCard>
      ) : (
        <Grid container spacing={2}>
          <motion.div
            variants={staggerContainerVariants}
            initial="hidden"
            animate="visible"
            style={{ display: 'contents' }}
          >
            {filteredServers.map((server) => {
              const analytics = analyticsByServer.get(server.id)
              const scope = getServerScope(server, ecosystemId)
              const successRate = analytics?.calls ? (analytics.successes / analytics.calls) * 100 : null
              return (
                <Grid item xs={12} md={6} xl={4} key={server.id}>
                  <motion.div variants={staggerItemVariants} style={{ height: '100%' }}>
                    <GameCard
                      interactive
                      cornerAccents
                      animatedBorder={server.enabled && statusGlow(server) === STATUS_COLORS.running}
                      glowColor={statusGlow(server)}
                      glowIntensity="subtle"
                      onClick={() => navigate(`/ecosystem/${slug}/mcp-servers/${server.id}`)}
                      sx={{ height: '100%', cursor: 'pointer' }}
                      agentId={`mcp-server-${server.id}`}
                      agentName={server.instance_name}
                      agentContext={{
                        status: server.status,
                        scope,
                        tools: String(server.discovered_tool_count),
                      }}
                    >
                      <Stack spacing={2}>
                        <Stack direction="row" justifyContent="space-between" alignItems="flex-start" gap={1}>
                          <Box sx={{ minWidth: 0 }}>
                            <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                              {server.instance_name}
                            </Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                              {server.definition_name || 'Custom MCP server'}
                            </Typography>
                          </Box>
                          <GameChip
                            size="small"
                            label={server.enabled ? server.status : 'disabled'}
                            sx={{
                              color: statusGlow(server),
                              borderColor: `color-mix(in srgb, ${statusGlow(server)} 40%, transparent)`,
                              bgcolor: `color-mix(in srgb, ${statusGlow(server)} 12%, transparent)`,
                            }}
                            variant="outlined"
                          />
                        </Stack>

                        <Stack direction="row" gap={1} flexWrap="wrap">
                          <GameChip size="small" label={serverScopeLabel(scope)} variant="outlined" />
                          <GameChip size="small" label={`${formatNumber(server.discovered_tool_count)} tools`} variant="outlined" />
                          {analytics?.failures ? <GameChip size="small" color="warning" label={`${analytics.failures} errors`} /> : null}
                        </Stack>

                        <Box
                          sx={{
                            display: 'grid',
                            gridTemplateColumns: 'repeat(3, 1fr)',
                            gap: 1,
                            pt: 1,
                            borderTop: '1px solid var(--game-border-subtle)',
                          }}
                        >
                          <MiniStat label="Calls" value={formatNumber(analytics?.calls || 0)} />
                          <MiniStat label="Success" value={formatPercent(successRate)} />
                          <MiniStat label="Latency" value={formatLatency(analytics?.avgLatencyMs)} />
                        </Box>

                        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                          Last used: {formatDateTime(analytics?.lastUsedAt)}
                        </Typography>
                      </Stack>
                    </GameCard>
                  </motion.div>
                </Grid>
              )
            })}
          </motion.div>
        </Grid>
      )}
    </Box>
  )
}

function MCPServerDetailPage({ instanceId }: { instanceId: number }) {
  const navigate = useNavigate()
  const { slug } = useEcosystem()
  const [toolSearch, setToolSearch] = useState('')
  const [toolStatus, setToolStatus] = useState<'all' | 'enabled' | 'disabled' | 'called' | 'errors'>('all')

  const diagnosticsQuery = useQuery({
    queryKey: ['mcp-server-diagnostics', instanceId],
    queryFn: () => getMCPServerDiagnostics(instanceId),
    staleTime: 20_000,
    refetchInterval: 45_000,
  })

  const toolsQuery = useQuery({
    queryKey: ['mcp-server-tools', instanceId],
    queryFn: () => getMCPServerTools(instanceId),
    staleTime: 30_000,
  })

  const callsQuery = useQuery({
    queryKey: ['mcp-tool-calls', instanceId],
    queryFn: () => listMCPToolCalls({ limit: 500, mcpInstanceId: instanceId }),
    staleTime: 20_000,
    refetchInterval: 45_000,
  })

  const instance = diagnosticsQuery.data?.instance
  const calls = callsQuery.data?.items || []
  const toolRows = useMemo(
    () => buildToolRows(toolsQuery.data || [], calls),
    [calls, toolsQuery.data]
  )

  const filteredToolRows = useMemo(() => {
    const query = toolSearch.trim().toLowerCase()
    return toolRows.filter((row) => {
      if (query && !`${row.name} ${row.description} ${row.argumentKeys.join(' ')}`.toLowerCase().includes(query)) return false
      if (toolStatus === 'enabled' && !row.enabled) return false
      if (toolStatus === 'disabled' && row.enabled) return false
      if (toolStatus === 'called' && row.calls === 0) return false
      if (toolStatus === 'errors' && row.failures === 0) return false
      return true
    })
  }, [toolRows, toolSearch, toolStatus])

  const summary = useMemo(() => {
    const latencies = calls
      .map((call) => call.duration_ms)
      .filter((value): value is number => typeof value === 'number')
    const successes = calls.filter((call) => call.success).length
    return {
      calls: calls.length,
      failures: calls.length - successes,
      successRate: calls.length ? (successes / calls.length) * 100 : null,
      avgLatency: latencies.length ? latencies.reduce((sum, value) => sum + value, 0) / latencies.length : null,
      calledTools: toolRows.filter((row) => row.calls > 0).length,
    }
  }, [calls, toolRows])

  const toolColumns: GameTableColumn<ToolUsageRow>[] = [
    {
      key: 'name',
      label: 'Tool',
      width: '28%',
      render: (_value, row) => (
        <Box>
          <Typography variant="body2" sx={{ fontWeight: 700, color: 'var(--game-text-primary)' }}>
            {row.name}
          </Typography>
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            {row.description}
          </Typography>
        </Box>
      ),
    },
    {
      key: 'enabled',
      label: 'State',
      width: 110,
      render: (_value, row) => (
        <GameChip
          size="small"
          label={row.enabled ? 'Enabled' : 'Disabled'}
          color={row.enabled ? 'success' : 'default'}
          variant={row.enabled ? 'filled' : 'outlined'}
        />
      ),
    },
    {
      key: 'calls',
      label: 'Calls',
      align: 'right',
      width: 90,
      render: (_value, row) => formatNumber(row.calls),
    },
    {
      key: 'successRate',
      label: 'Success',
      align: 'right',
      width: 100,
      render: (_value, row) => formatPercent(row.successRate),
    },
    {
      key: 'avgLatencyMs',
      label: 'Latency',
      align: 'right',
      width: 110,
      render: (_value, row) => formatLatency(row.avgLatencyMs),
    },
    {
      key: 'argumentKeys',
      label: 'Inputs',
      hideOnMobile: true,
      render: (_value, row) => (
        <Stack direction="row" gap={0.5} flexWrap="wrap">
          {row.argumentKeys.length === 0 ? (
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>No schema keys</Typography>
          ) : row.argumentKeys.slice(0, 5).map((key) => (
            <GameChip key={key} size="small" label={key} variant="outlined" />
          ))}
        </Stack>
      ),
    },
    {
      key: 'lastUsedAt',
      label: 'Last Used',
      hideOnMobile: true,
      render: (_value, row) => (
        <GameTooltip title={formatDateTime(row.lastUsedAt)}>
          <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
            {row.lastUsedAt ? new Date(row.lastUsedAt).toLocaleDateString() : 'Never'}
          </Typography>
        </GameTooltip>
      ),
    },
  ]

  const callColumns: GameTableColumn<MCPToolCallLog>[] = [
    {
      key: 'timestamp',
      label: 'Time',
      width: 160,
      render: (_value, row) => new Date(row.timestamp).toLocaleString(),
    },
    {
      key: 'tool_name',
      label: 'Tool',
      render: (_value, row) => (
        <Typography variant="body2" sx={{ fontWeight: 700 }}>
          {row.tool_name}
        </Typography>
      ),
    },
    {
      key: 'success',
      label: 'Result',
      width: 110,
      render: (_value, row) => (
        <GameChip
          size="small"
          label={row.success ? 'Success' : 'Error'}
          color={row.success ? 'success' : 'error'}
          variant={row.success ? 'filled' : 'outlined'}
        />
      ),
    },
    {
      key: 'duration_ms',
      label: 'Latency',
      align: 'right',
      width: 100,
      render: (_value, row) => formatLatency(row.duration_ms),
    },
    {
      key: 'agent_name',
      label: 'Agent',
      hideOnMobile: true,
      render: (_value, row) => row.agent_name || `Agent ${row.agent_id}`,
    },
    {
      key: 'error_message',
      label: 'Detail',
      hideOnMobile: true,
      render: (_value, row) => (
        <Typography variant="caption" sx={{ color: row.success ? 'var(--game-text-muted)' : 'var(--game-danger)' }}>
          {row.error_message || (row.arguments_keys?.length ? row.arguments_keys.join(', ') : 'OK')}
        </Typography>
      ),
    },
  ]

  if (diagnosticsQuery.isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <LinearProgress />
      </Box>
    )
  }

  if (diagnosticsQuery.error || !instance) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">Failed to load MCP server diagnostics.</Alert>
      </Box>
    )
  }

  return (
    <Box sx={{ p: { xs: 2, md: 3 }, maxWidth: 1500, mx: 'auto', width: '100%' }}>
      <Stack direction={{ xs: 'column', md: 'row' }} alignItems={{ xs: 'stretch', md: 'center' }} justifyContent="space-between" gap={2} sx={{ mb: 3 }}>
        <Stack direction="row" gap={2} alignItems="center">
          <GameButton variant="ghost" size="sm" startIcon={<ArrowBackIcon />} onClick={() => navigate(`/ecosystem/${slug}/mcp-servers`)}>
            Back
          </GameButton>
          <Box>
            <Typography variant="overline" sx={{ color: 'var(--game-text-accent)', letterSpacing: 2 }}>
              MCP Server
            </Typography>
            <Typography variant="h3" sx={{ fontFamily: 'var(--game-font-display)', fontWeight: 700 }}>
              {instance.instance_name}
            </Typography>
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
              {diagnosticsQuery.data?.definition?.display_name || instance.definition_name || 'Custom server'} · {diagnosticsQuery.data?.definition?.transport_type || 'transport unknown'}
            </Typography>
          </Box>
        </Stack>
        <Stack direction="row" gap={1}>
          <GameButton
            variant="secondary"
            startIcon={<OpenInNewIcon />}
            onClick={() => navigate(`/ecosystem/${slug}/mcp-registry`)}
          >
            Registry
          </GameButton>
          <GameButton
            variant="primary"
            startIcon={<TimelineIcon />}
            onClick={() => {
              void diagnosticsQuery.refetch()
              void toolsQuery.refetch()
              void callsQuery.refetch()
            }}
          >
            Refresh
          </GameButton>
        </Stack>
      </Stack>

      {instance.last_error && (
        <Alert severity="warning" icon={<ErrorIcon />} sx={{ mb: 2 }}>
          {instance.last_error}
        </Alert>
      )}

      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={instance.status} label="Status" icon={<LanIcon />} glowColor={statusGlow(instance)} />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={instance.discovered_tool_count} label="Discovered Tools" icon={<BuildIcon />} glowColor="var(--game-info)" />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={summary.calledTools} label="Tools Used" icon={<ExtensionIcon />} glowColor="var(--game-secondary)" />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={summary.calls} label="Recent Calls" icon={<TimelineIcon />} glowColor="var(--game-primary)" />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={formatPercent(summary.successRate)} label="Success Rate" icon={<CheckCircleIcon />} glowColor="var(--game-success)" />
        </Grid>
        <Grid item xs={6} md={2}>
          <GameMetricCard value={formatLatency(summary.avgLatency)} label="Avg Latency" icon={<SpeedIcon />} glowColor="var(--game-warning)" />
        </Grid>
      </Grid>

      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={12} md={4}>
          <GamePanel title="Runtime" subtitle="Connection and lifecycle metadata" icon={<StorageIcon />} glowColor={statusGlow(instance)}>
            <Stack spacing={1.5}>
              <MetaRow label="Container" value={instance.container_name || 'Not containerized'} />
              <MetaRow label="Region" value={instance.region || 'Default'} />
              <MetaRow label="Last health check" value={formatDateTime(instance.last_health_check)} />
              <MetaRow label="Last tool sync" value={formatDateTime(instance.last_tool_sync)} />
              <MetaRow label="Enabled" value={instance.enabled ? 'Yes' : 'No'} />
            </Stack>
          </GamePanel>
        </Grid>
        <Grid item xs={12} md={8}>
          <GamePanel title="Recent Signal" subtitle="What this server is doing for agents" icon={<TimelineIcon />} glowColor="var(--game-secondary)">
            <Grid container spacing={2}>
              <Grid item xs={12} sm={4}>
                <MiniStat label="Failures" value={formatNumber(summary.failures)} strong />
              </Grid>
              <Grid item xs={12} sm={4}>
                <MiniStat label="Diagnostic call sample" value={formatNumber(diagnosticsQuery.data?.recent_tool_calls.count || 0)} strong />
              </Grid>
              <Grid item xs={12} sm={4}>
                <MiniStat label="Log events" value={formatNumber(diagnosticsQuery.data?.recent_logs.count || 0)} strong />
              </Grid>
            </Grid>
          </GamePanel>
        </Grid>
      </Grid>

      <GamePanel title="Tool Breakdown" subtitle="Discovered tools with recent usage and input schema signals" icon={<BuildIcon />} glowColor="var(--game-primary)" sx={{ mb: 3 }}>
        <GameSearchFilterPanel
          searchValue={toolSearch}
          onSearchChange={setToolSearch}
          searchPlaceholder="Search tools..."
          wrapped={false}
          filters={[
            {
              key: 'tool-status',
              label: 'Tool State',
              value: toolStatus,
              onChange: (value) => setToolStatus(value as typeof toolStatus),
              options: [
                { value: 'all', label: 'All Tools' },
                { value: 'enabled', label: 'Enabled' },
                { value: 'disabled', label: 'Disabled' },
                { value: 'called', label: 'Recently Called' },
                { value: 'errors', label: 'Has Errors' },
              ],
            },
          ]}
          sx={{ mb: 2 }}
        />
        <GameDataTable<ToolUsageRow>
          columns={toolColumns}
          data={filteredToolRows}
          getRowKey={(row) => row.name}
          emptyMessage="No tools match the current filters."
          hoverable
          striped
        />
      </GamePanel>

      <GamePanel title="Recent Tool Calls" subtitle="Latest invocations captured for this server" icon={<TimelineIcon />} glowColor="var(--game-secondary)">
        <GameDataTable<MCPToolCallLog>
          columns={callColumns}
          data={calls.slice(0, 100)}
          getRowKey={(row) => row.id}
          emptyMessage="No recent tool calls captured for this server."
          hoverable
          striped
        />
      </GamePanel>
    </Box>
  )
}

function MiniStat({ label, value, strong = false }: { label: string; value: string; strong?: boolean }) {
  return (
    <Box>
      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', textTransform: 'uppercase', letterSpacing: 1 }}>
        {label}
      </Typography>
      <Typography variant={strong ? 'h5' : 'body1'} sx={{ fontWeight: 700, color: 'var(--game-text-primary)' }}>
        {value}
      </Typography>
    </Box>
  )
}

function MetaRow({ label, value }: { label: string; value: string }) {
  return (
    <Stack direction="row" justifyContent="space-between" gap={2}>
      <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
        {label}
      </Typography>
      <Typography variant="body2" sx={{ color: 'var(--game-text-primary)', textAlign: 'right' }}>
        {value}
      </Typography>
    </Stack>
  )
}
