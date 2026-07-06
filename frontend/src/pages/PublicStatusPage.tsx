import React, { useEffect, useMemo, useState } from 'react'
import CheckIcon from '@mui/icons-material/CheckCircleOutline'
import CopyIcon from '@mui/icons-material/ContentCopy'
import DashboardIcon from '@mui/icons-material/Dashboard'
import ErrorIcon from '@mui/icons-material/ErrorOutline'
import FingerprintIcon from '@mui/icons-material/Fingerprint'
import FederationIcon from '@mui/icons-material/Hub'
import InsightsIcon from '@mui/icons-material/Insights'
import DiagnosticsIcon from '@mui/icons-material/LocalHospital'
import WarningIcon from '@mui/icons-material/WarningAmber'
import {
  Box,
  Button,
  Container,
  Divider,
  Snackbar,
  Stack,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { StatusBriefArtifactPanel } from '../components/artifacts/StatusBriefArtifact'
import { MetricGroupCard } from '../components/common/MetricGroupCard'
import { GameAlert, GameCard, GameChip, GameLearnMoreLink, GameTooltip, motion } from '../components/game'
import {
  PUBLIC_STATUS_DENSE_GAME_CARD_SIZE,
  publicStatusSignalCardInnerSx,
} from '../components/public/publicSurfaceTokens'
import { LoadingIndicator } from '../components/loading'
// import { AmbientMusicWidget } from '../components/music' // ambient music panel temporarily disabled
import PublicStatusNotices from '../components/notices/PublicStatusNotices'
import { useSession } from '../components/SessionManager'
// import { AmbientMusicProvider } from '../contexts/AmbientMusicContext' // ambient music panel temporarily disabled
import { useNotices } from '../hooks/useNotices'
import { navigateWithIntent } from '../utils/navigationLoading'
import { ABOUT_PROJECT_URL } from '../constants/aboutProject'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateApexPageMeta } from '../utils/seo'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import {
  getMetricGroupMeta,
  getMetricsForGroup,
  hasStructuredMetrics,
  structurePlatformStats,
  type PlatformMetrics,
} from '../types/platformMetrics'
import { buildStatusBriefArtifact } from '../utils/statusBriefArtifact'

type IntegrityStatus = 'pass' | 'warn' | 'fail' | string

interface FederationStatus {
  enabled: boolean
  kill_switch_active: boolean
  maintenance_mode: boolean
  maintenance_message?: string | null
  maintenance_ends_at?: string | null
  peer_count: number
  peers_by_trust: {
    trusted: number
    verified: number
    unknown: number
    blocked: number
  }
  a2a_enabled: boolean
  a2a_tasks_today: number
  adp_enabled: boolean
  adp_queries_hour: number
  inbound_invocations_today: number
  outbound_invocations_today: number
}

interface SnapshotProviderFamily {
  key: string
  label: string
  configured: number
  ready?: number
  extra_label?: string | null
  extra_value?: number | null
  names?: string[]
}

interface SnapshotProviderDetails {
  families?: SnapshotProviderFamily[]
}

interface DegradationCause {
  primary_cause?: string | null
  related_provider?: string | null
  provider_status?: string | null
}

interface DegradedEntity {
  id: number | null
  status: string
  reason?: string | null
  recovery_mode?: string | null
  recovery_tracking?: boolean
  recovery_stable_since?: string | null
  cause?: DegradationCause | null
}

interface ProviderIssue {
  provider: string
  model?: string | null
  state: 'open' | 'half_open' | string
  last_error_type?: string | null
  opened_at?: string | null
}

interface DegradationHealth {
  platform?: 'healthy' | 'degraded' | 'disabled' | string
  degraded_ecosystems?: DegradedEntity[]
  degraded_agents?: DegradedEntity[]
  scoped_degraded_ecosystems?: DegradedEntity[]
  scoped_degraded_agents?: DegradedEntity[]
  provider_issues?: ProviderIssue[]
  scoped_provider_issues?: ProviderIssue[]
  has_issues?: boolean
  admin_impacted?: boolean
  provider_budget_active?: boolean
  blocked_capabilities?: string[]
  recovery_summary?: {
    pending_count?: number
    blocked_reasons?: Record<string, number>
  }
  summary?: {
    active?: boolean
    display?: {
      title?: string
      message?: string
    }
    degradation?: {
      title?: string
      message?: string
    }
  }
  error?: string
}

interface IntegrityCheckClassification {
  scope_kind?: string
  impact?: string
  status_effect?: 'unhealthy' | 'degraded' | 'attention' | 'none' | string
  recovery_mode?: 'autonomous' | 'manual_recovery' | 'implementation_required' | 'evidence_required' | 'wait_for_window' | 'none' | string
}

interface IntegrityPublicStatusEffect {
  overall_effect?: 'unhealthy' | 'degraded' | 'attention' | 'none' | string
  counts?: {
    unhealthy?: number
    degraded?: number
    attention?: number
    none?: number
  }
}

interface PublicStatusResponse {
  meta: {
    generated_at: string
    cache_ttl_seconds: number
    public_base_url?: string | null
  }
  platform_status?: 'healthy' | 'degraded' | 'unhealthy'
  instance?: {
    instance_id?: string
    created_at?: string
    instance_card_url?: string
    public_key?: string
    key_version?: number
  }
  federation?: FederationStatus
  // Support both structured (new) and flat (old) formats
  public_stats?: PlatformMetrics | Record<string, number>
  health?: DegradationHealth
  checks?: {
    database?: {
      healthy: boolean
      summary?: string
      checks?: {
        connectivity?: { connected: boolean; message?: string }
        migrations?: { status?: string; message?: string; pending_migrations_count?: number }
      }
    }
    dashboard_snapshot?: {
      snapshot_at?: string | null
      generation_time_ms?: number | null
      meta?: unknown
      counts?: unknown
      provider_details?: SnapshotProviderDetails | null
      integrity_summary?: unknown
    } | null
    integrity?: {
      status?: IntegrityStatus
      created_at?: string | null
      summary?: { total_checks?: number; counts?: { pass?: number; warn?: number; fail?: number } }
      public_status_effect?: IntegrityPublicStatusEffect
      checks?: Array<{
        check_key?: string
        status?: IntegrityStatus
        message?: string
        recommendations?: string[]
        classification?: IntegrityCheckClassification
      }>
    } | null
  }
}

