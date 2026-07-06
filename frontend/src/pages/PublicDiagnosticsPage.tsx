import React, { Suspense, useEffect, useMemo, useState } from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import DescriptionIcon from '@mui/icons-material/Description'
import ErrorIcon from '@mui/icons-material/Error'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import ExtensionIcon from '@mui/icons-material/Extension'
import FilterListIcon from '@mui/icons-material/FilterList'
import LightbulbIcon from '@mui/icons-material/Lightbulb'
import PauseCircleIcon from '@mui/icons-material/PauseCircle'
import PublicIcon from '@mui/icons-material/Public'
import ScheduleIcon from '@mui/icons-material/Schedule'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import WarningIcon from '@mui/icons-material/Warning'
import WorkIcon from '@mui/icons-material/Work'
import {
  Box,
  Button,
  Container,
  Divider,
  Grid,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Stack,
  Tab,
  Tabs,
  ToggleButton,
  ToggleButtonGroup,
  Typography
} from '@mui/material'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useSession } from '../components/SessionManager'
import {
  GameAlert,
  GameBadge,
  GameButton,
  GameCard,
  GameChip,
  GameMetricCard,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../components/game'
import { DiscoverPageSkeleton } from '../components/skeletons'
import { navigateWithIntent } from '../utils/navigationLoading'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateApexPageMeta } from '../utils/seo'

/**
 * PublicDiagnosticsPage
 *
 * "Why is it broken?" - Deep dive into platform issues and agent configuration.
 * Focuses on actionable items: errors, misconfigured agents, recommendations.
 * Does NOT duplicate Status page metrics or Dashboard charts.
 */

interface FederationDiagnostics {
  enabled: boolean
  kill_switch_active: boolean
  maintenance_mode: boolean
  peer_summary: {
    total: number
    reachable: number
    unreachable: number
    by_trust: Record<string, number>
  }
  gossip: {
    last_run: string | null
    peers_discovered: number
  }
  abuse_reports: {
    open: number
    investigating: number
  }
  a2a: {
    enabled: boolean
    tasks_today: number
    tasks_failed_today: number
  }
}

interface TaskBreakdown {
  task_name: string
  status: string
  last_run: string | null
  last_error: string | null
}

interface TasksDiagnostics {
  total: number
  ok: number
  failed_1h: number
  failed_24h: number
  stale_24h: number
  breakdown: TaskBreakdown[]
  recommendations: string[]
}

interface WorkflowBreakdown {
  workflow_id: number
  name: string
  failed_count: number
  last_error: string | null
}

interface WorkflowsDiagnostics {
  total_24h: number
  failed_24h: number
  stuck: number
  breakdown: WorkflowBreakdown[]
  recommendations: string[]
}

interface ContentBreakdown {
  status: string
  count: number
}

interface ContentDiagnostics {
  total_docs: number
  pending: number
  processing: number
  failed: number
  stuck_count: number
  breakdown: ContentBreakdown[]
  sample_failures: { id: number; title?: string; error?: string }[]
  recommendations: string[]
}

interface MCPBreakdown {
  instance_id: number
  name: string
  status: string
  tool_count: number
  last_error: string | null
  ecosystem_name?: string
}

interface MCPDiagnostics {
  total_instances: number
  ok: number
  unreachable: number
  no_tools: number
  breakdown: MCPBreakdown[]
  recommendations: string[]
}

interface DegradationBreakdown {
  scope: string
  entity_id: number
  name?: string
  status: string
  reason: string | null
  triggered_by: string | null
}

interface DegradationDiagnostics {
  total_degraded: number
  total_disabled: number
  by_scope: DegradationBreakdown[]
  recommendations: string[]
}

interface DiagnosticsResponse {
  timestamp: string
  status: 'healthy' | 'degraded' | 'unhealthy' | 'error'
  checks: Record<string, string | number | boolean>
  counts: {
    ecosystems?: number
    agents?: number
    users?: number
  }
  errors: string[]
  federation?: FederationDiagnostics
  tasks?: TasksDiagnostics
  workflows?: WorkflowsDiagnostics
  content?: ContentDiagnostics
  mcp?: MCPDiagnostics
  degradation?: DegradationDiagnostics
}

interface AgentDiagnostic {
  id: number
  name: string
  enabled: boolean
  model: string | null
  provider: string | null
  has_api_key: boolean
  model_exists: boolean
  status: 'ok' | 'warning' | 'error'
  issues: string[]
}

interface EcosystemDiagnostic {
  id: number
  name: string
  slug: string
  is_active: boolean
  agents: AgentDiagnostic[]
}

interface AgentDiagnosticsResponse {
  timestamp: string
  system_ecosystems: EcosystemDiagnostic[]
  model_catalog_count: number
  warnings: string[]
  recommendations: string[]
}

type AgentFilter = 'all' | 'issues' | 'ok'

export function PublicDiagnosticsPage() {
  return (
    <Suspense fallback={<DiscoverPageSkeleton />}>
      <PublicDiagnosticsPageContent />
    </Suspense>
  )
}

type DiagnosticTab = 'agents' | 'tasks' | 'workflows' | 'content' | 'mcp' | 'degradation' | 'federation'
type DiagnosticsSeverity = 'success' | 'warning' | 'error'

const DIAGNOSTIC_TAB_LABELS: Record<DiagnosticTab, string> = {
  agents: 'Agents',
  tasks: 'Tasks',
  workflows: 'Workflows',
  content: 'Content',
  mcp: 'MCP',
  degradation: 'Degradation',
  federation: 'Federation',
}

function formatTimestamp(iso: string) {
  const parsed = Date.parse(iso)
  if (!Number.isFinite(parsed)) return 'Timestamp unavailable'
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(parsed)
}

function diagnosticsSeverity(status: DiagnosticsResponse['status']): DiagnosticsSeverity {
  if (status === 'healthy') return 'success'
  if (status === 'degraded') return 'warning'
  return 'error'
}

function getSeverityTone(severity: DiagnosticsSeverity) {
  switch (severity) {
    case 'success':
      return {
        color: 'var(--game-success)',
        label: 'Operational',
        alertSeverity: 'success' as const,
      }
    case 'warning':
      return {
        color: 'var(--game-warning)',
        label: 'Degraded',
        alertSeverity: 'warning' as const,
      }
    case 'error':
    default:
      return {
        color: 'var(--game-danger)',
        label: 'Unhealthy',
        alertSeverity: 'error' as const,
      }
  }
}

