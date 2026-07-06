import React, { useMemo } from 'react'
import ArticleIcon from '@mui/icons-material/Article'
import AudienceIcon from '@mui/icons-material/Groups'
import AutoAwesomeIcon from '@mui/icons-material/AutoAwesome'
import CodeIcon from '@mui/icons-material/Code'
import ComponentsIcon from '@mui/icons-material/AccountTree'
import DependenciesIcon from '@mui/icons-material/Inventory2'
import DownloadIcon from '@mui/icons-material/FileDownload'
import HealthIcon from '@mui/icons-material/MonitorHeart'
import InsightsIcon from '@mui/icons-material/Insights'
import LanguagesIcon from '@mui/icons-material/DataObject'
import PaidIcon from '@mui/icons-material/Paid'
import StatsIcon from '@mui/icons-material/QueryStats'
import StructureIcon from '@mui/icons-material/Widgets'
import {
  Box,
  Button,
  Container,
  Divider,
  Stack,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { MetricGroupCard, type MetricItem } from '../components/common/MetricGroupCard'
import { GameAlert, GameCard, GameChip, GameLearnMoreLink, GameTooltip, motion } from '../components/game'
import { LoadingIndicator } from '../components/loading'
import {
  PUBLIC_STATUS_DENSE_GAME_CARD_SIZE,
  publicStatusSignalCardInnerSx,
} from '../components/public/publicSurfaceTokens'
import CompositionCard from '../components/common/CompositionCard'
import { isPublicCostAvailable } from '../components/public/publicSpendUtils'
import { ABOUT_PROJECT_URL } from '../constants/aboutProject'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { usePublicTransparency } from '../hooks/usePublicTransparency'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { navigateWithIntent } from '../utils/navigationLoading'
import { generateApexPageMeta } from '../utils/seo'
import {
  METRIC_GROUP_CONFIGS,
  getMetricsForGroup,
  hasStructuredMetrics,
  structurePlatformStats,
  type PlatformMetrics,
} from '../types/platformMetrics'

// ─── Artifact shape (mirrors schemas/codebase_stats.schema.json) ──────────────

interface CodebaseStatsMeta {
  schemaVersion?: number
  generatedAt?: string
  commit?: string
  branch?: string
  countingBasis?: string
  tool?: string
  methodology?: string
  fresh?: boolean | null
  deployCommit?: string | null
}

interface LanguageRow {
  lang: string
  code: number
  files?: number
  pct?: number
}

interface ComponentRow {
  name: string
  code: number
}

interface CodebaseScale {
  firstPartyCodeLines: number
  sourceLines: number
  testLines: number
  testToSourceRatio: number
  files: number
  byLanguage: LanguageRow[]
  byComponent: ComponentRow[]
  byCategory?: Record<string, number>
  complexity?: { total?: number; perKloc?: number }
  generated?: { files?: number; code?: number }
  library?: { codeLinesExcluded?: number; measured?: boolean; note?: string }
}

interface CodebaseStructure {
  mcpServerPackages?: number
  services?: number
  apiModules?: number
  migrations?: number
  frontendComponents?: number
  agentsSeeded?: number
  jobsSeeded?: number
}

interface CodebaseProvenance {
  firstCommit?: string
  latestCommit?: string
  ageMonths?: number
  commits?: number
  distinctAuthorEmails?: number
  humanAuthorEmails?: number
  directAiCommits?: number
  aiAuthored?: boolean
  notes?: string
}

interface CodebaseTradEquivalent {
  personYearsLow?: number
  personYearsHigh?: number
  usdLow?: number
  usdHigh?: number
  klocBasis?: number
  methodology?: string
}

interface CodebaseStatsResponse {
  available?: boolean
  reason?: string
  _meta?: CodebaseStatsMeta
  scale?: CodebaseScale
  structure?: CodebaseStructure
  dependencies?: Record<string, number | undefined>
  provenance?: CodebaseProvenance
  tradEquivalent?: CodebaseTradEquivalent
}

interface PlatformStatsMeta {
  source?: 'snapshot' | 'live' | string
  snapshot_at?: string | null
  snapshot_id?: number | null
}

interface PlatformStatsResponse extends Partial<PlatformMetrics> {
  _flat?: Record<string, number>
  _meta?: PlatformStatsMeta
}

// ─── Audience analytics (mirrors GET /api/public/stats/analytics) ─────────────

interface AnalyticsBreakdownRow {
  key: string
  value: number
}

interface PublicAnalyticsResponse {
  available?: boolean
  reason?: string
  scope?: string
  window?: string
  metrics?: Record<string, number>
  topPages?: AnalyticsBreakdownRow[]
  topCountries?: AnalyticsBreakdownRow[]
  capturedAt?: string
}

// ─── Formatting helpers ───────────────────────────────────────────────────────

const LANGUAGE_ACCENTS = [
  'var(--game-primary)',
  'var(--game-secondary)',
  'var(--game-info)',
  'var(--game-success)',
  'var(--game-warning)',
]

// Live platform metric groups that belong on /stats (quantities/inventory).
// Everything health-natured (providerHealth/Model Health, system health, degradation,
// federation status, instance) stays on /status. Order = display order here.
const SCALE_GROUP_KEYS: Array<keyof PlatformMetrics> = [
  'entities',
  'infrastructure',
  'capabilities',
  'automation',
  'content',
  'engagement',
  'social',
  'memory',
  'ontology',
  'jobs',
  'organization',
  'projects',
  'contentEngagement',
  'security',
  'tasks',
  'voice',
  'federation',
  'costs',
]

function compact(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`
  return value.toLocaleString()
}

function full(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return value.toLocaleString()
}

function round0(value: number | null | undefined): number | null {
  if (value === null || value === undefined) return null
  return Math.round(value)
}

function usdRange(low?: number, high?: number): string {
  if (low === undefined || high === undefined) return '—'
  const fmt = (v: number) => (v >= 1_000_000 ? `$${(v / 1_000_000).toFixed(1)}M` : `$${(v / 1_000).toFixed(0)}K`)
  return `${fmt(low)}–${fmt(high)}`
}

// ─── Section primitives (composed from GameTheme) ─────────────────────────────

function SectionDivider({ label }: { label: string }) {
  return (
    <Box
      component={motion.div}
      initial={{ opacity: 0, scaleX: 0 }}
      animate={{ opacity: 1, scaleX: 1 }}
      transition={{ duration: 0.45, delay: 0.05 }}
      sx={{ display: 'flex', alignItems: 'center', gap: 2, pt: 0.5 }}
    >
      <Box sx={{ flex: 1, height: '1px', background: 'linear-gradient(90deg, transparent, var(--game-primary), var(--game-primary-dim))' }} />
      <Typography
        variant="overline"
        sx={{
          fontFamily: 'var(--game-font-heading)',
          fontWeight: 700,
          letterSpacing: '0.12em',
          color: 'var(--game-primary)',
          textShadow: '0 0 12px var(--game-primary-glow)',
          whiteSpace: 'nowrap',
        }}
      >
        {label}
      </Typography>
      <Box sx={{ flex: 1, height: '1px', background: 'linear-gradient(90deg, var(--game-primary-dim), var(--game-primary), transparent)' }} />
    </Box>
  )
}

function BreakdownCard({
  title,
  icon,
  description,
  rows,
}: {
  title: string
  icon: React.ReactNode
  description?: string
  rows: Array<{ label: string; code: number; pct: number; sub?: string }>
}) {
  const maxPct = rows.reduce((m, r) => Math.max(m, r.pct), 0) || 1
  return (
    <GameCard variant="default" size="lg" sx={{ p: 2, height: '100%' }}>
      <Stack spacing={1.5}>
        <Stack direction="row" spacing={1} alignItems="center">
          <Box sx={{ color: 'var(--game-primary)', display: 'flex', '& svg': { fontSize: 20, filter: 'drop-shadow(0 0 4px var(--game-primary-glow))' } }}>
            {icon}
          </Box>
          <Typography variant="subtitle1" sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', fontWeight: 600 }}>
            {title}
          </Typography>
        </Stack>
        {description && (
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', mt: -0.5 }}>
            {description}
          </Typography>
        )}
        <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />
        <Stack spacing={1}>
          {rows.map((row, idx) => (
            <Box key={row.label}>
              <Stack direction="row" justifyContent="space-between" alignItems="baseline" spacing={1}>
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  {row.label}
                </Typography>
                <Typography
                  variant="body2"
                  sx={{ color: 'var(--game-text-primary)', fontVariantNumeric: 'tabular-nums', fontWeight: 600 }}
                >
                  {row.pct.toFixed(1)}%
                  <Box component="span" sx={{ color: 'var(--game-text-muted)', ml: 0.75, fontWeight: 400 }}>
                    {row.sub ?? full(row.code)}
                  </Box>
                </Typography>
              </Stack>
              <Box sx={{ mt: 0.4, height: 4, borderRadius: 2, bgcolor: 'var(--game-surface-elevated)', overflow: 'hidden' }}>
                <Box
                  sx={{
                    height: '100%',
                    width: `${Math.max(2, (row.pct / maxPct) * 100)}%`,
                    borderRadius: 2,
                    backgroundColor: LANGUAGE_ACCENTS[idx % LANGUAGE_ACCENTS.length],
                  }}
                />
              </Box>
            </Box>
          ))}
        </Stack>
      </Stack>
    </GameCard>
  )
}

function NarrativeCard({
  title,
  icon,
  chips,
  body,
  footnote,
  accent = 'var(--game-primary)',
}: {
  title: string
  icon: React.ReactNode
  chips: Array<{ label: string; tone?: string }>
  body: string
  footnote?: string
  accent?: string
}) {
  return (
    <GameCard variant="default" size="lg" sx={{ p: 2, height: '100%', borderTop: '2px solid', borderTopColor: accent }}>
      <Stack spacing={1.5}>
        <Stack direction="row" spacing={1} alignItems="center">
          <Box sx={{ color: accent, display: 'flex', '& svg': { fontSize: 20 } }}>{icon}</Box>
          <Typography variant="subtitle1" sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', fontWeight: 600 }}>
            {title}
          </Typography>
        </Stack>
        <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />
        <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
          {chips.map((chip) => (
            <GameChip
              key={chip.label}
              size="small"
              variant="outlined"
              label={chip.label}
              sx={{ borderColor: chip.tone ?? accent, color: chip.tone ?? accent, fontSize: '0.72rem' }}
            />
          ))}
        </Stack>
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', lineHeight: 1.6 }}>
          {body}
        </Typography>
        {footnote && (
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', lineHeight: 1.5 }}>
            {footnote}
          </Typography>
        )}
      </Stack>
    </GameCard>
  )
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function PublicStatsPage() {
  const navigate = useNavigate()
  const statsMeta = useMemo(() => generateApexPageMeta('stats'), [])
  usePublicPageSeo(statsMeta)

  const { data, isLoading, error } = useQuery({
    queryKey: ['public-codebase-stats'],
    queryFn: async () => {
      const res = await api.get<CodebaseStatsResponse>('/api/public/stats/codebase')
      return res.data
    },
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
    refetchOnWindowFocus: false,
  })
  useMarkRouteReady(isLoading)

  const meta = data?._meta
  const scale = data?.scale
  const structure = data?.structure
  const provenance = data?.provenance
  const trad = data?.tradEquivalent
  const deps = data?.dependencies

  const languageRows = useMemo(
    () =>
      (scale?.byLanguage ?? []).slice(0, 8).map((row) => ({
        label: row.lang,
        code: row.code,
        pct: row.pct ?? (scale?.firstPartyCodeLines ? (row.code / scale.firstPartyCodeLines) * 100 : 0),
        sub: `${full(row.code)} lines${row.files ? ` · ${full(row.files)} files` : ''}`,
      })),
    [scale],
  )

  const componentRows = useMemo(() => {
    const total = scale?.firstPartyCodeLines || 1
    return (scale?.byComponent ?? [])
      .filter((row) => row.code > 0)
      .slice(0, 10)
      .map((row) => ({ label: row.name, code: row.code, pct: (row.code / total) * 100 }))
  }, [scale])

  const structureMetrics: MetricItem[] = useMemo(
    () => [
      { key: 'services', label: 'Backend services', value: structure?.services },
      { key: 'apiModules', label: 'API modules', value: structure?.apiModules },
      { key: 'mcpServerPackages', label: 'MCP server packages', value: structure?.mcpServerPackages },
      { key: 'frontendComponents', label: 'Frontend components', value: structure?.frontendComponents },
      { key: 'migrations', label: 'DB migrations', value: structure?.migrations },
      { key: 'agentsSeeded', label: 'Agents (seeded)', value: structure?.agentsSeeded },
      { key: 'jobsSeeded', label: 'Jobs (seeded)', value: structure?.jobsSeeded },
    ],
    [structure],
  )

  const dependencyMetrics: MetricItem[] = useMemo(
    () => [
      { key: 'python', label: 'Python (locked)', value: deps?.python },
      { key: 'js', label: 'JS / TS', value: deps?.js },
      { key: 'go', label: 'Go modules', value: deps?.go },
    ],
    [deps],
  )

  // Platform metrics from dashboard snapshot (fallback live). Secondary to the
  // codebase artifact above — loads independently and degrades quietly.
  const { data: platformStatsData, isLoading: platformStatsLoading } = useQuery({
    queryKey: ['public-platform-stats'],
    queryFn: () => api.get<PlatformStatsResponse>('/api/public/stats').then((r) => r.data),
    staleTime: 30_000,
    gcTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  })
  const platformStatsMeta = platformStatsData?._meta
  const { data: compositionData, isLoading: compositionLoading } = useQuery({
    queryKey: ['platform-composition'],
    queryFn: () => api.get('/api/public/sbom/platform-summary').then((r) => r.data),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  })

  // Audience/traffic snapshot (analytics read path). Returns {available:false} when
  // the public opt-in is off or no provider is configured — self-skips below.
  const { data: analytics } = useQuery({
    queryKey: ['public-analytics-stats'],
    queryFn: () => api.get<PublicAnalyticsResponse>('/api/public/stats/analytics').then((r) => r.data),
    staleTime: 5 * 60_000,
    gcTime: 30 * 60_000,
    refetchOnWindowFocus: false,
  })

  const platformMetrics = useMemo((): PlatformMetrics => {
    const stats = platformStatsData
    if (!stats) return structurePlatformStats({})
    if (hasStructuredMetrics(stats as Record<string, unknown>)) {
      const defaults = structurePlatformStats({})
      const s = stats as Partial<PlatformMetrics>
      return {
        entities: s.entities ?? defaults.entities,
        engagement: s.engagement ?? defaults.engagement,
        content: s.content ?? defaults.content,
        automation: s.automation ?? defaults.automation,
        social: s.social ?? defaults.social,
        contentEngagement: s.contentEngagement ?? defaults.contentEngagement,
        security: s.security ?? defaults.security,
        infrastructure: s.infrastructure ?? defaults.infrastructure,
        tasks: s.tasks ?? defaults.tasks,
        jobs: s.jobs ?? defaults.jobs,
        memory: s.memory ?? defaults.memory,
        ontology: s.ontology ?? defaults.ontology,
        organization: s.organization ?? defaults.organization,
        projects: s.projects ?? defaults.projects,
        voice: s.voice,
        federation: s.federation,
        costs: s.costs,
        providerHealth: s.providerHealth,
        capabilities: s.capabilities,
      }
    }
    return structurePlatformStats(stats as Record<string, number>)
  }, [platformStatsData])

  const { showCostMetrics } = usePublicTransparency()
  const costsVisible = showCostMetrics && isPublicCostAvailable(platformMetrics?.costs)

  const audienceMetrics: MetricItem[] = useMemo(() => {
    const m = analytics?.metrics ?? {}
    return [
      { key: 'activeUsers', label: 'Active users', value: round0(m.activeUsers), tooltip: 'Distinct users in the window' },
      { key: 'newUsers', label: 'New users', value: round0(m.newUsers) },
      { key: 'sessions', label: 'Sessions', value: round0(m.sessions) },
      { key: 'screenPageViews', label: 'Pageviews', value: round0(m.screenPageViews) },
      { key: 'engagementRate', label: 'Engagement rate', value: m.engagementRate != null ? m.engagementRate * 100 : null, format: 'percentage' },
      { key: 'averageSessionDuration', label: 'Avg session', value: m.averageSessionDuration ?? null, format: 'duration_seconds' },
    ]
  }, [analytics])

  const audienceTopPages = useMemo(() => {
    const pages = analytics?.topPages ?? []
    const totalViews =
      (analytics?.metrics?.screenPageViews ?? 0) ||
      pages.reduce((sum, p) => sum + (p.value ?? 0), 0) ||
      1
    return pages.slice(0, 8).map((p) => ({
      label: p.key || '/',
      code: Math.round(p.value ?? 0),
      pct: ((p.value ?? 0) / totalViews) * 100,
      sub: `${full(Math.round(p.value ?? 0))} views`,
    }))
  }, [analytics])

  // Export the loaded stats (live platform + codebase + composition + audience)
  // as a single JSON file — useful for offline analysis / driving other workflows.
  const handleExportJson = React.useCallback(() => {
    const payload = {
      exportedAt: new Date().toISOString(),
      source: typeof window !== 'undefined' ? window.location.href : '/stats',
      platform: platformStatsData ?? null,
      platformMeta: platformStatsMeta ?? null,
      composition: compositionData ?? null,
      compositionMeta: (compositionData as { _meta?: Record<string, unknown> } | undefined)?._meta ?? null,
      analytics: analytics ?? null,
      codebase: data ?? null,
    }
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `laborforge-stats-${new Date().toISOString().slice(0, 10)}.json`
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
  }, [data, platformStatsData, platformStatsMeta, compositionData, analytics])

  if (isLoading && !data) {
    return <LoadingIndicator variant="route" message="Loading scale & provenance..." />
  }

  const unavailable = data && data.available === false

  const freshChip = (() => {
    if (!meta) return null
    if (meta.fresh === true) {
      return { label: 'Fresh — matches deploy', tone: 'var(--game-success)' }
    }
    if (meta.fresh === false) {
      return { label: 'Lags current deploy', tone: 'var(--game-warning)' }
    }
    return null
  })()

  const platformSnapshotChip = (() => {
    if (!platformStatsMeta) return null
    if (platformStatsMeta.source === 'snapshot' && platformStatsMeta.snapshot_at) {
      const ageMin = Math.max(0, Math.round((Date.now() - new Date(platformStatsMeta.snapshot_at).getTime()) / 60_000))
      return {
        label: ageMin <= 35 ? `Snapshot · ${ageMin}m ago` : `Snapshot · ${ageMin}m ago (stale)`,
        tone: ageMin <= 35 ? 'var(--game-success)' : 'var(--game-warning)',
      }
    }
    if (platformStatsMeta.source === 'live') {
      return { label: 'Live compute (no snapshot)', tone: 'var(--game-info)' }
    }
    return null
  })()

  const signalCards: Array<{ label: string; value: string; hint: string; accent: string }> = [
    {
      label: 'First-party code',
      value: compact(scale?.firstPartyCodeLines),
      hint: `${full(scale?.firstPartyCodeLines)} lines · ${full(scale?.files)} files`,
      accent: 'var(--game-primary)',
    },
    {
      label: 'Languages',
      value: (scale?.byLanguage?.length ?? 0).toLocaleString(),
      hint: scale?.byLanguage?.[0] ? `${scale.byLanguage[0].lang} leads` : 'source mix',
      accent: 'var(--game-secondary)',
    },
    {
      label: 'Age',
      value: provenance?.ageMonths != null ? `${provenance.ageMonths.toFixed(1)} mo` : '—',
      hint: `${full(provenance?.commits)} commits`,
      accent: 'var(--game-info)',
    },
    {
      label: 'Build cost (rough)',
      value: usdRange(trad?.usdLow, trad?.usdHigh),
      hint: `${full(trad?.personYearsLow)}–${full(trad?.personYearsHigh)} person-years`,
      accent: 'var(--game-success)',
    },
  ]

  // Live platform metric groups (quantities/inventory), self-skipping empties.
  const scaleGroupNodes = SCALE_GROUP_KEYS.map((key) => {
    const config = METRIC_GROUP_CONFIGS.find((c) => c.key === key)
    if (!config) return null
    if (key === 'costs' && !costsVisible) return null
    const metrics = getMetricsForGroup(platformMetrics, key)
    if (!metrics.length) return null
    const GroupIcon = config.icon
    return (
      <MetricGroupCard
        key={key}
        title={config.label}
        icon={<GroupIcon />}
        description={config.description}
        metrics={metrics}
      />
    )
  }).filter(Boolean)

  const hasPlatformData =
    (Boolean(platformStatsData) && (scaleGroupNodes.length > 0 || Boolean(compositionData))) ||
    Boolean(analytics?.available)

  return (
    <Box sx={{ py: { xs: 2, md: 3 } }}>
      <Container maxWidth="xl">
        <Stack spacing={2}>
          {/* Header */}
          <Box component={motion.div} initial={{ opacity: 0, y: -10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }}>
            <Stack direction="row" spacing={1} alignItems="center" justifyContent="space-between" flexWrap="wrap" useFlexGap>
              <Stack direction="row" spacing={1} alignItems="center">
                <StatsIcon sx={{ color: 'var(--game-primary)', filter: 'drop-shadow(0 0 8px var(--game-primary-glow))' }} />
                <Typography
                  variant="h4"
                  sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', textShadow: '0 0 20px var(--game-primary-glow)' }}
                >
                  Platform Stats
                </Typography>
              </Stack>
              <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                <GameTooltip title="Download the live platform + codebase stats on this page as a single JSON file.">
                  <Button
                    variant="outlined"
                    size="small"
                    startIcon={<DownloadIcon />}
                    onClick={handleExportJson}
                    sx={{
                      borderColor: 'var(--game-secondary)',
                      color: 'var(--game-secondary)',
                      '&:hover': { borderColor: 'var(--game-secondary)', backgroundColor: 'var(--game-surface-elevated)' },
                    }}
                  >
                    Export JSON
                  </Button>
                </GameTooltip>
                <Button
                  variant="outlined"
                  size="small"
                  startIcon={<HealthIcon />}
                  onClick={() => navigateWithIntent(navigate, '/status')}
                  sx={{
                    borderColor: 'var(--game-primary)',
                    color: 'var(--game-primary)',
                    '&:hover': { borderColor: 'var(--game-primary)', backgroundColor: 'rgba(0, 212, 255, 0.1)' },
                  }}
                >
                  Live health
                </Button>
              </Stack>
            </Stack>
            <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', fontFamily: 'var(--game-font-body)', mt: 0.5 }}>
              How much exists, how much it&apos;s doing, and how it was built — the platform&apos;s live scale alongside the first-party codebase behind it. Every number here is what a self-funded art project actually costs to run.{' '}
              <GameLearnMoreLink to={ABOUT_PROJECT_URL} agentAction="about-project">
                Learn more
              </GameLearnMoreLink>
            </Typography>
          </Box>

          {/* Platform — Live Activity & Inventory: live runtime data, promoted above the
              build-time codebase/provenance sections below. Shows independently of the
              codebase artifact (its own query), so it survives a missing stats build. */}
          {(platformStatsLoading || hasPlatformData) && (
            <Stack
              spacing={1.5}
              component={motion.div}
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.3, delay: 0.05 }}
            >
              <Box>
                <Stack direction="row" spacing={1.5} alignItems="center" flexWrap="wrap" useFlexGap>
                  <Box sx={{ color: 'var(--game-success)', display: 'flex', '& svg': { fontSize: 26, filter: 'drop-shadow(0 0 8px var(--game-success-glow))' } }}>
                    <InsightsIcon />
                  </Box>
                  <Typography
                    variant="h5"
                    sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', textShadow: '0 0 16px var(--game-success-glow)' }}
                  >
                    Platform Activity &amp; Inventory
                  </Typography>
                  {platformSnapshotChip ? (
                    <GameChip
                      label={platformSnapshotChip.label}
                      size="small"
                      sx={{ borderColor: platformSnapshotChip.tone, color: platformSnapshotChip.tone }}
                    />
                  ) : (
                    <Box
                      component={motion.div}
                      animate={{ opacity: [1, 0.35, 1] }}
                      transition={{ duration: 2, repeat: Infinity, ease: 'easeInOut' }}
                      sx={{ display: 'flex', alignItems: 'center', gap: 0.6 }}
                    >
                      <Box sx={{ width: 7, height: 7, borderRadius: '50%', bgcolor: 'var(--game-success)', boxShadow: '0 0 8px var(--game-success-glow)' }} />
                      <Typography variant="caption" sx={{ color: 'var(--game-success)', fontWeight: 700, letterSpacing: '0.12em', fontFamily: 'var(--game-font-heading)' }}>
                        LIVE
                      </Typography>
                    </Box>
                  )}
                </Stack>
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mt: 0.5 }}>
                  Runtime scale and inventory from the platform dashboard snapshot (refreshed about every 30 minutes). Costs, when shown, are still computed live. Build-time codebase figures are below; operational health is on the{' '}
                  <Box component="span" sx={{ color: 'var(--game-primary)', cursor: 'pointer', '&:hover': { textDecoration: 'underline' } }} onClick={() => navigateWithIntent(navigate, '/status')}>status page</Box>.
                </Typography>
              </Box>
              {platformStatsLoading && !platformStatsData ? (
                // Reserve the section's space with skeletons while the (slower) platform
                // stats load, so it fills in-place instead of popping in and shoving the
                // codebase sections below it down.
                <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, minmax(0, 1fr))', lg: 'repeat(3, minmax(0, 1fr))' }, gap: 2, alignItems: 'start' }}>
                  {[0, 1, 2, 3, 4, 5].map((i) => (
                    <MetricGroupCard key={`platform-skeleton-${i}`} title="" loading metrics={[]} />
                  ))}
                </Box>
              ) : (
                <>
                  {analytics?.available && (
                    <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'repeat(2, minmax(0, 1fr))' }, gap: 2, alignItems: 'start' }}>
                      <MetricGroupCard
                        title="Audience"
                        icon={<AudienceIcon />}
                        description={`Visitors & traffic — last ${analytics.window ?? '28d'}, via Google Analytics.`}
                        metrics={audienceMetrics}
                      />
                      {audienceTopPages.length > 0 && (
                        <BreakdownCard
                          title="Top pages"
                          icon={<ArticleIcon />}
                          description="Most-viewed pages in the window."
                          rows={audienceTopPages}
                        />
                      )}
                    </Box>
                  )}
                  {scaleGroupNodes.length > 0 && (
                    <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, minmax(0, 1fr))', lg: 'repeat(3, minmax(0, 1fr))' }, gap: 2, alignItems: 'start' }}>
                      {scaleGroupNodes}
                    </Box>
                  )}
                  {compositionData && (
                    <CompositionCard data={compositionData} variant="platform" loading={compositionLoading} />
                  )}
                </>
              )}
            </Stack>
          )}

          {error && !data ? <GameAlert severity="error">Failed to load codebase stats.</GameAlert> : null}

          {unavailable ? (
            <GameAlert severity="warning">
              {data?.reason || 'Codebase stats have not been generated for this build yet.'}
            </GameAlert>
          ) : null}

          {!unavailable && (
            <>
              {/* Scale & Provenance — section header for the build-time codebase breakdown below */}
              <Box>
                <Stack direction="row" spacing={1.5} alignItems="center" flexWrap="wrap" useFlexGap>
                  <Box sx={{ color: 'var(--game-primary)', display: 'flex', '& svg': { fontSize: 26, filter: 'drop-shadow(0 0 8px var(--game-primary-glow))' } }}>
                    <CodeIcon />
                  </Box>
                  <Typography
                    variant="h5"
                    sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', textShadow: '0 0 16px var(--game-primary-glow)' }}
                  >
                    Scale &amp; Provenance
                  </Typography>
                </Stack>
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mt: 0.5 }}>
                  Build-time stats for the first-party codebase behind the platform — how much exists, and how it was built.
                </Typography>
              </Box>
              {/* At a glance */}
              <Box component={motion.div} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3, delay: 0.08 }}>
                <Stack spacing={1.5}>
                  <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
                    <Typography variant="overline" sx={{ fontFamily: 'var(--game-font-heading)', letterSpacing: '0.12em', color: 'var(--game-text-secondary)' }}>
                      At a glance
                    </Typography>
                    {freshChip && (
                      <GameChip size="small" variant="outlined" label={freshChip.label} sx={{ borderColor: freshChip.tone, color: freshChip.tone, fontSize: '0.62rem', height: 20 }} />
                    )}
                  </Stack>
                  <Box sx={{ display: 'grid', gap: 1.5, gridTemplateColumns: { xs: '1fr', sm: 'repeat(2, minmax(0, 1fr))', lg: 'repeat(4, minmax(0, 1fr))' } }}>
                    {signalCards.map((signal) => (
                      <GameCard
                        key={signal.label}
                        variant="default"
                        size={PUBLIC_STATUS_DENSE_GAME_CARD_SIZE}
                        sx={{ ...publicStatusSignalCardInnerSx, borderTop: '2px solid', borderTopColor: signal.accent }}
                      >
                        <Stack spacing={0.4}>
                          <Typography variant="caption" sx={{ color: signal.accent }}>{signal.label}</Typography>
                          <Typography variant="h6" sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', lineHeight: 1.1 }}>
                            {signal.value}
                          </Typography>
                          <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>{signal.hint}</Typography>
                        </Stack>
                      </GameCard>
                    ))}
                  </Box>
                </Stack>
              </Box>

              <SectionDivider label="Scale & Complexity" />

              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'repeat(3, minmax(0, 1fr))' }, gap: 2, alignItems: 'start' }}>
                {/* Scale card (precise) */}
                <GameCard variant="default" size="lg" sx={{ p: 2, height: '100%' }}>
                  <Stack spacing={1.5}>
                    <Stack direction="row" spacing={1} alignItems="center">
                      <Box sx={{ color: 'var(--game-primary)', display: 'flex', '& svg': { fontSize: 20, filter: 'drop-shadow(0 0 4px var(--game-primary-glow))' } }}>
                        <CodeIcon />
                      </Box>
                      <Typography variant="subtitle1" sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)', fontWeight: 600 }}>
                        First-party code
                      </Typography>
                    </Stack>
                    <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', mt: -0.5 }}>
                      {meta?.countingBasis || 'Code lines, excluding blanks and comments.'}
                    </Typography>
                    <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />
                    <Stack spacing={1}>
                      {[
                        { label: 'Total code lines', value: full(scale?.firstPartyCodeLines), accent: true },
                        { label: 'Source', value: full(scale?.sourceLines) },
                        { label: 'Tests', value: full(scale?.testLines) },
                        { label: 'Test : source', value: scale?.testToSourceRatio != null ? `${scale.testToSourceRatio.toFixed(2)}×` : '—' },
                        { label: 'Files', value: full(scale?.files) },
                        { label: 'Complexity / kLOC', value: scale?.complexity?.perKloc != null ? scale.complexity.perKloc.toFixed(1) : '—' },
                      ].map((row) => (
                        <Stack key={row.label} direction="row" justifyContent="space-between" alignItems="center" sx={{ py: 0.4 }}>
                          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>{row.label}</Typography>
                          <Typography
                            variant={row.accent ? 'h6' : 'body2'}
                            sx={{ fontFamily: 'var(--game-font-display)', fontVariantNumeric: 'tabular-nums', color: 'var(--game-primary)', fontWeight: 600, lineHeight: 1 }}
                          >
                            {row.value}
                          </Typography>
                        </Stack>
                      ))}
                    </Stack>
                    {scale?.library?.measured && scale.library.codeLinesExcluded ? (
                      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', mt: 0.5 }}>
                        Excludes {compact(scale.library.codeLinesExcluded)} lines of third-party / vendored code.
                      </Typography>
                    ) : null}
                  </Stack>
                </GameCard>

                <MetricGroupCard
                  title="Structure"
                  icon={<StructureIcon />}
                  description="What the code is organized into (build-time scan)."
                  metrics={structureMetrics}
                />

                <MetricGroupCard
                  title="Dependencies"
                  icon={<DependenciesIcon />}
                  description="Declared third-party dependencies by ecosystem."
                  metrics={dependencyMetrics}
                />
              </Box>

              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'repeat(2, minmax(0, 1fr))' }, gap: 2, alignItems: 'start' }}>
                <BreakdownCard
                  title="By language"
                  icon={<LanguagesIcon />}
                  description="Share of first-party code lines."
                  rows={languageRows}
                />
                <BreakdownCard
                  title="By component"
                  icon={<ComponentsIcon />}
                  description="Top-level areas of the repository."
                  rows={componentRows}
                />
              </Box>

              <SectionDivider label="How This Was Built" />

              <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: 'repeat(2, minmax(0, 1fr))' }, gap: 2, alignItems: 'start' }}>
                <NarrativeCard
                  title="Provenance"
                  icon={<AutoAwesomeIcon />}
                  accent="var(--game-secondary)"
                  chips={[
                    { label: provenance?.aiAuthored ? 'AI-authored' : 'Mixed authorship' },
                    { label: `${full(provenance?.commits)} commits` },
                    provenance?.firstCommit ? { label: `since ${provenance.firstCommit}` } : { label: '' },
                  ].filter((c) => c.label)}
                  body={
                    provenance?.notes ||
                    'First-party application code is AI-authored, directed by a single person.'
                  }
                  footnote={
                    provenance
                      ? `First commit ${provenance.firstCommit ?? '—'} · latest ${provenance.latestCommit ?? '—'} · ${provenance.directAiCommits ?? 0} commits under a direct AI identity (a floor — most AI-assisted work is committed under the human's identity).`
                      : undefined
                  }
                />

                <NarrativeCard
                  title="Traditional-build equivalent"
                  icon={<PaidIcon />}
                  accent="var(--game-success)"
                  chips={[
                    { label: usdRange(trad?.usdLow, trad?.usdHigh), tone: 'var(--game-success)' },
                    { label: `${full(trad?.personYearsLow)}–${full(trad?.personYearsHigh)} person-years` },
                  ]}
                  body={
                    trad?.methodology ||
                    'A productivity-band estimate of what this volume of code would take to build conventionally.'
                  }
                  footnote="Order-of-magnitude, not a quote: it counts output volume, not whether the same value could be reached with less code."
                />
              </Box>

              {/* Methodology footer */}
              <GameCard variant="default" size={PUBLIC_STATUS_DENSE_GAME_CARD_SIZE} sx={{ p: 2 }}>
                <Stack spacing={1}>
                  <Typography variant="subtitle2" sx={{ fontFamily: 'var(--game-font-heading)', color: 'var(--game-text-primary)' }}>
                    Methodology
                  </Typography>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)', lineHeight: 1.6 }}>
                    {meta?.methodology ||
                      'First-party source is classified and split source-vs-test; libraries, vendored deps, and generated files are excluded.'}
                  </Typography>
                  <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap sx={{ pt: 0.5 }}>
                    <GameChip variant="outlined" size="small" label={`Generated by ${meta?.tool || 'codebase_stats.py'} (offline)`} sx={{ borderColor: 'var(--game-border-medium)', color: 'var(--game-text-secondary)' }} />
                    {meta?.commit && (
                      <GameTooltip title="The commit the stats were generated from.">
                        <GameChip variant="outlined" size="small" label={`commit ${meta.commit}`} sx={{ borderColor: 'var(--game-border-medium)', color: 'var(--game-text-secondary)', fontFamily: 'monospace' }} />
                      </GameTooltip>
                    )}
                    {meta?.generatedAt && (
                      <GameChip variant="outlined" size="small" label={`generated ${new Date(meta.generatedAt).toLocaleString()}`} sx={{ borderColor: 'var(--game-border-medium)', color: 'var(--game-text-secondary)' }} />
                    )}
                  </Stack>
                </Stack>
              </GameCard>
            </>
          )}
        </Stack>
      </Container>
    </Box>
  )
}
