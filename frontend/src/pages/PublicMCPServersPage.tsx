import React, { useMemo, useState } from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import BuildIcon from '@mui/icons-material/Build'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import ExtensionIcon from '@mui/icons-material/Extension'
import HubIcon from '@mui/icons-material/Hub'
import PublicIcon from '@mui/icons-material/Public'
import SchemaIcon from '@mui/icons-material/Schema'
import SpeedIcon from '@mui/icons-material/Speed'
import TimelineIcon from '@mui/icons-material/Timeline'
import {
  Box,
  Container,
  Grid,
  LinearProgress,
  Stack,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'

import {
  getPublicMCPServer,
  listPublicMCPServers,
  type PublicMCPServer,
  type PublicMCPTool,
} from '../api/publicMcpServers'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta, generateMcpServerMeta } from '../utils/seo'
import {
  GameAlert,
  GameButton,
  GameCard,
  GameChip,
  GameDataTable,
  GameDiscoverHeader,
  GameMetricCard,
  GamePanel,
  GameSearchFilterPanel,
  GameTooltip,
  motion,
  staggerContainerVariants,
  staggerItemVariants,
  type GameTableColumn
} from '../components/game'

type ScopeFilter = 'all' | 'platform' | 'ecosystem' | 'agent'
type ToolFilter = 'all' | 'called' | 'read-only' | 'state-changing' | 'open-world'

function fmtInt(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return new Intl.NumberFormat().format(Math.round(value))
}

function fmtPct(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return `${(value * 100).toFixed(0)}%`
}

function fmtMs(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '-'
  return `${Math.round(value)} ms`
}

function fmtDate(value: string | null | undefined): string {
  if (!value) return 'No recent public activity'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'No recent public activity'
  return date.toLocaleString()
}

function serverGlow(server: PublicMCPServer): string {
  if (!server.enabled) return 'var(--game-text-muted)'
  if (['running', 'healthy', 'active', 'external'].includes(server.status.toLowerCase())) {
    return 'var(--game-success)'
  }
  if (['pending', 'degraded'].includes(server.status.toLowerCase())) return 'var(--game-warning)'
  return 'var(--game-info)'
}

export default function PublicMCPServersPage() {
  const { instanceId } = useParams<{ instanceId?: string }>()
  const parsedInstanceId = instanceId ? Number(instanceId) : null
  if (parsedInstanceId && Number.isFinite(parsedInstanceId)) {
    return <PublicMCPServerDetailPage instanceId={parsedInstanceId} />
  }
  return <PublicMCPServerIndexPage />
}