function PublicDiagnosticsPageContent() {
  const navigate = useNavigate()
  const { isAuthenticated } = useSession()
  const [expandedEcosystems, setExpandedEcosystems] = useState<Record<number, boolean>>({})
  const [agentFilter, setAgentFilter] = useState<AgentFilter>('issues')
  const [activeTab, setActiveTab] = useState<DiagnosticTab>('agents')
  const [expandedSections, setExpandedSections] = useState<Record<string, boolean>>({})

  const toggleEcosystemExpand = (ecosystemId: number) => {
    setExpandedEcosystems(prev => ({
      ...prev,
      [ecosystemId]: !prev[ecosystemId]
    }))
  }

  const toggleSection = (section: string) => {
    setExpandedSections(prev => ({
      ...prev,
      [section]: !prev[section]
    }))
  }

  const diagnosticsMeta = useMemo(() => generateApexPageMeta('diagnostics'), [])
  usePublicPageSeo(diagnosticsMeta)

  const { data: diagnostics } = useSuspenseQuery<DiagnosticsResponse>({
    queryKey: ['public-diagnostics'],
    queryFn: async () => {
      const response = await api.get('/api/public/diagnostics')
      return response.data
    },
    refetchInterval: 30000,
  })

  const { data: agentDiagnostics } = useSuspenseQuery<AgentDiagnosticsResponse>({
    queryKey: ['public-diagnostics-agents'],
    queryFn: async () => {
      const response = await api.get('/api/public/diagnostics/agents')
      return response.data
    },
    refetchInterval: 30000,
  })

  // Compute issue statistics
  const issueStats = useMemo(() => {
    let totalAgents = 0
    let agentsWithIssues = 0
    let agentsOk = 0
    let inactiveEcosystems = 0
    const issuesByType: Record<string, number> = {}

    agentDiagnostics.system_ecosystems.forEach(eco => {
      if (!eco.is_active) inactiveEcosystems++
      eco.agents.forEach(agent => {
        totalAgents++
        if (agent.status === 'ok') {
          agentsOk++
        } else {
          agentsWithIssues++
          agent.issues.forEach(issue => {
            // Categorize issues
            if (issue.includes('API key')) {
              issuesByType['Missing API Key'] = (issuesByType['Missing API Key'] || 0) + 1
            } else if (issue.includes('model')) {
              issuesByType['Invalid Model'] = (issuesByType['Invalid Model'] || 0) + 1
            } else if (issue.includes('provider')) {
              issuesByType['Provider Issue'] = (issuesByType['Provider Issue'] || 0) + 1
            } else {
              issuesByType['Other'] = (issuesByType['Other'] || 0) + 1
            }
          })
        }
      })
    })

    return { totalAgents, agentsWithIssues, agentsOk, inactiveEcosystems, issuesByType }
  }, [agentDiagnostics])

  // Filter agents based on selected filter
  const getFilteredAgents = (agents: AgentDiagnostic[]) => {
    switch (agentFilter) {
      case 'issues':
        return agents.filter(a => a.status !== 'ok')
      case 'ok':
        return agents.filter(a => a.status === 'ok')
      default:
        return agents
    }
  }

  const getStatusColor = (status: string) => {
    switch (status) {
      case 'healthy':
      case 'ok':
        return 'var(--game-success, #00ff88)'
      case 'degraded':
      case 'warning':
        return 'var(--game-warning, #ffaa00)'
      case 'unhealthy':
      case 'error':
        return 'var(--game-danger, #ff3366)'
      default:
        return 'var(--game-text-muted)'
    }
  }

  const getStatusIcon = (status: string, size: number = 20) => {
    const sx = { fontSize: size }
    switch (status) {
      case 'healthy':
      case 'ok':
        return <CheckCircleIcon sx={{ ...sx, color: 'var(--game-success)' }} />
      case 'degraded':
      case 'warning':
        return <WarningIcon sx={{ ...sx, color: 'var(--game-warning)' }} />
      default:
        return <ErrorIcon sx={{ ...sx, color: 'var(--game-danger)' }} />
    }
  }

  // Calculate issues for each component
  const componentIssues = useMemo(() => {
    const issues: Record<string, number> = {
      agents: issueStats.agentsWithIssues,
      tasks: (diagnostics.tasks?.failed_24h || 0) + (diagnostics.tasks?.stale_24h || 0),
      workflows: diagnostics.workflows?.failed_24h || 0,
      content: (diagnostics.content?.failed || 0) + (diagnostics.content?.stuck_count || 0),
      mcp: diagnostics.mcp?.unreachable || 0,
      degradation: (diagnostics.degradation?.total_degraded || 0) + (diagnostics.degradation?.total_disabled || 0),
      federation: diagnostics.federation ? (
        (diagnostics.federation.peer_summary.unreachable || 0) +
        (diagnostics.federation.abuse_reports.open || 0) +
        (diagnostics.federation.a2a.tasks_failed_today || 0)
      ) : 0,
    }
    return issues
  }, [diagnostics, issueStats])

  const totalIssues = Object.values(componentIssues).reduce((a, b) => a + b, 0) + diagnostics.errors.length + issueStats.inactiveEcosystems

  const hasFederationIssues = diagnostics.federation && (
    diagnostics.federation.kill_switch_active ||
    diagnostics.federation.maintenance_mode ||
    diagnostics.federation.peer_summary.unreachable > 0 ||
    diagnostics.federation.abuse_reports.open > 0 ||
    diagnostics.federation.a2a.tasks_failed_today > 0
  )
  const hasTaskIssues = (diagnostics.tasks?.failed_24h || 0) > 0 || (diagnostics.tasks?.stale_24h || 0) > 0
  const hasWorkflowIssues = (diagnostics.workflows?.failed_24h || 0) > 0
  const hasContentIssues = (diagnostics.content?.failed || 0) > 0 || (diagnostics.content?.stuck_count || 0) > 0
  const hasMCPIssues = (diagnostics.mcp?.unreachable || 0) > 0
  const hasDegradationIssues = (diagnostics.degradation?.total_degraded || 0) > 0 || (diagnostics.degradation?.total_disabled || 0) > 0
  const hasAnyIssues = totalIssues > 0
  const activeTabLabel = DIAGNOSTIC_TAB_LABELS[activeTab]
  const severity = diagnosticsSeverity(diagnostics.status)
  const severityTone = getSeverityTone(severity)
  const primaryRecommendations = agentDiagnostics.recommendations.slice(0, 3)

  return (
    <Container maxWidth="xl" sx={{ py: { xs: 2.5, sm: 4 }, overflowX: 'hidden' }}>
      {/* Header */}
      <Box sx={{ mb: { xs: 2.5, sm: 3 } }}>
        <GameButton
          variant="ghost"
          size="sm"
          onClick={() => navigateWithIntent(navigate, '/status')}
          sx={{ mb: { xs: 1.5, sm: 2 } }}
        >
          <ArrowBackIcon sx={{ mr: 1, fontSize: 18 }} />
          Back to Status
        </GameButton>

        <GameCard
          variant="default"
          size="lg"
          sx={{
            p: { xs: 2, sm: 2.5 },
            overflow: 'hidden',
          }}
          data-agent-section="diagnostics-hero"
        >
          <Stack spacing={2}>
            <Stack
              direction={{ xs: 'column', md: 'row' }}
              alignItems={{ xs: 'flex-start', md: 'center' }}
              justifyContent="space-between"
              gap={1.5}
            >
              <Box sx={{ minWidth: 0 }}>
                <Stack direction="row" alignItems="center" spacing={1} flexWrap="wrap" useFlexGap>
                  <Typography
                    variant="h4"
                    sx={{
                      fontFamily: 'var(--game-font-heading)',
                      fontWeight: 800,
                      color: 'var(--game-text-primary)',
                      textShadow: '0 0 20px var(--game-primary-glow)',
                      lineHeight: 1,
                      textWrap: 'balance',
                    }}
                  >
                    Diagnostics
                  </Typography>
                  <GameBadge
                    severity={severity === 'success' ? 'success' : severity === 'warning' ? 'warning' : 'error'}
                    variant="soft"
                    size="sm"
                  >
                    {severityTone.label}
                  </GameBadge>
                </Stack>
                <Typography
                  variant="body2"
                  sx={{
                    mt: 1,
                    color: 'var(--game-text-secondary)',
                    maxWidth: 760,
                    textWrap: 'pretty',
                  }}
                >
                  Public triage for platform health, configuration drift, and capability blockers. Status pages show the signal; diagnostics explain what to inspect next.
                </Typography>
              </Box>
              <Stack spacing={0.5} alignItems={{ xs: 'flex-start', md: 'flex-end' }}>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Last updated
                </Typography>
                <Typography
                  variant="body2"
                  sx={{
                    color: 'var(--game-text-primary)',
                    fontVariantNumeric: 'tabular-nums',
                  }}
                >
                  {formatTimestamp(diagnostics.timestamp)}
                </Typography>
              </Stack>
            </Stack>

            <Grid container spacing={1.5}>
              <Grid item xs={6} md={3}>
                <GameMetricCard
                  value={totalIssues}
                  label="Open Signals"
                  icon={<WarningIcon />}
                  size="sm"
                  glowColor={severityTone.color}
                  animated={false}
                  agentId="diagnostics-open-signals"
                />
              </Grid>
              <Grid item xs={6} md={3}>
                <GameMetricCard
                  value={issueStats.agentsWithIssues}
                  label="Agent Config"
                  icon={<SmartToyIcon />}
                  size="sm"
                  glowColor={componentIssues.agents > 0 ? 'var(--game-warning)' : 'var(--game-success)'}
                  animated={false}
                  onClick={() => setActiveTab('agents')}
                  agentId="diagnostics-agent-issues"
                />
              </Grid>
              <Grid item xs={6} md={3}>
                <GameMetricCard
                  value={componentIssues.workflows + componentIssues.tasks}
                  label="Work Queue"
                  icon={<WorkIcon />}
                  size="sm"
                  glowColor={componentIssues.workflows + componentIssues.tasks > 0 ? 'var(--game-warning)' : 'var(--game-success)'}
                  animated={false}
                  onClick={() => setActiveTab(componentIssues.tasks > 0 ? 'tasks' : 'workflows')}
                  agentId="diagnostics-work-queue"
                />
              </Grid>
              <Grid item xs={6} md={3}>
                <GameMetricCard
                  value={(diagnostics.mcp?.unreachable || 0) + (diagnostics.degradation?.total_disabled || 0)}
                  label="Hard Blocks"
                  icon={<PauseCircleIcon />}
                  size="sm"
                  glowColor={(diagnostics.mcp?.unreachable || 0) + (diagnostics.degradation?.total_disabled || 0) > 0 ? 'var(--game-danger)' : 'var(--game-success)'}
                  animated={false}
                  onClick={() => setActiveTab(hasMCPIssues ? 'mcp' : 'degradation')}
                  agentId="diagnostics-hard-blocks"
                />
              </Grid>
            </Grid>

            <GameAlert severity={severityTone.alertSeverity} variant="outlined" title={hasAnyIssues ? `${activeTabLabel}: Review Needed` : 'All Clear'}>
              {hasAnyIssues
                ? 'Use the tabs below to inspect each subsystem. Public diagnostics stay bounded; authenticated operators can jump from these signals into tasks, logs, and admin dashboards.'
                : 'No public diagnostic issues are currently reported. Authenticated operators can still inspect deeper telemetry from the dashboard.'}
            </GameAlert>

            {isAuthenticated && (
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} useFlexGap flexWrap="wrap">
                <GameButton
                  variant="secondary"
                  size="sm"
                  onClick={() => navigateWithIntent(navigate, '/dashboard')}
                >
                  Open Dashboard
                </GameButton>
                <GameButton
                  variant="ghost"
                  size="sm"
                  onClick={() => navigateWithIntent(navigate, '/tasks')}
                >
                  Inspect Task Queue
                </GameButton>
              </Stack>
            )}
          </Stack>
        </GameCard>
      </Box>

      <Grid
        container
        spacing={{ xs: 2, sm: 3 }}
        component={motion.div}
        variants={staggerContainerVariants}
        initial="hidden"
        animate="visible"
        sx={{ minWidth: 0 }}
      >
        {/* TRIAGE SECTION - Compact issue overview with clickable cards */}
        {hasAnyIssues && (
          <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
            <GameCard variant="default" size="lg" sx={{ p: { xs: 2, sm: 2.5 } }} data-agent-section="diagnostics-triage">
              <Stack spacing={2}>
                <Stack direction="row" alignItems="center" spacing={1} mb={2}>
                  <WarningIcon sx={{ color: 'var(--game-warning)' }} />
                  <Typography
                    variant="h6"
                    sx={{
                      fontFamily: 'var(--game-font-heading)',
                      fontWeight: 600,
                      color: 'var(--game-text-primary)',
                    }}
                  >
                    Needs Attention
                  </Typography>
                  <GameChip
                    label={`${totalIssues} issues`}
                    size="small"
                    sx={{ bgcolor: 'rgba(255, 170, 0, 0.15)', color: 'var(--game-warning)' }}
                  />
                </Stack>

                {/* System Errors - Always show first if present */}
                {diagnostics.errors.length > 0 && (
                  <GameAlert severity="error" variant="outlined" title="System Errors">
                    <List dense disablePadding>
                      {diagnostics.errors.map((error, i) => (
                        <ListItem key={i} disablePadding sx={{ py: 0.25 }}>
                          <ListItemText primary={error} primaryTypographyProps={{ variant: 'body2' }} />
                        </ListItem>
                      ))}
                    </List>
                  </GameAlert>
                )}

                {/* Issue cards - clickable to navigate to tab */}
                <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
                  {componentIssues.agents > 0 && (
                    <GameChip
                      icon={<SmartToyIcon />}
                      label={`${componentIssues.agents} Agent${componentIssues.agents > 1 ? 's' : ''}`}
                      onClick={() => setActiveTab('agents')}
                      sx={{
                        cursor: 'pointer',
                        bgcolor: activeTab === 'agents' ? 'var(--game-warning)' : 'rgba(255, 170, 0, 0.15)',
                        color: activeTab === 'agents' ? 'var(--game-background)' : 'var(--game-warning)',
                        '&:hover': { bgcolor: 'rgba(255, 170, 0, 0.3)' },
                      }}
                    />
                  )}
                  {componentIssues.tasks > 0 && (
                    <GameChip
                      icon={<ScheduleIcon />}
                      label={`${componentIssues.tasks} Task${componentIssues.tasks > 1 ? 's' : ''}`}
                      onClick={() => setActiveTab('tasks')}
                      sx={{
                        cursor: 'pointer',
                        bgcolor: activeTab === 'tasks' ? 'var(--game-warning)' : 'rgba(255, 170, 0, 0.15)',
                        color: activeTab === 'tasks' ? 'var(--game-background)' : 'var(--game-warning)',
                        '&:hover': { bgcolor: 'rgba(255, 170, 0, 0.3)' },
                      }}
                    />
                  )}
                  {componentIssues.workflows > 0 && (
                    <GameChip
                      icon={<WorkIcon />}
                      label={`${componentIssues.workflows} Workflow${componentIssues.workflows > 1 ? 's' : ''}`}
                      onClick={() => setActiveTab('workflows')}
                      sx={{
                        cursor: 'pointer',
                        bgcolor: activeTab === 'workflows' ? 'var(--game-warning)' : 'rgba(255, 170, 0, 0.15)',
                        color: activeTab === 'workflows' ? 'var(--game-background)' : 'var(--game-warning)',
                        '&:hover': { bgcolor: 'rgba(255, 170, 0, 0.3)' },
                      }}
                    />
                  )}
                  {componentIssues.content > 0 && (
                    <GameChip
                      icon={<DescriptionIcon />}
                      label={`${componentIssues.content} Document${componentIssues.content > 1 ? 's' : ''}`}
                      onClick={() => setActiveTab('content')}
                      sx={{
                        cursor: 'pointer',
                        bgcolor: activeTab === 'content' ? 'var(--game-warning)' : 'rgba(255, 170, 0, 0.15)',
                        color: activeTab === 'content' ? 'var(--game-background)' : 'var(--game-warning)',
                        '&:hover': { bgcolor: 'rgba(255, 170, 0, 0.3)' },
                      }}
                    />
                  )}
                  {componentIssues.mcp > 0 && (
                    <GameChip
                      icon={<ExtensionIcon />}
                      label={`${componentIssues.mcp} MCP Server${componentIssues.mcp > 1 ? 's' : ''}`}
                      onClick={() => setActiveTab('mcp')}
                      sx={{
                        cursor: 'pointer',
                        bgcolor: activeTab === 'mcp' ? 'var(--game-danger)' : 'rgba(255, 51, 102, 0.15)',
                        color: activeTab === 'mcp' ? 'var(--game-background)' : 'var(--game-danger)',
                        '&:hover': { bgcolor: 'rgba(255, 51, 102, 0.3)' },
                      }}
                    />
                  )}
                  {componentIssues.degradation > 0 && (
                    <GameChip
                      icon={<PauseCircleIcon />}
                      label={`${componentIssues.degradation} Degraded`}
                      onClick={() => setActiveTab('degradation')}
                      sx={{
                        cursor: 'pointer',
                        bgcolor: activeTab === 'degradation' ? 'var(--game-danger)' : 'rgba(255, 51, 102, 0.15)',
                        color: activeTab === 'degradation' ? 'var(--game-background)' : 'var(--game-danger)',
                        '&:hover': { bgcolor: 'rgba(255, 51, 102, 0.3)' },
                      }}
                    />
                  )}
                  {componentIssues.federation > 0 && (
                    <GameChip
                      icon={<PublicIcon />}
                      label={`${componentIssues.federation} Federation`}
                      onClick={() => setActiveTab('federation')}
                      sx={{
                        cursor: 'pointer',
                        bgcolor: activeTab === 'federation' ? 'var(--game-warning)' : 'rgba(255, 170, 0, 0.15)',
                        color: activeTab === 'federation' ? 'var(--game-background)' : 'var(--game-warning)',
                        '&:hover': { bgcolor: 'rgba(255, 170, 0, 0.3)' },
                      }}
                    />
                  )}
                  {issueStats.inactiveEcosystems > 0 && (
                    <GameChip
                      icon={<ErrorIcon />}
                      label={`${issueStats.inactiveEcosystems} Inactive Ecosystem${issueStats.inactiveEcosystems > 1 ? 's' : ''}`}
                      sx={{
                        bgcolor: 'rgba(255, 51, 102, 0.15)',
                        color: 'var(--game-danger)',
                      }}
                    />
                  )}
                </Stack>
              </Stack>
            </GameCard>
          </Grid>
        )}

        {/* ALL CLEAR - when nothing needs attention */}
        {!hasAnyIssues && (
          <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
            <GameCard
              variant="default"
              size="lg"
              glowColor="var(--game-success)"
              sx={{ p: { xs: 2.5, sm: 4 }, textAlign: 'center', borderColor: 'var(--game-success)' }}
            >
              <CheckCircleIcon sx={{ fontSize: 48, color: 'var(--game-success)', mb: 1 }} />
              <Typography variant="h5" sx={{ color: 'var(--game-success)', fontWeight: 600, mb: 1, fontFamily: 'var(--game-font-heading)' }}>
                All Systems Operational
              </Typography>
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', textWrap: 'pretty' }}>
                No issues detected across {issueStats.totalAgents} agents, {diagnostics.tasks?.total || 0} tasks, {diagnostics.mcp?.total_instances || 0} MCP servers.
              </Typography>
            </GameCard>
          </Grid>
        )}

        {/* RECOMMENDATIONS */}
        {primaryRecommendations.length > 0 && (
          <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
            <GameCard variant="default" size="lg" sx={{ p: { xs: 2, sm: 2.5 } }} data-agent-section="diagnostics-recommendations">
              <Stack spacing={1.5}>
                <Stack direction="row" alignItems="center" spacing={1} mb={2}>
                  <LightbulbIcon sx={{ color: 'var(--game-warning)' }} />
                  <Typography
                    variant="h6"
                    sx={{
                      fontFamily: 'var(--game-font-heading)',
                      fontWeight: 600,
                      color: 'var(--game-text-primary)',
                    }}
                  >
                    Recommendations
                  </Typography>
                </Stack>
                <List dense disablePadding>
                  {primaryRecommendations.map((rec, i) => (
                    <ListItem key={i} sx={{ py: 0.5, px: 0 }}>
                      <ListItemIcon sx={{ minWidth: 32 }}>
                        <Box sx={{
                          width: 20,
                          height: 20,
                          borderRadius: '50%',
                          bgcolor: 'var(--game-warning)',
                          color: 'var(--game-background)',
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'center',
                          fontSize: 12,
                          fontWeight: 700,
                        }}>
                          {i + 1}
                        </Box>
                      </ListItemIcon>
                      <ListItemText
                        primary={rec}
                        primaryTypographyProps={{
                          variant: 'body2',
                          sx: { color: 'var(--game-text-primary)' },
                        }}
                      />
                    </ListItem>
                  ))}
                </List>
              {agentDiagnostics.recommendations.length > primaryRecommendations.length && (
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  {agentDiagnostics.recommendations.length - primaryRecommendations.length} more recommendation{agentDiagnostics.recommendations.length - primaryRecommendations.length === 1 ? '' : 's'} available in detailed diagnostics.
                </Typography>
              )}
              </Stack>
            </GameCard>
          </Grid>
        )}

        {/* COMPONENT TABS */}
        <Grid item xs={12} component={motion.div} variants={staggerItemVariants}>
          <GameCard variant="default" sx={{ minWidth: 0, maxWidth: '100%', overflow: 'hidden' }}>
            <Box
              sx={{
                borderBottom: 1,
                borderColor: 'var(--game-border-subtle)',
                maxWidth: '100%',
                overflowX: 'auto',
                scrollbarWidth: 'thin',
              }}
            >
              <Tabs
                value={activeTab}
                onChange={(_, val) => setActiveTab(val)}
                variant="scrollable"
                scrollButtons="auto"
                allowScrollButtonsMobile
                sx={{
                  minWidth: 0,
                  '& .MuiTabs-scroller': {
                    overflowX: 'auto !important',
                  },
                  '& .MuiTab-root': {
                    color: 'var(--game-text-muted)',
                    textTransform: 'none',
                    fontFamily: 'var(--game-font-heading)',
                    fontWeight: 500,
                    minHeight: 48,
                    '&.Mui-selected': {
                      color: 'var(--game-primary)',
                    },
                  },
                  '& .MuiTabs-indicator': {
                    bgcolor: 'var(--game-primary)',
                  },
                }}
              >
                <Tab
                  value="agents"
                  label={
                    <Stack direction="row" alignItems="center" spacing={0.5}>
                      <SmartToyIcon sx={{ fontSize: 18 }} />
                      <span>Agents</span>
                      {componentIssues.agents > 0 && (
                        <GameChip label={componentIssues.agents} size="small" sx={{ height: 18, fontSize: 11, bgcolor: 'rgba(255, 170, 0, 0.2)', color: 'var(--game-warning)' }} />
                      )}
                    </Stack>
                  }
                />
                <Tab
                  value="tasks"
                  label={
                    <Stack direction="row" alignItems="center" spacing={0.5}>
                      <ScheduleIcon sx={{ fontSize: 18 }} />
                      <span>Tasks</span>
                      {componentIssues.tasks > 0 && (
                        <GameChip label={componentIssues.tasks} size="small" sx={{ height: 18, fontSize: 11, bgcolor: 'rgba(255, 170, 0, 0.2)', color: 'var(--game-warning)' }} />
                      )}
                    </Stack>
                  }
                />
                <Tab
                  value="workflows"
                  label={
                    <Stack direction="row" alignItems="center" spacing={0.5}>
                      <WorkIcon sx={{ fontSize: 18 }} />
                      <span>Workflows</span>
                      {componentIssues.workflows > 0 && (
                        <GameChip label={componentIssues.workflows} size="small" sx={{ height: 18, fontSize: 11, bgcolor: 'rgba(255, 170, 0, 0.2)', color: 'var(--game-warning)' }} />
                      )}
                    </Stack>
                  }
                />
                <Tab
                  value="content"
                  label={
                    <Stack direction="row" alignItems="center" spacing={0.5}>
                      <DescriptionIcon sx={{ fontSize: 18 }} />
                      <span>Content</span>
                      {componentIssues.content > 0 && (
                        <GameChip label={componentIssues.content} size="small" sx={{ height: 18, fontSize: 11, bgcolor: 'rgba(255, 170, 0, 0.2)', color: 'var(--game-warning)' }} />
                      )}
                    </Stack>
                  }
                />
                <Tab
                  value="mcp"
                  label={
                    <Stack direction="row" alignItems="center" spacing={0.5}>
                      <ExtensionIcon sx={{ fontSize: 18 }} />
                      <span>MCP</span>
                      {componentIssues.mcp > 0 && (
                        <GameChip label={componentIssues.mcp} size="small" sx={{ height: 18, fontSize: 11, bgcolor: 'rgba(255, 51, 102, 0.2)', color: 'var(--game-danger)' }} />
                      )}
                    </Stack>
                  }
                />
                <Tab
                  value="degradation"
                  label={
                    <Stack direction="row" alignItems="center" spacing={0.5}>
                      <PauseCircleIcon sx={{ fontSize: 18 }} />
                      <span>Degradation</span>
                      {componentIssues.degradation > 0 && (
                        <GameChip label={componentIssues.degradation} size="small" sx={{ height: 18, fontSize: 11, bgcolor: 'rgba(255, 51, 102, 0.2)', color: 'var(--game-danger)' }} />
                      )}
                    </Stack>
                  }
                />
                {diagnostics.federation && (
                  <Tab
                    value="federation"
                    label={
                      <Stack direction="row" alignItems="center" spacing={0.5}>
                        <PublicIcon sx={{ fontSize: 18 }} />
                        <span>Federation</span>
                        {componentIssues.federation > 0 && (
                          <GameChip label={componentIssues.federation} size="small" sx={{ height: 18, fontSize: 11, bgcolor: 'rgba(255, 170, 0, 0.2)', color: 'var(--game-warning)' }} />
                        )}
                      </Stack>
                    }
                  />
                )}
              </Tabs>
            </Box>

            {/* AGENTS TAB */}
            {activeTab === 'agents' && (
              <Box sx={{ p: { xs: 2, sm: 3 }, minWidth: 0 }}>
                <Stack direction="row" alignItems="center" justifyContent="space-between" flexWrap="wrap" gap={2} mb={2}>
                  <Stack direction="row" alignItems="center" spacing={1}>
                    <Typography
                      variant="h6"
                      sx={{
                        fontFamily: 'var(--game-font-heading)',
                        fontWeight: 600,
                        color: 'var(--game-text-primary)',
                      }}
                    >
                      Agent Configuration
                    </Typography>
                    <GameChip
                      size="small"
                      label={`${issueStats.agentsOk}/${issueStats.totalAgents} OK`}
                      sx={{
                        bgcolor: issueStats.agentsWithIssues === 0 ? 'rgba(0, 255, 136, 0.1)' : 'rgba(255, 170, 0, 0.1)',
                        color: issueStats.agentsWithIssues === 0 ? 'var(--game-success)' : 'var(--game-warning)',
                    }}
                  />
                </Stack>

                <ToggleButtonGroup
                  value={agentFilter}
                  exclusive
                  onChange={(_, val) => val && setAgentFilter(val)}
                  size="small"
                  sx={{
                    '& .MuiToggleButton-root': {
                      color: 'var(--game-text-muted)',
                      borderColor: 'var(--game-border-subtle)',
                      '&.Mui-selected': {
                        bgcolor: 'var(--game-primary)',
                        color: 'var(--game-background)',
                        '&:hover': {
                          bgcolor: 'var(--game-primary)',
                        },
                      },
                    },
                  }}
                >
                  <ToggleButton value="issues">
                    <FilterListIcon sx={{ fontSize: 16, mr: 0.5 }} />
                    Issues ({issueStats.agentsWithIssues})
                  </ToggleButton>
                  <ToggleButton value="all">All</ToggleButton>
                  <ToggleButton value="ok">OK</ToggleButton>
                </ToggleButtonGroup>
              </Stack>

              {agentDiagnostics.system_ecosystems.map((ecosystem) => {
                const filteredAgents = getFilteredAgents(ecosystem.agents)
                const isExpanded = expandedEcosystems[ecosystem.id] ?? (agentFilter === 'issues')
                const displayAgents = isExpanded ? filteredAgents : filteredAgents.slice(0, 6)
                const hasMore = filteredAgents.length > 6
                const ecosystemIssues = ecosystem.agents.filter(a => a.status !== 'ok').length

                // Skip ecosystems with no matching agents
                if (filteredAgents.length === 0) return null

                return (
                  <Box key={ecosystem.id} sx={{ mb: 3 }}>
                    <Stack direction="row" alignItems="center" spacing={1} mb={1.5}>
                      <Typography
                        variant="subtitle1"
                        sx={{
                          fontFamily: 'var(--game-font-heading)',
                          color: 'var(--game-text-primary)',
                          fontWeight: 600,
                        }}
                      >
                        {ecosystem.name}
                      </Typography>
                      <GameChip
                        label={ecosystem.is_active ? 'Active' : 'Inactive'}
                        size="small"
                        sx={{
                          bgcolor: ecosystem.is_active ? 'rgba(0, 255, 136, 0.1)' : 'rgba(255, 51, 102, 0.1)',
                          color: ecosystem.is_active ? 'var(--game-success)' : 'var(--game-danger)',
                          fontSize: '0.7rem',
                          height: 20,
                        }}
                      />
                      {ecosystemIssues > 0 && (
                        <GameChip
                          label={`${ecosystemIssues} issues`}
                          size="small"
                          sx={{
                            bgcolor: 'rgba(255, 170, 0, 0.1)',
                            color: 'var(--game-warning)',
                            fontSize: '0.7rem',
                            height: 20,
                          }}
                        />
                      )}
                    </Stack>

                    <Grid container spacing={1.5} sx={{ minWidth: 0 }}>
                      {displayAgents.map((agent) => (
                        <Grid item xs={12} sm={6} md={4} lg={3} key={agent.id}>
                          <Box
                            sx={{
                              p: 1.5,
                              borderRadius: 1,
                              bgcolor: 'var(--game-surface-dark)',
                              border: '1px solid',
                              borderColor: agent.status === 'ok'
                                ? 'var(--game-border-subtle)'
                                : agent.status === 'warning'
                                  ? 'var(--game-warning)'
                                  : 'var(--game-danger)',
                              transition: 'border-color 0.2s',
                            }}
                          >
                            <Stack direction="row" alignItems="center" spacing={1} mb={0.5}>
                              {getStatusIcon(agent.status, 16)}
                              <Typography
                                variant="body2"
                                sx={{
                                  fontWeight: 600,
                                  color: 'var(--game-text-primary)',
                                  overflow: 'hidden',
                                  textOverflow: 'ellipsis',
                                  whiteSpace: 'nowrap',
                                  flex: 1,
                                }}
                              >
                                {agent.name}
                              </Typography>
                            </Stack>
                            <Typography
                              variant="caption"
                              sx={{
                                color: 'var(--game-text-muted)',
                                display: 'block',
                                overflowWrap: 'anywhere',
                              }}
                            >
                              {agent.provider || '—'} / {agent.model || '—'}
                            </Typography>
                            {agent.issues.length > 0 && (
                              <Typography
                                variant="caption"
                                sx={{
                                  color: 'var(--game-warning)',
                                  display: 'block',
                                  mt: 0.5,
                                  lineHeight: 1.3,
                                }}
                              >
                                {agent.issues[0]}
                              </Typography>
                            )}
                          </Box>
                        </Grid>
                      ))}
                    </Grid>

                    {hasMore && (
                      <Button
                        size="small"
                        onClick={() => toggleEcosystemExpand(ecosystem.id)}
                        endIcon={<ExpandMoreIcon sx={{ transform: isExpanded ? 'rotate(180deg)' : 'none', transition: 'transform 0.2s' }} />}
                        sx={{
                          mt: 1,
                          color: 'var(--game-primary)',
                          '&:hover': { bgcolor: 'rgba(0, 212, 255, 0.1)' }
                        }}
                      >
                        {isExpanded ? 'Show Less' : `Show All ${filteredAgents.length}`}
                      </Button>
                    )}
                  </Box>
                )
              })}

              {/* Empty state for filtered view */}
              {agentFilter === 'issues' && issueStats.agentsWithIssues === 0 && (
                <Box sx={{ textAlign: 'center', py: 4 }}>
                  <CheckCircleIcon sx={{ fontSize: 40, color: 'var(--game-success)', mb: 1 }} />
                  <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)' }}>
                    No agent configuration issues found
                  </Typography>
                </Box>
              )}
              </Box>
            )}

            {/* TASKS TAB */}
            {activeTab === 'tasks' && (
              <Box sx={{ p: 3 }}>
                <Stack direction="row" alignItems="center" spacing={1} mb={2}>
                  <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, color: 'var(--game-text-primary)' }}>
                    Scheduled Tasks
                  </Typography>
                  <GameChip
                    size="small"
                    label={`${diagnostics.tasks?.ok || 0}/${diagnostics.tasks?.total || 0} OK`}
                    sx={{
                      bgcolor: !hasTaskIssues ? 'rgba(0, 255, 136, 0.1)' : 'rgba(255, 170, 0, 0.1)',
                      color: !hasTaskIssues ? 'var(--game-success)' : 'var(--game-warning)',
                    }}
                  />
                </Stack>

                {diagnostics.tasks && (
                  <>
                    {/* Summary stats */}
                    <Grid container spacing={2} sx={{ mb: 2 }}>
                      {diagnostics.tasks.failed_24h > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 51, 102, 0.1)', border: '1px solid var(--game-danger)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-danger)', fontWeight: 700 }}>{diagnostics.tasks.failed_24h}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Failed (24h)</Typography>
                          </Box>
                        </Grid>
                      )}
                      {diagnostics.tasks.failed_1h > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 170, 0, 0.1)', border: '1px solid var(--game-warning)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-warning)', fontWeight: 700 }}>{diagnostics.tasks.failed_1h}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Failed (1h)</Typography>
                          </Box>
                        </Grid>
                      )}
                      {diagnostics.tasks.stale_24h > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 170, 0, 0.1)', border: '1px solid var(--game-warning)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-warning)', fontWeight: 700 }}>{diagnostics.tasks.stale_24h}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Stale (24h)</Typography>
                          </Box>
                        </Grid>
                      )}
                    </Grid>

                    {/* Task breakdown */}
                    {diagnostics.tasks.breakdown.length > 0 && (
                      <Box>
                        <Typography variant="subtitle2" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>Task Details</Typography>
                        <Grid container spacing={1.5}>
                          {diagnostics.tasks.breakdown.map((task, i) => (
                            <Grid item xs={12} sm={6} md={4} key={i}>
                              <Box sx={{
                                p: 1.5,
                                borderRadius: 1,
                                bgcolor: 'var(--game-surface-dark)',
                                border: '1px solid',
                                borderColor: task.status === 'ok' ? 'var(--game-border-subtle)' : task.status === 'failed' ? 'var(--game-danger)' : 'var(--game-warning)',
                              }}>
                                <Stack direction="row" alignItems="center" spacing={1} mb={0.5}>
                                  {getStatusIcon(task.status === 'ok' ? 'ok' : task.status === 'failed' ? 'error' : 'warning', 16)}
                                  <Typography variant="body2" sx={{ fontWeight: 600, color: 'var(--game-text-primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }}>
                                    {task.task_name}
                                  </Typography>
                                </Stack>
                                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', display: 'block' }}>
                                  Last: {task.last_run ? new Date(task.last_run).toLocaleString() : 'Never'}
                                </Typography>
                                {task.last_error && (
                                  <Typography variant="caption" sx={{ color: 'var(--game-warning)', display: 'block', mt: 0.5, lineHeight: 1.3 }}>
                                    {task.last_error.length > 80 ? task.last_error.slice(0, 80) + '...' : task.last_error}
                                  </Typography>
                                )}
                              </Box>
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* Empty state */}
                    {!hasTaskIssues && diagnostics.tasks.breakdown.length === 0 && (
                      <Box sx={{ textAlign: 'center', py: 4 }}>
                        <CheckCircleIcon sx={{ fontSize: 40, color: 'var(--game-success)', mb: 1 }} />
                        <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)' }}>
                          All scheduled tasks running normally
                        </Typography>
                      </Box>
                    )}
                  </>
                )}
              </Box>
            )}

            {/* WORKFLOWS TAB */}
            {activeTab === 'workflows' && (
              <Box sx={{ p: 3 }}>
                <Stack direction="row" alignItems="center" spacing={1} mb={2}>
                  <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, color: 'var(--game-text-primary)' }}>
                    Workflow Executions
                  </Typography>
                  <GameChip
                    size="small"
                    label={`${diagnostics.workflows?.failed_24h || 0} failed / ${diagnostics.workflows?.total_24h || 0} today`}
                    sx={{
                      bgcolor: !hasWorkflowIssues ? 'rgba(0, 255, 136, 0.1)' : 'rgba(255, 170, 0, 0.1)',
                      color: !hasWorkflowIssues ? 'var(--game-success)' : 'var(--game-warning)',
                    }}
                  />
                </Stack>

                {diagnostics.workflows && (
                  <>
                    {/* Summary stats */}
                    <Grid container spacing={2} sx={{ mb: 2 }}>
                      {diagnostics.workflows.failed_24h > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 51, 102, 0.1)', border: '1px solid var(--game-danger)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-danger)', fontWeight: 700 }}>{diagnostics.workflows.failed_24h}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Failed (24h)</Typography>
                          </Box>
                        </Grid>
                      )}
                      {diagnostics.workflows.stuck > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 170, 0, 0.1)', border: '1px solid var(--game-warning)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-warning)', fontWeight: 700 }}>{diagnostics.workflows.stuck}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Stuck</Typography>
                          </Box>
                        </Grid>
                      )}
                    </Grid>

                    {/* Workflow breakdown */}
                    {diagnostics.workflows.breakdown.length > 0 && (
                      <Box>
                        <Typography variant="subtitle2" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>Recent Failures</Typography>
                        <Grid container spacing={1.5}>
                          {diagnostics.workflows.breakdown.map((wf) => (
                            <Grid item xs={12} sm={6} md={4} key={wf.workflow_id}>
                              <Box sx={{
                                p: 1.5,
                                borderRadius: 1,
                                bgcolor: 'var(--game-surface-dark)',
                                border: '1px solid var(--game-danger)',
                              }}>
                                <Stack direction="row" alignItems="center" spacing={1} mb={0.5}>
                                  <ErrorIcon sx={{ fontSize: 16, color: 'var(--game-danger)' }} />
                                  <Typography variant="body2" sx={{ fontWeight: 600, color: 'var(--game-text-primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }}>
                                    {wf.name}
                                  </Typography>
                                  <GameChip label={`${wf.failed_count}x`} size="small" sx={{ height: 18, fontSize: 11, bgcolor: 'rgba(255, 51, 102, 0.2)', color: 'var(--game-danger)' }} />
                                </Stack>
                                {wf.last_error && (
                                  <Typography variant="caption" sx={{ color: 'var(--game-warning)', display: 'block', mt: 0.5, lineHeight: 1.3 }}>
                                    {wf.last_error.length > 80 ? wf.last_error.slice(0, 80) + '...' : wf.last_error}
                                  </Typography>
                                )}
                              </Box>
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* Empty state */}
                    {!hasWorkflowIssues && (
                      <Box sx={{ textAlign: 'center', py: 4 }}>
                        <CheckCircleIcon sx={{ fontSize: 40, color: 'var(--game-success)', mb: 1 }} />
                        <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)' }}>
                          All workflows executing normally
                        </Typography>
                      </Box>
                    )}
                  </>
                )}
              </Box>
            )}

            {/* CONTENT TAB */}
            {activeTab === 'content' && (
              <Box sx={{ p: 3 }}>
                <Stack direction="row" alignItems="center" spacing={1} mb={2}>
                  <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, color: 'var(--game-text-primary)' }}>
                    Content & RAG
                  </Typography>
                  <GameChip
                    size="small"
                    label={`${diagnostics.content?.total_docs || 0} docs`}
                    sx={{
                      bgcolor: !hasContentIssues ? 'rgba(0, 255, 136, 0.1)' : 'rgba(255, 170, 0, 0.1)',
                      color: !hasContentIssues ? 'var(--game-success)' : 'var(--game-warning)',
                    }}
                  />
                </Stack>

                {diagnostics.content && (
                  <>
                    {/* Summary stats */}
                    <Grid container spacing={2} sx={{ mb: 2 }}>
                      {diagnostics.content.failed > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 51, 102, 0.1)', border: '1px solid var(--game-danger)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-danger)', fontWeight: 700 }}>{diagnostics.content.failed}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Failed</Typography>
                          </Box>
                        </Grid>
                      )}
                      {diagnostics.content.stuck_count > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 170, 0, 0.1)', border: '1px solid var(--game-warning)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-warning)', fontWeight: 700 }}>{diagnostics.content.stuck_count}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Stuck</Typography>
                          </Box>
                        </Grid>
                      )}
                      {diagnostics.content.pending > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'var(--game-surface-dark)', border: '1px solid var(--game-border-subtle)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-text-primary)', fontWeight: 700 }}>{diagnostics.content.pending}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Pending</Typography>
                          </Box>
                        </Grid>
                      )}
                      {diagnostics.content.processing > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'var(--game-surface-dark)', border: '1px solid var(--game-primary)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-primary)', fontWeight: 700 }}>{diagnostics.content.processing}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Processing</Typography>
                          </Box>
                        </Grid>
                      )}
                    </Grid>

                    {/* Sample failures */}
                    {diagnostics.content.sample_failures.length > 0 && (
                      <Box>
                        <Typography variant="subtitle2" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>Failed Documents</Typography>
                        <List dense disablePadding>
                          {diagnostics.content.sample_failures.map((doc) => (
                            <ListItem key={doc.id} sx={{ py: 0.5, px: 0 }}>
                              <ListItemIcon sx={{ minWidth: 32 }}>
                                <ErrorIcon sx={{ fontSize: 16, color: 'var(--game-danger)' }} />
                              </ListItemIcon>
                              <ListItemText
                                primary={doc.title || `Document #${doc.id}`}
                                secondary={doc.error}
                                primaryTypographyProps={{ variant: 'body2', sx: { color: 'var(--game-text-primary)' } }}
                                secondaryTypographyProps={{ variant: 'caption', sx: { color: 'var(--game-warning)' } }}
                              />
                            </ListItem>
                          ))}
                        </List>
                      </Box>
                    )}

                    {/* Empty state */}
                    {!hasContentIssues && (
                      <Box sx={{ textAlign: 'center', py: 4 }}>
                        <CheckCircleIcon sx={{ fontSize: 40, color: 'var(--game-success)', mb: 1 }} />
                        <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)' }}>
                          All content processing normally
                        </Typography>
                      </Box>
                    )}
                  </>
                )}
              </Box>
            )}

            {/* MCP TAB */}
            {activeTab === 'mcp' && (
              <Box sx={{ p: 3 }}>
                <Stack direction="row" alignItems="center" spacing={1} mb={2}>
                  <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, color: 'var(--game-text-primary)' }}>
                    MCP Servers
                  </Typography>
                  <GameChip
                    size="small"
                    label={`${diagnostics.mcp?.ok || 0}/${diagnostics.mcp?.total_instances || 0} OK`}
                    sx={{
                      bgcolor: !hasMCPIssues ? 'rgba(0, 255, 136, 0.1)' : 'rgba(255, 51, 102, 0.1)',
                      color: !hasMCPIssues ? 'var(--game-success)' : 'var(--game-danger)',
                    }}
                  />
                </Stack>

                {diagnostics.mcp && (
                  <>
                    {/* Summary stats */}
                    <Grid container spacing={2} sx={{ mb: 2 }}>
                      {diagnostics.mcp.unreachable > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 51, 102, 0.1)', border: '1px solid var(--game-danger)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-danger)', fontWeight: 700 }}>{diagnostics.mcp.unreachable}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Unreachable</Typography>
                          </Box>
                        </Grid>
                      )}
                      {diagnostics.mcp.no_tools > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 170, 0, 0.1)', border: '1px solid var(--game-warning)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-warning)', fontWeight: 700 }}>{diagnostics.mcp.no_tools}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>No Tools</Typography>
                          </Box>
                        </Grid>
                      )}
                    </Grid>

                    {/* MCP breakdown */}
                    {diagnostics.mcp.breakdown.length > 0 && (
                      <Box>
                        <Typography variant="subtitle2" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>Server Instances</Typography>
                        <Grid container spacing={1.5}>
                          {diagnostics.mcp.breakdown.map((mcp) => (
                            <Grid item xs={12} sm={6} md={4} key={mcp.instance_id}>
                              <Box sx={{
                                p: 1.5,
                                borderRadius: 1,
                                bgcolor: 'var(--game-surface-dark)',
                                border: '1px solid',
                                borderColor: mcp.status === 'healthy' ? 'var(--game-border-subtle)' : mcp.status === 'unreachable' ? 'var(--game-danger)' : 'var(--game-warning)',
                              }}>
                                <Stack direction="row" alignItems="center" spacing={1} mb={0.5}>
                                  {getStatusIcon(mcp.status === 'healthy' ? 'ok' : mcp.status === 'unreachable' ? 'error' : 'warning', 16)}
                                  <Typography variant="body2" sx={{ fontWeight: 600, color: 'var(--game-text-primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }}>
                                    {mcp.name}
                                  </Typography>
                                  <GameChip label={`${mcp.tool_count} tools`} size="small" sx={{ height: 18, fontSize: 11, bgcolor: 'var(--game-surface)', color: 'var(--game-text-muted)' }} />
                                </Stack>
                                {mcp.ecosystem_name && (
                                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', display: 'block' }}>
                                    {mcp.ecosystem_name}
                                  </Typography>
                                )}
                                {mcp.last_error && (
                                  <Typography variant="caption" sx={{ color: 'var(--game-warning)', display: 'block', mt: 0.5, lineHeight: 1.3 }}>
                                    {mcp.last_error.length > 80 ? mcp.last_error.slice(0, 80) + '...' : mcp.last_error}
                                  </Typography>
                                )}
                              </Box>
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* Empty state */}
                    {!hasMCPIssues && diagnostics.mcp.breakdown.length === 0 && (
                      <Box sx={{ textAlign: 'center', py: 4 }}>
                        <CheckCircleIcon sx={{ fontSize: 40, color: 'var(--game-success)', mb: 1 }} />
                        <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)' }}>
                          All MCP servers healthy
                        </Typography>
                      </Box>
                    )}
                  </>
                )}
              </Box>
            )}

            {/* DEGRADATION TAB */}
            {activeTab === 'degradation' && (
              <Box sx={{ p: 3 }}>
                <Stack direction="row" alignItems="center" spacing={1} mb={2}>
                  <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, color: 'var(--game-text-primary)' }}>
                    Degradation States
                  </Typography>
                  {hasDegradationIssues && (
                    <GameChip
                      size="small"
                      label={`${diagnostics.degradation?.total_disabled || 0} disabled / ${diagnostics.degradation?.total_degraded || 0} degraded`}
                      sx={{ bgcolor: 'rgba(255, 51, 102, 0.1)', color: 'var(--game-danger)' }}
                    />
                  )}
                </Stack>

                {diagnostics.degradation && (
                  <>
                    {/* Summary stats */}
                    <Grid container spacing={2} sx={{ mb: 2 }}>
                      {diagnostics.degradation.total_disabled > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 51, 102, 0.1)', border: '1px solid var(--game-danger)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-danger)', fontWeight: 700 }}>{diagnostics.degradation.total_disabled}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Disabled</Typography>
                          </Box>
                        </Grid>
                      )}
                      {diagnostics.degradation.total_degraded > 0 && (
                        <Grid item xs={6} sm={3}>
                          <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 170, 0, 0.1)', border: '1px solid var(--game-warning)' }}>
                            <Typography variant="h4" sx={{ color: 'var(--game-warning)', fontWeight: 700 }}>{diagnostics.degradation.total_degraded}</Typography>
                            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Degraded</Typography>
                          </Box>
                        </Grid>
                      )}
                    </Grid>

                    {/* Degradation breakdown */}
                    {diagnostics.degradation.by_scope.length > 0 && (
                      <Box>
                        <Typography variant="subtitle2" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>Affected Entities</Typography>
                        <Grid container spacing={1.5}>
                          {diagnostics.degradation.by_scope.map((item, i) => (
                            <Grid item xs={12} sm={6} md={4} key={i}>
                              <Box sx={{
                                p: 1.5,
                                borderRadius: 1,
                                bgcolor: 'var(--game-surface-dark)',
                                border: '1px solid',
                                borderColor: item.status === 'disabled' ? 'var(--game-danger)' : 'var(--game-warning)',
                              }}>
                                <Stack direction="row" alignItems="center" spacing={1} mb={0.5}>
                                  {item.status === 'disabled' ? (
                                    <ErrorIcon sx={{ fontSize: 16, color: 'var(--game-danger)' }} />
                                  ) : (
                                    <WarningIcon sx={{ fontSize: 16, color: 'var(--game-warning)' }} />
                                  )}
                                  <Typography variant="body2" sx={{ fontWeight: 600, color: 'var(--game-text-primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: 1 }}>
                                    {item.name || `${item.scope} #${item.entity_id}`}
                                  </Typography>
                                  <GameChip
                                    label={item.status}
                                    size="small"
                                    sx={{
                                      height: 18,
                                      fontSize: 11,
                                      bgcolor: item.status === 'disabled' ? 'rgba(255, 51, 102, 0.2)' : 'rgba(255, 170, 0, 0.2)',
                                      color: item.status === 'disabled' ? 'var(--game-danger)' : 'var(--game-warning)',
                                    }}
                                  />
                                </Stack>
                                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', display: 'block' }}>
                                  {item.scope} • Triggered by: {item.triggered_by || 'unknown'}
                                </Typography>
                                {item.reason && (
                                  <Typography variant="caption" sx={{ color: 'var(--game-warning)', display: 'block', mt: 0.5, lineHeight: 1.3 }}>
                                    {item.reason.length > 100 ? item.reason.slice(0, 100) + '...' : item.reason}
                                  </Typography>
                                )}
                              </Box>
                            </Grid>
                          ))}
                        </Grid>
                      </Box>
                    )}

                    {/* Empty state */}
                    {!hasDegradationIssues && (
                      <Box sx={{ textAlign: 'center', py: 4 }}>
                        <CheckCircleIcon sx={{ fontSize: 40, color: 'var(--game-success)', mb: 1 }} />
                        <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)' }}>
                          No entities in degraded or disabled state
                        </Typography>
                      </Box>
                    )}
                  </>
                )}
              </Box>
            )}

            {/* FEDERATION TAB */}
            {activeTab === 'federation' && diagnostics.federation && (
              <Box sx={{ p: 3 }}>
                <Stack direction="row" alignItems="center" spacing={1} mb={2}>
                  <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 600, color: 'var(--game-text-primary)' }}>
                    Federation
                  </Typography>
                  {diagnostics.federation.kill_switch_active && (
                    <GameChip label="DISABLED" size="small" sx={{ bgcolor: 'rgba(255, 51, 102, 0.2)', color: 'var(--game-danger)' }} />
                  )}
                  {diagnostics.federation.maintenance_mode && (
                    <GameChip label="MAINTENANCE" size="small" sx={{ bgcolor: 'rgba(255, 170, 0, 0.2)', color: 'var(--game-warning)' }} />
                  )}
                </Stack>

                <Grid container spacing={2}>
                  {/* Peer Issues */}
                  {diagnostics.federation.peer_summary.unreachable > 0 && (
                    <Grid item xs={12} md={4}>
                      <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 51, 102, 0.1)', border: '1px solid var(--game-danger)' }}>
                        <Typography variant="h4" sx={{ color: 'var(--game-danger)', fontWeight: 700 }}>
                          {diagnostics.federation.peer_summary.unreachable}
                        </Typography>
                        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                          Unreachable Peers
                        </Typography>
                        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                          of {diagnostics.federation.peer_summary.total} total
                        </Typography>
                      </Box>
                    </Grid>
                  )}

                  {/* A2A Failures */}
                  {diagnostics.federation.a2a.tasks_failed_today > 0 && (
                    <Grid item xs={12} md={4}>
                      <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 170, 0, 0.1)', border: '1px solid var(--game-warning)' }}>
                        <Typography variant="h4" sx={{ color: 'var(--game-warning)', fontWeight: 700 }}>
                          {diagnostics.federation.a2a.tasks_failed_today}
                        </Typography>
                        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                          Failed A2A Tasks Today
                        </Typography>
                        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                          {diagnostics.federation.a2a.tasks_today} total today
                        </Typography>
                      </Box>
                    </Grid>
                  )}

                  {/* Abuse Reports */}
                  {diagnostics.federation.abuse_reports.open > 0 && (
                    <Grid item xs={12} md={4}>
                      <Box sx={{ p: 2, borderRadius: 1, bgcolor: 'rgba(255, 170, 0, 0.1)', border: '1px solid var(--game-warning)' }}>
                        <Typography variant="h4" sx={{ color: 'var(--game-warning)', fontWeight: 700 }}>
                          {diagnostics.federation.abuse_reports.open}
                        </Typography>
                        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                          Open Abuse Reports
                        </Typography>
                        {diagnostics.federation.abuse_reports.investigating > 0 && (
                          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                            {diagnostics.federation.abuse_reports.investigating} under investigation
                          </Typography>
                        )}
                      </Box>
                    </Grid>
                  )}

                  {/* Healthy state summary */}
                  {!hasFederationIssues && diagnostics.federation.peer_summary.total > 0 && (
                    <Grid item xs={12}>
                      <Stack direction="row" spacing={3} alignItems="center" flexWrap="wrap">
                        <Stack direction="row" spacing={1} alignItems="center">
                          <CheckCircleIcon sx={{ color: 'var(--game-success)', fontSize: 18 }} />
                          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                            {diagnostics.federation.peer_summary.reachable} peers reachable
                          </Typography>
                        </Stack>
                        <Divider orientation="vertical" flexItem sx={{ borderColor: 'var(--game-border-subtle)' }} />
                        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                          A2A: {diagnostics.federation.a2a.enabled ? `${diagnostics.federation.a2a.tasks_today} tasks today` : 'Disabled'}
                        </Typography>
                        <Divider orientation="vertical" flexItem sx={{ borderColor: 'var(--game-border-subtle)' }} />
                        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                          Trust: {Object.entries(diagnostics.federation.peer_summary.by_trust)
                            .filter(([, v]) => v > 0)
                            .map(([k, v]) => `${v} ${k}`)
                            .join(', ') || 'none'}
                        </Typography>
                      </Stack>
                    </Grid>
                  )}

                  {/* Empty federation state */}
                  {!hasFederationIssues && diagnostics.federation.peer_summary.total === 0 && (
                    <Grid item xs={12}>
                      <Box sx={{ textAlign: 'center', py: 4 }}>
                        <PublicIcon sx={{ fontSize: 40, color: 'var(--game-text-muted)', mb: 1 }} />
                        <Typography variant="body1" sx={{ color: 'var(--game-text-secondary)' }}>
                          No federated peers configured
                        </Typography>
                      </Box>
                    </Grid>
                  )}
                </Grid>
              </Box>
            )}
          </GameCard>
        </Grid>
      </Grid>
    </Container>
  )
}