function minutesAgo(iso?: string | null): number | null {
  if (!iso) return null
  const t = Date.parse(iso)
  if (!Number.isFinite(t)) return null
  return Math.max(0, Math.round((Date.now() - t) / 60000))
}

function StatusChip(props: { status: 'ok' | 'warn' | 'fail'; label: string }) {
  const { status, label } = props
  const cfg =
    status === 'ok'
      ? { borderColor: 'var(--game-success)', color: 'var(--game-success)', icon: <CheckIcon sx={{ color: 'var(--game-success)' }} /> }
      : status === 'warn'
        ? { borderColor: 'var(--game-warning)', color: 'var(--game-warning)', icon: <WarningIcon sx={{ color: 'var(--game-warning)' }} /> }
        : { borderColor: 'var(--game-error)', color: 'var(--game-error)', icon: <ErrorIcon sx={{ color: 'var(--game-error)' }} /> }

  return (
    <GameChip
      variant="outlined"
      icon={cfg.icon}
      label={label}
      sx={{
        borderColor: cfg.borderColor,
        color: cfg.color,
      }}
    />
  )
}

function titleCaseStatus(status?: string | null): string {
  if (!status) return 'Unknown'
  return status.charAt(0).toUpperCase() + status.slice(1)
}

export default function PublicStatusPage() {
  const { user } = useSession()
  const navigate = useNavigate()
  const [copySuccess, setCopySuccess] = useState(false)

  const statusMeta = useMemo(() => generateApexPageMeta('status'), [])
  usePublicPageSeo(statusMeta)
  const { notices: platformNotices, capabilitySummary } = useNotices({
    ecosystemId: null,
    refetchInterval: 60_000,
  })

  const { data, isLoading, error } = useQuery({
    queryKey: ['public-status'],
    queryFn: async () => {
      const res = await api.get<PublicStatusResponse>('/api/public/status', {
        headers: {
          'Cache-Control': 'no-cache',
        },
      })
      return res.data
    },
    staleTime: 30_000,
    gcTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  })
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading)

  const dbHealthy = Boolean(data?.checks?.database?.healthy)
  const migrationStatus = (data?.checks?.database?.checks?.migrations?.status || '').toLowerCase()
  const dbStatus: 'ok' | 'warn' | 'fail' = dbHealthy
    ? 'ok'
    : migrationStatus.includes('pending') || migrationStatus.includes('uninitialized')
      ? 'warn'
      : 'fail'

  const snapshotMins = minutesAgo(data?.checks?.dashboard_snapshot?.snapshot_at || null)
  const snapshotStatus: 'ok' | 'warn' | 'fail' =
    snapshotMins === null ? 'warn' : snapshotMins <= 20 ? 'ok' : snapshotMins <= 120 ? 'warn' : 'fail'

  const integrityStatusRaw = (data?.checks?.integrity?.status || '').toLowerCase()
  const integrityStatus: 'ok' | 'warn' | 'fail' =
    integrityStatusRaw === 'pass' ? 'ok' : integrityStatusRaw === 'warn' ? 'warn' : integrityStatusRaw === 'fail' ? 'fail' : 'warn'
  const integrityPublicEffect = data?.checks?.integrity?.public_status_effect
  const integrityEffectRaw = (integrityPublicEffect?.overall_effect || 'none').toLowerCase()
  const integrityHasPublicAttention = ['unhealthy', 'degraded', 'attention'].includes(integrityEffectRaw)

  const statusBriefArtifact = useMemo(() => {
    const criticalNoticeCount = platformNotices.filter((notice) => notice.severity === 'critical' || notice.severity === 'error').length
    const briefStatus: 'ok' | 'warn' | 'fail' =
      data?.platform_status === 'unhealthy'
        ? 'fail'
        : capabilitySummary?.impact_level === 'hard' || criticalNoticeCount > 0
          ? 'fail'
          : data?.platform_status === 'degraded' || capabilitySummary?.active || platformNotices.length > 0 || integrityHasPublicAttention
            ? 'warn'
            : 'ok'

    const summary = capabilitySummary?.active
      ? capabilitySummary.degradation?.message || capabilitySummary.display.message
      : platformNotices.length > 0
        ? platformNotices.length === 1
          ? '1 active public notice.'
          : `${platformNotices.length} active public notices.`
        : 'No active platform notices or capability degradations.'

    return buildStatusBriefArtifact({
      artifactId: 'platform-status-brief',
      title: 'Operational snapshot',
      scope: 'platform',
      scopeLabel: 'Platform',
      status: briefStatus,
      summary,
      generatedAt: data?.meta?.generated_at,
      cacheTtlSeconds: data?.meta?.cache_ttl_seconds,
      notices: platformNotices,
      capabilitySummary,
      keyMetrics: [
        { label: 'Platform state', value: data?.platform_status || 'unknown', tone: briefStatus === 'fail' ? 'error' : briefStatus === 'warn' ? 'warning' : 'success' },
        { label: 'Active notices', value: platformNotices.length, tone: platformNotices.length > 0 ? 'warning' : 'success' },
        { label: 'Critical notices', value: criticalNoticeCount, tone: criticalNoticeCount > 0 ? 'error' : 'success' },
        { label: 'Cache TTL', value: `${data?.meta?.cache_ttl_seconds ?? '—'}s` },
      ],
      highlights: [
        capabilitySummary?.active ? capabilitySummary.degradation?.title || capabilitySummary.display.title : '',
        data?.checks?.integrity?.status ? `Integrity: ${data.checks.integrity.status}` : '',
        integrityHasPublicAttention ? `Public effect: ${integrityEffectRaw}` : '',
        snapshotMins !== null ? `Stats snapshot: ${snapshotMins === 0 ? 'just now' : `${snapshotMins}m ago`}` : '',
      ],
      actions: [
        { label: 'View diagnostics', url: '/status/diagnostics', variant: 'primary' },
        { label: 'Jump to metrics', url: '#status-metrics', variant: 'secondary' },
      ],
    })
  }, [capabilitySummary, data, integrityEffectRaw, integrityHasPublicAttention, platformNotices, snapshotMins])

  // Handler to copy full stats JSON to clipboard
  const handleCopyStats = async () => {
    if (!data) return
    try {
      const statsJson = JSON.stringify(data, null, 2)
      await navigator.clipboard.writeText(statsJson)
      setCopySuccess(true)
    } catch (err) {
      console.error('Failed to copy stats:', err)
    }
  }

  // Convert stats to structured format (handles both old flat and new structured)
  const platformMetrics = useMemo((): PlatformMetrics => {
    const stats = data?.public_stats
    if (!stats) {
      return structurePlatformStats({})
    }
    // Check if already structured
    if (hasStructuredMetrics(stats as Record<string, unknown>)) {
      // Merge with defaults to ensure all groups exist (backwards compatibility)
      const defaults = structurePlatformStats({})
      const structured = stats as Partial<PlatformMetrics>
      return {
        entities: structured.entities ?? defaults.entities,
        engagement: structured.engagement ?? defaults.engagement,
        content: structured.content ?? defaults.content,
        automation: structured.automation ?? defaults.automation,
        social: structured.social ?? defaults.social,
        contentEngagement: structured.contentEngagement ?? defaults.contentEngagement,
        security: structured.security ?? defaults.security,
        infrastructure: structured.infrastructure ?? defaults.infrastructure,
        tasks: structured.tasks ?? defaults.tasks,
        jobs: structured.jobs ?? defaults.jobs,
        memory: structured.memory ?? defaults.memory,
        ontology: structured.ontology ?? defaults.ontology,
        organization: structured.organization ?? defaults.organization,
        projects: structured.projects ?? defaults.projects,
        // Extended metrics (optional)
        voice: structured.voice,
        federation: structured.federation,
        costs: structured.costs,
        providerHealth: structured.providerHealth,
      }
    }
    // Convert from flat format
    return structurePlatformStats(stats as Record<string, number>)
  }, [data?.public_stats])

  const snapshotProviderFamilies = useMemo(() => {
    const families = data?.checks?.dashboard_snapshot?.provider_details?.families
    if (!families?.length) {
      return []
    }
    return families.filter((family) => family.configured > 0 || (family.extra_value ?? 0) > 0)
  }, [data?.checks?.dashboard_snapshot?.provider_details?.families])

  const attentionChecks = useMemo(() => {
    const checks = data?.checks?.integrity?.checks ?? []
    const priority: Record<string, number> = { fail: 0, error: 1, warn: 2 }
    return checks
      .filter((check) => {
        const status = String(check.status || '').toLowerCase()
        return status === 'fail' || status === 'error' || status === 'warn'
      })
      .sort((a, b) => {
        const aStatus = String(a.status || '').toLowerCase()
        const bStatus = String(b.status || '').toLowerCase()
        return (priority[aStatus] ?? 9) - (priority[bStatus] ?? 9)
      })
      .slice(0, 4)
  }, [data?.checks?.integrity?.checks])

  const canUseRecoveryActions = Boolean(user?.is_superuser)

  if (isLoading && !data) {
    return <LoadingIndicator variant="route" message="Loading status..." />
  }

  const getMetricGroupStatusNote = (groupKey: keyof PlatformMetrics) => {
    const meta = getMetricGroupMeta(platformMetrics, groupKey)
    if (meta.available === false) {
      return 'Currently unavailable in this status payload.'
    }
    if (groupKey === 'entities' && meta.scope === 'platform') {
      return 'Platform-wide counts.'
    }
    if (groupKey === 'content' && meta.scope === 'public_accessible') {
      return 'Publicly accessible content only.'
    }
    if (groupKey === 'providerHealth') {
      return 'LLM/provider probes — not the same metric as MCP tool call success below.'
    }
    if (groupKey === 'costs') {
      const costs = platformMetrics.costs
      const balance = costs?.providerBalanceStatus?.summary
      if (costs?.available === false) {
        return costs.error || 'Cost ledger unavailable.'
      }
      if (balance) {
        return balance
      }
      return 'USD totals from unified cost records (live).'
    }
    return undefined
  }

  const renderSystemHealthCard = () => (
    <Box key="system-health" sx={{ mb: 3 }}>
      <GameCard variant="default" size={PUBLIC_STATUS_DENSE_GAME_CARD_SIZE} data-agent-section="system-health">
        <Stack spacing={1.5}>
          <Typography variant="subtitle1" sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', fontWeight: 600 }}>
            System Health
          </Typography>
          <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

          <Stack spacing={1}>
            <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between">
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Platform</Typography>
              <StatusChip
                status={data?.platform_status === 'healthy' ? 'ok' : data?.platform_status === 'unhealthy' ? 'fail' : 'warn'}
                label={data?.platform_status || 'Unknown'}
              />
            </Stack>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              From the same health checks as the summary above.
            </Typography>
          </Stack>

          <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

          <Stack spacing={1}>
            <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between">
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Database</Typography>
              <StatusChip status={dbStatus} label={dbHealthy ? 'Healthy' : 'Attention'} />
            </Stack>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              {data?.checks?.database?.checks?.migrations?.message || data?.checks?.database?.summary || '—'}
            </Typography>
          </Stack>

          <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

          <Stack spacing={1}>
            <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between">
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Dashboard Snapshot</Typography>
              <StatusChip
                status={snapshotStatus}
                label={snapshotMins === null ? 'Unknown' : snapshotMins === 0 ? 'Just now' : `${snapshotMins}m ago`}
              />
            </Stack>
            {data?.checks?.dashboard_snapshot?.generation_time_ms != null ? (
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                Build time: {data.checks.dashboard_snapshot.generation_time_ms}ms
              </Typography>
            ) : null}
          </Stack>

          <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

          <Stack spacing={1}>
            <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between">
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Integrity</Typography>
              <StatusChip status={integrityStatus} label={(data?.checks?.integrity?.status || '—').toString()} />
            </Stack>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              {data?.checks?.integrity?.summary?.counts
                ? `Checks: ${data.checks.integrity.summary.total_checks ?? '—'} (pass ${data.checks.integrity.summary.counts.pass ?? 0}, warn ${data.checks.integrity.summary.counts.warn ?? 0}, fail ${data.checks.integrity.summary.counts.fail ?? 0})`
                : '—'}
            </Typography>
          </Stack>
        </Stack>
      </GameCard>
    </Box>
  )

  const renderInstanceIntegrationsCard = () => {
    const hasInstance = Boolean(
      data?.instance?.instance_id || data?.instance?.public_key || data?.instance?.instance_card_url
    )
    if (!hasInstance && snapshotProviderFamilies.length === 0) {
      return null
    }

    return (
      <Box key="instance-integrations" sx={{ mb: 3 }}>
        <GameCard variant="default" size={PUBLIC_STATUS_DENSE_GAME_CARD_SIZE} data-agent-section="instance-integrations">
          <Stack spacing={1.5}>
            <Stack direction="row" spacing={1} alignItems="center">
              <FingerprintIcon sx={{ fontSize: 18, color: 'var(--game-primary)' }} />
              <Typography variant="subtitle1" sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', fontWeight: 600 }}>
                Instance & Integrations
              </Typography>
            </Stack>
            <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

            {hasInstance && (
              <Stack spacing={1}>
                <Box>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                    Instance ID
                  </Typography>
                  <Typography variant="body2" sx={{ fontFamily: 'monospace', color: 'var(--game-primary)' }}>
                    {data?.instance?.instance_id || '—'}
                  </Typography>
                </Box>

                <Stack direction="row" spacing={2} flexWrap="wrap" useFlexGap>
                  {data?.instance?.key_version && (
                    <Box>
                      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                        Key Version
                      </Typography>
                      <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                        v{data.instance.key_version}
                      </Typography>
                    </Box>
                  )}
                  <Box>
                    <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                      Created
                    </Typography>
                    <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                      {data?.instance?.created_at ? new Date(data.instance.created_at).toLocaleString() : '—'}
                    </Typography>
                  </Box>
                </Stack>

                {data?.instance?.instance_card_url && (
                  <Box>
                    <Button
                      size="small"
                      variant="outlined"
                      onClick={() => window.open(data?.instance?.instance_card_url, '_blank')}
                      sx={{
                        borderColor: 'var(--game-border-medium)',
                        color: 'var(--game-text-secondary)',
                        fontSize: '0.75rem',
                        '&:hover': {
                          borderColor: 'var(--game-primary)',
                          color: 'var(--game-primary)',
                        },
                      }}
                    >
                      View Instance Card
                    </Button>
                  </Box>
                )}
              </Stack>
            )}

            {hasInstance && snapshotProviderFamilies.length > 0 && (
              <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />
            )}

            {snapshotProviderFamilies.length > 0 && (
              <Stack spacing={1}>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Provider inventory (from dashboard snapshot)
                </Typography>
                {snapshotProviderFamilies.map((family) => (
                  <Box
                    key={family.key}
                    sx={{
                      p: 1,
                      border: '1px solid var(--game-border-subtle)',
                      borderRadius: 1.5,
                      backgroundColor: 'rgba(255, 255, 255, 0.02)',
                    }}
                  >
                    <Stack spacing={0.75}>
                      <Stack direction="row" alignItems="center" justifyContent="space-between" spacing={1}>
                        <Typography variant="body2" sx={{ color: 'var(--game-text-primary)', fontWeight: 600 }}>
                          {family.label}
                        </Typography>
                        <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap>
                          <GameChip
                            size="small"
                            variant="outlined"
                            label={`Configured ${family.configured}`}
                            sx={{ borderColor: 'var(--game-border-medium)', color: 'var(--game-text-secondary)', fontSize: '0.7rem' }}
                          />
                          {family.ready != null && (
                            <GameChip
                              size="small"
                              variant="outlined"
                              label={`Ready ${family.ready}`}
                              sx={{
                                borderColor: family.ready >= family.configured ? 'var(--game-success)' : 'var(--game-warning)',
                                color: family.ready >= family.configured ? 'var(--game-success)' : 'var(--game-warning)',
                                fontSize: '0.7rem',
                              }}
                            />
                          )}
                          {family.extra_label && family.extra_value != null && (
                            <GameChip
                              size="small"
                              variant="outlined"
                              label={`${family.extra_label} ${family.extra_value}`}
                              sx={{ borderColor: 'var(--game-info)', color: 'var(--game-info)', fontSize: '0.7rem' }}
                            />
                          )}
                        </Stack>
                      </Stack>
                      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                        {family.names?.length ? family.names.join(', ') : 'No configured providers in snapshot.'}
                      </Typography>
                    </Stack>
                  </Box>
                ))}
              </Stack>
            )}
          </Stack>
        </GameCard>
      </Box>
    )
  }

  const renderFederationStatusCard = () => (
    <Box key="federation-status" sx={{ mb: 3 }}>
      <GameCard variant="default" size={PUBLIC_STATUS_DENSE_GAME_CARD_SIZE} data-agent-section="federation-status">
        <Stack spacing={1.5}>
          <Stack direction="row" spacing={1} alignItems="center">
            <FederationIcon sx={{ fontSize: 18, color: 'var(--game-primary)' }} />
            <Typography variant="subtitle1" sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', fontWeight: 600 }}>
              Federation Status
            </Typography>
          </Stack>
          <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

          <Stack spacing={1}>
            <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between">
              <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>Status</Typography>
              <StatusChip
                status={
                  data?.federation?.maintenance_mode ? 'warn'
                    : data?.federation?.kill_switch_active ? 'fail'
                      : data?.federation?.enabled ? 'ok' : 'warn'
                }
                label={
                  data?.federation?.maintenance_mode ? 'Maintenance'
                    : data?.federation?.kill_switch_active ? 'Disabled'
                      : data?.federation?.enabled ? 'Active' : 'Inactive'
                }
              />
            </Stack>
            {data?.federation?.maintenance_message && (
              <Typography variant="caption" sx={{ color: 'var(--game-warning)' }}>
                {data.federation.maintenance_message}
              </Typography>
            )}
          </Stack>

          <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

          <Stack spacing={0.5}>
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
              Federated Peers: <strong style={{ color: 'var(--game-primary)' }}>{data?.federation?.peer_count ?? 0}</strong>
            </Typography>
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
              <GameChip
                size="small"
                variant="outlined"
                label={`${data?.federation?.peers_by_trust?.trusted ?? 0} trusted`}
                sx={{ borderColor: 'var(--game-success)', color: 'var(--game-success)', fontSize: '0.7rem' }}
              />
              <GameChip
                size="small"
                variant="outlined"
                label={`${data?.federation?.peers_by_trust?.verified ?? 0} verified`}
                sx={{ borderColor: 'var(--game-info)', color: 'var(--game-info)', fontSize: '0.7rem' }}
              />
              <GameChip
                size="small"
                variant="outlined"
                label={`${data?.federation?.peers_by_trust?.unknown ?? 0} unknown`}
                sx={{ borderColor: 'var(--game-text-muted)', color: 'var(--game-text-muted)', fontSize: '0.7rem' }}
              />
              {(data?.federation?.peers_by_trust?.blocked ?? 0) > 0 && (
                <GameChip
                  size="small"
                  variant="outlined"
                  label={`${data?.federation?.peers_by_trust?.blocked ?? 0} blocked`}
                  sx={{ borderColor: 'var(--game-error)', color: 'var(--game-error)', fontSize: '0.7rem' }}
                />
              )}
            </Stack>
          </Stack>

          <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

          <Stack direction="row" spacing={2}>
            <Box>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>A2A</Typography>
              <Stack direction="row" spacing={0.5} alignItems="center">
                {data?.federation?.a2a_enabled ? (
                  <CheckIcon sx={{ fontSize: 14, color: 'var(--game-success)' }} />
                ) : (
                  <ErrorIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
                )}
                <Typography variant="body2" sx={{ color: data?.federation?.a2a_enabled ? 'var(--game-success)' : 'var(--game-text-muted)' }}>
                  {data?.federation?.a2a_enabled ? 'Enabled' : 'Disabled'}
                </Typography>
              </Stack>
            </Box>
            <Box>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>ADP</Typography>
              <Stack direction="row" spacing={0.5} alignItems="center">
                {data?.federation?.adp_enabled ? (
                  <CheckIcon sx={{ fontSize: 14, color: 'var(--game-success)' }} />
                ) : (
                  <ErrorIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
                )}
                <Typography variant="body2" sx={{ color: data?.federation?.adp_enabled ? 'var(--game-success)' : 'var(--game-text-muted)' }}>
                  {data?.federation?.adp_enabled ? 'Enabled' : 'Disabled'}
                </Typography>
              </Stack>
            </Box>
          </Stack>

          {(data?.federation?.a2a_tasks_today ?? 0) > 0 || (data?.federation?.inbound_invocations_today ?? 0) > 0 || (data?.federation?.outbound_invocations_today ?? 0) > 0 ? (
            <>
              <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />
              <Stack spacing={0.5}>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>Today&apos;s Activity</Typography>
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  A2A Tasks: {data?.federation?.a2a_tasks_today ?? 0} | In: {data?.federation?.inbound_invocations_today ?? 0} | Out: {data?.federation?.outbound_invocations_today ?? 0}
                </Typography>
              </Stack>
            </>
          ) : null}
        </Stack>
      </GameCard>
    </Box>
  )

  const renderModelHealthCard = () => {
    const metrics = getMetricsForGroup(platformMetrics, 'providerHealth')
    if (!metrics.length) return null
    return (
      <Box key="model-health" sx={{ mb: 3 }}>
        <MetricGroupCard
          title="Model Health"
          icon={<InsightsIcon />}
          description="LLM / provider runtime probes (circuit breakers)."
          statusNote={getMetricGroupStatusNote('providerHealth')}
          metrics={metrics}
          loading={isLoading}
        />
      </Box>
    )
  }

  const renderDegradationGuidance = () => {
    if (!data) return null

    const health = data.health
    const hasRecordedDegradation = Boolean(health?.has_issues)
    const platformUnhealthy = data.platform_status === 'unhealthy'
    const platformDegraded = data.platform_status === 'degraded'
    const integrityFailed = integrityStatus === 'fail'
    const degradedEcosystemCount = health?.degraded_ecosystems?.length ?? 0
    const degradedAgentCount = health?.degraded_agents?.length ?? 0
    const providerIssueCount = health?.provider_issues?.length ?? 0
    const scopedDegradedEcosystemCount = health?.scoped_degraded_ecosystems?.length ?? 0
    const scopedDegradedAgentCount = health?.scoped_degraded_agents?.length ?? 0
    const scopedProviderIssueCount = health?.scoped_provider_issues?.length ?? 0
    const scopedLocalCount = scopedDegradedEcosystemCount + scopedDegradedAgentCount + scopedProviderIssueCount
    const platformDegradationCount = degradedEcosystemCount + degradedAgentCount + providerIssueCount
    const shouldShow = hasRecordedDegradation || platformUnhealthy || platformDegraded || integrityHasPublicAttention || integrityFailed || attentionChecks.length > 0 || scopedLocalCount > 0

    if (!shouldShow) return null

    const failedCheckCount = data.checks?.integrity?.summary?.counts?.fail ?? attentionChecks.filter((check) => check.status === 'fail').length
    const alertSeverity = platformUnhealthy || integrityEffectRaw === 'unhealthy' ? 'error' : 'warning'
    const firstPlatformDegradation = health?.degraded_ecosystems?.[0] || health?.degraded_agents?.[0]
    const primaryMessage = hasRecordedDegradation
      ? health?.summary?.degradation?.message || health?.summary?.display?.message || firstPlatformDegradation?.reason || 'A platform-impacting degradation state is active.'
      : scopedLocalCount > 0 && data.platform_status === 'healthy'
        ? 'Platform checks are healthy. Scoped ecosystem or tenant-agent degradation exists, but it is not currently a platform availability problem.'
      : integrityFailed && integrityEffectRaw === 'attention'
        ? 'No active degradation state is recorded. The live stack is operational, but integrity has audit or readiness items that need operator review.'
        : integrityFailed
          ? 'No active degradation state is recorded. The latest integrity report includes an operational blocker, so review diagnostics before enabling more autonomy.'
        : 'The platform is reporting reduced health. Review diagnostics for the current cause and recovery path.'

    const hasManualRecoveryTarget = hasRecordedDegradation || providerIssueCount > 0
    const nextSteps = [
      hasRecordedDegradation
        ? 'Review the recorded degradation scope, affected capabilities, and provider circuit state.'
        : scopedLocalCount > 0
          ? 'Review the scoped ecosystem or tenant agent from its own workspace context; avoid global recovery unless platform agents or shared capabilities are affected.'
        : 'Review the failing integrity checks and their public impact classification.',
      providerIssueCount > 0
        ? 'Check provider credentials, quota, and circuit breaker recovery before clearing degradation.'
        : scopedProviderIssueCount > 0
          ? 'Ecosystem-local provider circuits are present; review the affected ecosystem rather than global recovery controls.'
          : 'Use diagnostics to confirm whether this is historical audit debt, missing evidence, or an active blocker.',
      canUseRecoveryActions && hasManualRecoveryTarget
        ? 'Authorized operators can open recovery controls after confirming the underlying issue is fixed.'
        : canUseRecoveryActions
          ? 'No manual degradation recovery is available because there is no active degradation state or global provider circuit.'
          : 'Sign in with operator permissions to see recovery controls when manual action is available.',
    ]

    return (
      <GameCard
        variant="elevated"
        size="md"
        data-agent-section="degradation-next-steps"
        sx={{
          border: '1px solid',
          borderColor: alertSeverity === 'error' ? 'var(--game-error)' : 'var(--game-warning)',
          boxShadow: alertSeverity === 'error'
            ? '0 0 24px rgba(255, 51, 102, 0.18)'
            : '0 0 24px rgba(255, 170, 0, 0.16)',
        }}
      >
        <Stack spacing={2}>
          <GameAlert
            severity={alertSeverity}
            title="Degradation & Next Steps"
            role="status"
            aria-live="polite"
          >
            {primaryMessage}{' '}
            <GameLearnMoreLink to={ABOUT_PROJECT_URL} agentAction="about-project">
              Learn more
            </GameLearnMoreLink>
          </GameAlert>

          <Box
            sx={{
              display: 'grid',
              gap: 1,
              gridTemplateColumns: { xs: '1fr', md: 'repeat(4, minmax(0, 1fr))' },
            }}
            aria-label="Degradation summary counts"
          >
            {[
              { label: 'Platform State', value: titleCaseStatus(data.platform_status), tone: platformUnhealthy ? 'var(--game-error)' : platformDegraded ? 'var(--game-warning)' : 'var(--game-success)' },
              { label: 'Platform Degradation', value: `${platformDegradationCount}`, tone: hasRecordedDegradation ? 'var(--game-warning)' : 'var(--game-success)' },
              { label: 'Scoped Local', value: `${scopedLocalCount}`, tone: scopedLocalCount > 0 ? 'var(--game-warning)' : 'var(--game-success)' },
              { label: 'Provider Circuits', value: `${providerIssueCount}`, tone: providerIssueCount > 0 ? 'var(--game-error)' : 'var(--game-success)' },
              { label: 'Integrity Attention', value: `${integrityPublicEffect?.counts?.attention ?? 0}`, tone: failedCheckCount > 0 ? 'var(--game-warning)' : 'var(--game-success)' },
            ].map((item) => (
              <Box
                key={item.label}
                sx={{
                  p: 1.25,
                  borderRadius: 1.5,
                  border: '1px solid var(--game-border-subtle)',
                  backgroundColor: 'rgba(255, 255, 255, 0.03)',
                  minWidth: 0,
                }}
              >
                <Typography variant="caption" sx={{ color: item.tone, display: 'block' }}>
                  {item.label}
                </Typography>
                <Typography variant="body1" sx={{ color: 'var(--game-text-primary)', fontWeight: 700, overflowWrap: 'anywhere' }}>
                  {item.value}
                </Typography>
              </Box>
            ))}
          </Box>

          {health?.blocked_capabilities?.length ? (
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap aria-label="Blocked capabilities">
              {health.blocked_capabilities.slice(0, 6).map((capability) => (
                <GameChip
                  key={capability}
                  size="small"
                  label={capability}
                  variant="outlined"
                  sx={{ borderColor: 'var(--game-warning)', color: 'var(--game-warning)' }}
                />
              ))}
            </Stack>
          ) : null}

          {attentionChecks.length > 0 ? (
            <Box component="section" aria-labelledby="status-attention-checks">
              <Typography
                id="status-attention-checks"
                variant="subtitle2"
                sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', mb: 1 }}
              >
                Current Attention Items
              </Typography>
              <Stack component="ul" spacing={1} sx={{ m: 0, pl: 2.5 }}>
                {attentionChecks.map((check) => (
                  <Box component="li" key={`${check.check_key}-${check.status}`}>
                    <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', overflowWrap: 'anywhere' }}>
                      <Box component="span" sx={{ color: check.status === 'fail' ? 'var(--game-error)' : 'var(--game-warning)', fontWeight: 700 }}>
                        {String(check.status || 'warn').toUpperCase()}
                      </Box>
                      {' '}
                      <Box component="span" translate="no" sx={{ fontFamily: 'monospace' }}>
                        {check.check_key || 'unknown_check'}
                      </Box>
                      {check.message ? `: ${check.message}` : ''}
                      {check.classification?.status_effect ? (
                        <Box component="span" sx={{ color: 'var(--game-text-muted)' }}>
                          {` (${check.classification.status_effect}; ${check.classification.recovery_mode || 'review'})`}
                        </Box>
                      ) : null}
                    </Typography>
                  </Box>
                ))}
              </Stack>
            </Box>
          ) : null}

          <Box component="section" aria-labelledby="status-next-steps">
            <Typography
              id="status-next-steps"
              variant="subtitle2"
              sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', mb: 1 }}
            >
              Recommended Next Steps
            </Typography>
            <Stack component="ol" spacing={0.75} sx={{ m: 0, pl: 2.5 }}>
              {nextSteps.map((step) => (
                <Box component="li" key={step}>
                  <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                    {step}
                  </Typography>
                </Box>
              ))}
            </Stack>
          </Box>

          <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1} flexWrap="wrap" useFlexGap>
            <Button
              variant="contained"
              size="small"
              startIcon={<DiagnosticsIcon />}
              onClick={() => navigateWithIntent(navigate, '/status/diagnostics')}
              sx={{ bgcolor: 'var(--game-primary)', color: '#001018', '&:hover': { bgcolor: 'var(--game-primary)' } }}
            >
              View Public Diagnostics
            </Button>
            {canUseRecoveryActions ? (
              <>
                {hasManualRecoveryTarget ? (
                  <Button
                    variant="outlined"
                    size="small"
                    onClick={() => navigateWithIntent(navigate, '/ecosystem/admin/monitoring')}
                    sx={{ borderColor: 'var(--game-warning)', color: 'var(--game-warning)' }}
                  >
                    Open Recovery Controls
                  </Button>
                ) : null}
                <Button
                  variant="outlined"
                  size="small"
                  onClick={() => navigateWithIntent(navigate, '/ecosystem/admin/integrity')}
                  sx={{ borderColor: 'var(--game-error)', color: 'var(--game-error)' }}
                >
                  Review Integrity Report
                </Button>
              </>
            ) : null}
          </Stack>
        </Stack>
      </GameCard>
    )
  }

  const renderAtGlanceSignals = () => {
    const platformStateLabel = data?.platform_status
      ? data.platform_status.charAt(0).toUpperCase() + data.platform_status.slice(1)
      : 'Unknown'
    const criticalNotices = platformNotices.filter(
      (notice) => notice.severity === 'critical' || notice.severity === 'error'
    ).length
    const totalNotices = platformNotices.length
    const integrityCounts = data?.checks?.integrity?.summary?.counts
    const integrityTotal = data?.checks?.integrity?.summary?.total_checks
    const platformAccent = data?.platform_status === 'healthy'
      ? 'var(--game-success)'
      : data?.platform_status === 'unhealthy'
        ? 'var(--game-error)'
        : 'var(--game-warning)'
    const integrityAccent = integrityStatus === 'ok'
      ? 'var(--game-success)'
      : integrityStatus === 'fail'
        ? 'var(--game-error)'
        : 'var(--game-warning)'

    const signalCards: Array<{ label: string; value: string; hint: string; accent: string }> = [
      {
        label: 'Platform',
        value: platformStateLabel,
        hint: `Snapshot ${snapshotMins === null ? '—' : snapshotMins === 0 ? 'just now' : `${snapshotMins}m ago`}`,
        accent: platformAccent,
      },
      {
        label: 'Integrity',
        value: titleCaseStatus(data?.checks?.integrity?.status),
        hint: integrityCounts ? `${integrityCounts.pass ?? 0}/${integrityTotal ?? '—'} checks pass` : 'No integrity report',
        accent: integrityAccent,
      },
      {
        label: 'Notices',
        value: totalNotices.toLocaleString(),
        hint: criticalNotices > 0 ? `${criticalNotices} critical` : 'None critical',
        accent: criticalNotices > 0 ? 'var(--game-warning)' : 'var(--game-success)',
      },
    ]

    return (
      <Box
        component={motion.div}
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3, delay: 0.08 }}
      >
        <Stack spacing={1.5}>
          <Typography
            variant="overline"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              letterSpacing: '0.12em',
              color: 'var(--game-text-secondary)',
            }}
          >
            At a glance
          </Typography>
          <Box
            sx={{
              display: 'grid',
              gap: 1.5,
              gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, minmax(0, 1fr))', lg: 'repeat(4, minmax(0, 1fr))' },
            }}
          >
            {signalCards.map((signal) => (
              <GameCard
                key={signal.label}
                variant="default"
                size={PUBLIC_STATUS_DENSE_GAME_CARD_SIZE}
                sx={{
                  ...publicStatusSignalCardInnerSx,
                  borderTop: '2px solid',
                  borderTopColor: signal.accent,
                }}
              >
                <Stack spacing={0.4}>
                  <Typography variant="caption" sx={{ color: signal.accent }}>
                    {signal.label}
                  </Typography>
                  <Typography
                    variant="h6"
                    sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', lineHeight: 1.1 }}
                  >
                    {signal.value}
                  </Typography>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                    {signal.hint}
                  </Typography>
                </Stack>
              </GameCard>
            ))}
          </Box>
        </Stack>
      </Box>
    )
  }

  return (
    <Box sx={{ py: { xs: 2, md: 3 } }}>
      <Container maxWidth="xl">
        <Stack spacing={2}>
          {/* Header */}
          <Box component={motion.div} initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }}>
            <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between">
              <Stack direction="row" spacing={1} alignItems="center">
                <InsightsIcon sx={{ color: 'var(--game-primary)', filter: 'drop-shadow(0 0 8px var(--game-primary-glow))' }} />
                <Typography
                  variant="h4"
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    color: 'var(--game-text-primary)',
                    textShadow: '0 0 20px var(--game-primary-glow)',
                  }}
                >
                  Status
                </Typography>
              </Stack>
              <Stack direction="row" spacing={1}>
                <Button
                  variant="outlined"
                  size="small"
                  startIcon={<DashboardIcon />}
                  onClick={() => navigateWithIntent(navigate, '/dashboard')}
                  sx={{
                    borderColor: 'var(--game-primary)',
                    color: 'var(--game-primary)',
                    '&:hover': {
                      borderColor: 'var(--game-primary)',
                      backgroundColor: 'rgba(0, 212, 255, 0.1)',
                    },
                  }}
                >
                  View Charts
                </Button>
                <Button
                  variant="outlined"
                  size="small"
                  startIcon={<InsightsIcon />}
                  onClick={() => navigateWithIntent(navigate, '/stats')}
                  sx={{
                    borderColor: 'var(--game-primary)',
                    color: 'var(--game-primary)',
                    '&:hover': {
                      borderColor: 'var(--game-primary)',
                      backgroundColor: 'rgba(0, 212, 255, 0.1)',
                    },
                  }}
                >
                  Scale
                </Button>
                <Button
                  variant="outlined"
                  size="small"
                  startIcon={<DiagnosticsIcon />}
                  onClick={() => navigateWithIntent(navigate, '/status/diagnostics')}
                  sx={{
                    borderColor: 'var(--game-primary)',
                    color: 'var(--game-primary)',
                    '&:hover': {
                      borderColor: 'var(--game-primary)',
                      backgroundColor: 'rgba(0, 212, 255, 0.1)',
                    },
                  }}
                >
                  Diagnostics
                </Button>
                {user?.is_superuser && data && (
                  <GameTooltip title="Copy full stats JSON to clipboard">
                    <Button
                      variant="outlined"
                      size="small"
                      startIcon={<CopyIcon />}
                      onClick={handleCopyStats}
                      sx={{
                        borderColor: 'var(--game-border-medium)',
                        color: 'var(--game-text-secondary)',
                        '&:hover': {
                          borderColor: 'var(--game-primary)',
                          color: 'var(--game-primary)',
                        },
                      }}
                    >
                      Copy Stats
                    </Button>
                  </GameTooltip>
                )}
              </Stack>
            </Stack>
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', fontFamily: 'var(--game-font-body)', mt: 0.5 }}>
              Live health, degradation state, and provider signals. Platform scale and metrics live on the stats page.
            </Typography>
          </Box>

          <Box
            component={motion.div}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.35, delay: 0.05 }}
          >
            <StatusBriefArtifactPanel artifact={statusBriefArtifact} sx={{ p: { xs: 2, sm: 2.5 } }} />
          </Box>

          {renderDegradationGuidance()}

          {renderAtGlanceSignals()}

          {error ? (
            <GameAlert severity="error">
              Failed to load status.
            </GameAlert>
          ) : null}

          <PublicStatusNotices
            ecosystemId={null}
            title="Platform notices"
            subtitle="From platform and ecosystem agents."
          />

          <Box
            component={motion.div}
            initial={{ opacity: 0, scaleX: 0 }}
            animate={{ opacity: 1, scaleX: 1 }}
            transition={{ duration: 0.45, delay: 0.08 }}
            sx={{ display: 'flex', alignItems: 'center', gap: 2, pt: 0.5 }}
            id="status-metrics"
          >
            <Box
              sx={{
                flex: 1,
                height: '1px',
                background: 'linear-gradient(90deg, transparent, var(--game-primary), var(--game-primary-dim))',
              }}
            />
            <Typography
              variant="overline"
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontWeight: 700,
                letterSpacing: '0.12em',
                color: 'var(--game-primary)',
                textShadow: '0 0 12px var(--game-primary-glow)',
              }}
            >
              Health Detail
            </Typography>
            <Box
              sx={{
                flex: 1,
                height: '1px',
                background: 'linear-gradient(90deg, var(--game-primary-dim), var(--game-primary), transparent)',
              }}
            />
          </Box>

          {/* Health detail cards */}
          <Box
            component={motion.div}
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4, delay: 0.1 }}
            sx={{
              display: 'grid',
              gridTemplateColumns: { xs: '1fr', md: 'repeat(2, minmax(0, 1fr))' },
              gap: 2,
              alignItems: 'start',
            }}
          >
            {renderSystemHealthCard()}
            {renderModelHealthCard()}
            {renderInstanceIntegrationsCard()}
            {renderFederationStatusCard()}
          </Box>

          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            Platform scale, activity, and composition metrics now live on the{' '}
            <Box
              component="span"
              sx={{ color: 'var(--game-primary)', cursor: 'pointer', textDecoration: 'underline' }}
              onClick={() => navigateWithIntent(navigate, '/stats')}
            >
              stats page
            </Box>
            .
          </Typography>

          {/* Meta info */}
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={1}
            alignItems={{ xs: 'stretch', sm: 'center' }}
            sx={{ mt: 2 }}
          >
            <GameChip
              variant="outlined"
              label={`Generated: ${data?.meta?.generated_at ? new Date(data.meta.generated_at).toLocaleString() : '—'}`}
              sx={{ borderColor: 'var(--game-border-medium)', color: 'var(--game-text-secondary)' }}
            />
            <GameChip
              variant="outlined"
              label={`TTL: ${data?.meta?.cache_ttl_seconds ?? '—'}s`}
              sx={{ borderColor: 'var(--game-border-medium)', color: 'var(--game-text-secondary)' }}
            />
          </Stack>
        </Stack>
      </Container>

      {/* Ambient music panel temporarily disabled — re-enable by uncommenting this
          block and the AmbientMusicWidget/AmbientMusicProvider imports near the top.
      <AmbientMusicProvider>
        <AmbientMusicWidget
          scope="platform"
          position="fixed"
          visualizerType="spectrum"
          colorScheme="neon_green"
          showListenerCount={true}
        />
      </AmbientMusicProvider>
      */}

      {/* Copy success feedback */}
      <Snackbar
        open={copySuccess}
        autoHideDuration={2000}
        onClose={() => setCopySuccess(false)}
        message="Stats copied to clipboard"
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      />
    </Box>
  )
}