function PublicMCPServerIndexPage() {
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [scope, setScope] = useState<ScopeFilter>('all')

  const indexMeta = useMemo(() => generateDiscoverHubMeta({ path: '/discover/mcp-servers' }), [])
  usePublicPageSeo(indexMeta)

  const query = useQuery({
    queryKey: ['public-mcp-servers', search, scope],
    queryFn: () => listPublicMCPServers({
      search: search.trim() || undefined,
      scope: scope === 'all' ? undefined : scope,
    }),
    staleTime: 45_000,
  })

  const servers = query.data?.servers || []
  const summary = query.data?.summary

  return (
    <Container maxWidth="xl" sx={{ py: { xs: 3, md: 5 } }}>
      <GameDiscoverHeader
        title="MCP Server Atlas"
        description="Public view of the tool servers that expand what LaborForge agents can do."
        icon={<HubIcon />}
        size="lg"
        sx={{ mb: 3 }}
      />

      {query.isLoading && <LinearProgress sx={{ mb: 2 }} />}
      {query.error && (
        <GameAlert severity="error" sx={{ mb: 2 }}>
          Failed to load the public MCP server atlas.
        </GameAlert>
      )}

      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={6} md={3}>
          <GameMetricCard value={summary?.server_count ?? 0} label="Public Servers" icon={<PublicIcon />} glowColor="var(--game-primary)" />
        </Grid>
        <Grid item xs={6} md={3}>
          <GameMetricCard value={summary?.tool_count ?? 0} label="Tools Exposed" icon={<BuildIcon />} glowColor="var(--game-info)" />
        </Grid>
        <Grid item xs={6} md={3}>
          <GameMetricCard value={summary?.recent_call_count ?? 0} label="7-Day Calls" icon={<TimelineIcon />} glowColor="var(--game-secondary)" />
        </Grid>
        <Grid item xs={6} md={3}>
          <GameMetricCard value={fmtPct(summary?.success_rate)} label="Success Rate" icon={<CheckCircleIcon />} glowColor="var(--game-success)" />
        </Grid>
      </Grid>

      <GameSearchFilterPanel
        searchValue={search}
        onSearchChange={setSearch}
        searchPlaceholder="Search public MCP servers..."
        wrapped
        cornerAccents
        sx={{ mb: 3 }}
        filters={[
          {
            key: 'scope',
            label: 'Scope',
            value: scope,
            onChange: (value) => setScope(value as ScopeFilter),
            options: [
              { value: 'all', label: 'All Scopes' },
              { value: 'platform', label: 'Platform' },
              { value: 'ecosystem', label: 'Ecosystem' },
              { value: 'agent', label: 'Agent' },
            ],
          },
        ]}
      />

      {servers.length === 0 && !query.isLoading ? (
        <GameCard variant="outlined" cornerAccents>
          <Typography sx={{ textAlign: 'center', color: 'var(--game-text-secondary)', py: 4 }}>
            No public MCP servers match the current filters.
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
            {servers.map((server) => (
              <Grid item xs={12} md={6} xl={4} key={server.id}>
                <motion.div variants={staggerItemVariants} style={{ height: '100%' }}>
                  <GameCard
                    interactive
                    cornerAccents
                    glowIntensity="subtle"
                    glowColor={serverGlow(server)}
                    onClick={() => navigate(`/discover/mcp-servers/${server.id}`)}
                    sx={{ height: '100%', cursor: 'pointer' }}
                    agentId={`public-mcp-server-${server.id}`}
                    agentName={server.display_name}
                    agentContext={{
                      tools: String(server.tool_count),
                      recentCalls: String(server.analytics.call_count),
                      scope: server.scope,
                    }}
                  >
                    <Stack spacing={2}>
                      <Stack direction="row" justifyContent="space-between" gap={2}>
                        <Box sx={{ minWidth: 0 }}>
                          <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 700 }}>
                            {server.display_name}
                          </Typography>
                          <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                            {server.description || 'MCP server capability package'}
                          </Typography>
                        </Box>
                        <GameChip size="small" label={server.scope} variant="outlined" />
                      </Stack>

                      <Stack direction="row" gap={1} flexWrap="wrap">
                        {server.is_internal && <GameChip size="small" label="LaborForge" color="primary" />}
                        {server.is_official && <GameChip size="small" label="Official" color="success" />}
                        <GameChip size="small" label={server.transport_type} variant="outlined" />
                        <GameChip size="small" label={`${fmtInt(server.tool_count)} tools`} variant="outlined" />
                      </Stack>

                      <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 1, pt: 1, borderTop: '1px solid var(--game-border-subtle)' }}>
                        <MiniStat label="Calls" value={fmtInt(server.analytics.call_count)} />
                        <MiniStat label="Success" value={fmtPct(server.analytics.success_rate)} />
                        <MiniStat label="Latency" value={fmtMs(server.analytics.avg_latency_ms)} />
                      </Box>

                      {server.capabilities.length > 0 && (
                        <Stack direction="row" gap={0.5} flexWrap="wrap">
                          {server.capabilities.slice(0, 4).map((capability) => (
                            <GameChip key={capability} size="small" label={capability} variant="outlined" />
                          ))}
                        </Stack>
                      )}
                    </Stack>
                  </GameCard>
                </motion.div>
              </Grid>
            ))}
          </motion.div>
        </Grid>
      )}
    </Container>
  )
}

function PublicMCPServerDetailPage({ instanceId }: { instanceId: number }) {
  const navigate = useNavigate()
  const [search, setSearch] = useState('')
  const [toolFilter, setToolFilter] = useState<ToolFilter>('all')

  const query = useQuery({
    queryKey: ['public-mcp-server', instanceId],
    queryFn: () => getPublicMCPServer(instanceId),
    staleTime: 45_000,
  })
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(query.isLoading)

  const server = query.data?.server
  const detailMeta = useMemo(() => {
    if (!server) return null
    return generateMcpServerMeta({
      instance_id: server.instance_id,
      display_name: server.display_name,
      description: server.description,
    })
  }, [server])
  usePublicPageSeo(detailMeta)

  const tools = query.data?.tools || []
  const filteredTools = useMemo(() => {
    const text = search.trim().toLowerCase()
    return tools.filter((tool) => {
      const haystack = [
        tool.name,
        tool.title,
        tool.description,
        ...tool.capabilities,
        ...tool.input_properties.map((prop) => `${prop.name} ${prop.type} ${prop.description || ''}`),
      ].join(' ').toLowerCase()
      if (text && !haystack.includes(text)) return false
      if (toolFilter === 'called' && tool.usage.call_count === 0) return false
      if (toolFilter === 'read-only' && !tool.annotations.readOnlyHint) return false
      if (toolFilter === 'state-changing' && tool.annotations.readOnlyHint) return false
      if (toolFilter === 'open-world' && !tool.annotations.openWorldHint) return false
      return true
    })
  }, [search, toolFilter, tools])

  const toolColumns: GameTableColumn<PublicMCPTool>[] = [
    {
      key: 'title',
      label: 'Tool',
      width: '30%',
      render: (_value, tool) => (
        <Box>
          <Typography variant="body2" sx={{ fontWeight: 700, color: 'var(--game-text-primary)' }}>
            {tool.title}
          </Typography>
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            {tool.description || tool.name}
          </Typography>
        </Box>
      ),
    },
    {
      key: 'usage',
      label: '7-Day Calls',
      align: 'right',
      width: 120,
      render: (_value, tool) => fmtInt(tool.usage.call_count),
    },
    {
      key: 'success_rate',
      label: 'Success',
      align: 'right',
      width: 100,
      render: (_value, tool) => fmtPct(tool.usage.success_rate),
    },
    {
      key: 'avg_latency_ms',
      label: 'Latency',
      align: 'right',
      width: 100,
      render: (_value, tool) => fmtMs(tool.usage.avg_latency_ms),
    },
    {
      key: 'annotations',
      label: 'Behavior',
      width: 180,
      render: (_value, tool) => (
        <Stack direction="row" gap={0.5} flexWrap="wrap">
          {tool.annotations.readOnlyHint && <GameChip size="small" label="Read only" color="success" />}
          {tool.annotations.destructiveHint && <GameChip size="small" label="Destructive" color="warning" />}
          {tool.annotations.openWorldHint && <GameChip size="small" label="Open world" variant="outlined" />}
          {!tool.annotations.readOnlyHint && !tool.annotations.destructiveHint && !tool.annotations.openWorldHint && (
            <GameChip size="small" label="Action" variant="outlined" />
          )}
        </Stack>
      ),
    },
    {
      key: 'input_properties',
      label: 'Inputs',
      hideOnMobile: true,
      render: (_value, tool) => (
        <Stack direction="row" gap={0.5} flexWrap="wrap">
          {tool.input_properties.length === 0 ? (
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>No public schema</Typography>
          ) : tool.input_properties.slice(0, 5).map((property) => (
            <GameTooltip key={property.name} title={property.description || property.type}>
              <GameChip
                size="small"
                label={`${property.name}${property.required ? '*' : ''}`}
                variant="outlined"
              />
            </GameTooltip>
          ))}
        </Stack>
      ),
    },
  ]

  if (query.isLoading) {
    return (
      <Container maxWidth="xl" sx={{ py: 5 }}>
        <LinearProgress />
      </Container>
    )
  }

  if (query.error || !server) {
    return (
      <Container maxWidth="xl" sx={{ py: 5 }}>
        <GameAlert severity="error">This public MCP server could not be loaded.</GameAlert>
      </Container>
    )
  }

  return (
    <Container maxWidth="xl" sx={{ py: { xs: 3, md: 5 } }}>
      <Stack direction={{ xs: 'column', md: 'row' }} justifyContent="space-between" alignItems={{ xs: 'stretch', md: 'center' }} gap={2} sx={{ mb: 3 }}>
        <Stack direction="row" gap={2} alignItems="center">
          <GameButton variant="ghost" size="sm" startIcon={<ArrowBackIcon />} onClick={() => navigate('/discover/mcp-servers')}>
            Back
          </GameButton>
          <Box>
            <Typography variant="overline" sx={{ color: 'var(--game-text-accent)', letterSpacing: 2 }}>
              Public MCP Server
            </Typography>
            <Typography variant="h3" sx={{ fontFamily: 'var(--game-font-display)', fontWeight: 700 }}>
              {server.display_name}
            </Typography>
            <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)', maxWidth: 760 }}>
              {server.description || 'Public tool capability package for LaborForge agents.'}
            </Typography>
          </Box>
        </Stack>
      </Stack>

      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={6} md={2.4}>
          <GameMetricCard value={server.tool_count} label="Tools" icon={<BuildIcon />} glowColor="var(--game-info)" />
        </Grid>
        <Grid item xs={6} md={2.4}>
          <GameMetricCard value={server.analytics.call_count} label="7-Day Calls" icon={<TimelineIcon />} glowColor="var(--game-secondary)" />
        </Grid>
        <Grid item xs={6} md={2.4}>
          <GameMetricCard value={fmtPct(server.analytics.success_rate)} label="Success Rate" icon={<CheckCircleIcon />} glowColor="var(--game-success)" />
        </Grid>
        <Grid item xs={6} md={2.4}>
          <GameMetricCard value={fmtMs(server.analytics.avg_latency_ms)} label="Avg Latency" icon={<SpeedIcon />} glowColor="var(--game-warning)" />
        </Grid>
        <Grid item xs={12} md={2.4}>
          <GameMetricCard value={server.transport_type} label="Transport" icon={<ExtensionIcon />} glowColor="var(--game-primary)" />
        </Grid>
      </Grid>

      <Grid container spacing={2} sx={{ mb: 3 }}>
        <Grid item xs={12} md={4}>
          <GamePanel title="Capability Profile" subtitle="Public metadata for this server" icon={<SchemaIcon />} glowColor="var(--game-primary)">
            <Stack spacing={1.5}>
              <MetaRow label="Scope" value={server.scope} />
              <MetaRow label="Status" value={server.status} />
              <MetaRow label="Last used" value={fmtDate(server.analytics.last_used_at)} />
              <MetaRow label="Last tool sync" value={fmtDate(server.last_tool_sync)} />
            </Stack>
          </GamePanel>
        </Grid>
        <Grid item xs={12} md={8}>
          <GamePanel title="Public Capabilities" subtitle="Tool tags advertised by this package" icon={<HubIcon />} glowColor="var(--game-secondary)">
            <Stack direction="row" gap={1} flexWrap="wrap">
              {server.capabilities.length === 0 ? (
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  No capability tags published yet.
                </Typography>
              ) : server.capabilities.map((capability) => (
                <GameChip key={capability} label={capability} variant="outlined" />
              ))}
            </Stack>
          </GamePanel>
        </Grid>
      </Grid>

      <GamePanel title="Public Tool Data" subtitle="Descriptions, safe behavior hints, input shapes, and aggregate usage" icon={<BuildIcon />} glowColor="var(--game-primary)">
        <GameSearchFilterPanel
          searchValue={search}
          onSearchChange={setSearch}
          searchPlaceholder="Search tools and inputs..."
          wrapped={false}
          filters={[
            {
              key: 'tool-filter',
              label: 'Tool Filter',
              value: toolFilter,
              onChange: (value) => setToolFilter(value as ToolFilter),
              options: [
                { value: 'all', label: 'All Tools' },
                { value: 'called', label: 'Recently Called' },
                { value: 'read-only', label: 'Read Only' },
                { value: 'state-changing', label: 'State Changing' },
                { value: 'open-world', label: 'Open World' },
              ],
            },
          ]}
          sx={{ mb: 2 }}
        />
        <GameDataTable<PublicMCPTool>
          columns={toolColumns}
          data={filteredTools}
          getRowKey={(tool) => tool.name}
          emptyMessage="No public tools match the current filters."
          hoverable
          striped
        />
      </GamePanel>
    </Container>
  )
}

function MiniStat({ label, value }: { label: string; value: string }) {
  return (
    <Box>
      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', textTransform: 'uppercase', letterSpacing: 1 }}>
        {label}
      </Typography>
      <Typography variant="body1" sx={{ fontWeight: 700, color: 'var(--game-text-primary)' }}>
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
