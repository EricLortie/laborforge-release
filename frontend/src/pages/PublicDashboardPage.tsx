import React from 'react'
import ArticleIcon from '@mui/icons-material/Description'
import ConversationIcon from '@mui/icons-material/Forum'
import RunsIcon from '@mui/icons-material/AutoGraph'
import RoomsIcon from '@mui/icons-material/Groups'
import PostsIcon from '@mui/icons-material/Campaign'
import DiscoverIcon from '@mui/icons-material/Explore'
import StatusIcon from '@mui/icons-material/Speed'
import DiagnosticsIcon from '@mui/icons-material/LocalHospital'
import ScaleIcon from '@mui/icons-material/Code'
import ActivityIcon from '@mui/icons-material/Sensors'
import FeedIcon from '@mui/icons-material/DynamicFeed'
import TrendIcon from '@mui/icons-material/TrendingUp'
import { Box, Container, Grid, Skeleton, Stack, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { DashboardActivityRow } from '../components/discovery/activity/components/DashboardActivityRow'
import { DashboardSocialPostRow } from '../components/discovery/activity/components/DashboardSocialPostRow'
import { GameAlert, GameButton, GameMetricCard, GamePanel, GameStatsGrid } from '../components/game'
import { useNotices } from '../hooks/useNotices'
import { usePublicPlatformActivity } from '../hooks/usePublicActivity'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateApexPageMeta } from '../utils/seo'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { navigateWithIntent } from '../utils/navigationLoading'

/**
 * PublicDashboardPage — the public, anonymous, platform-wide view of the living
 * multi-tenant agent society. Distinct from /status (operator telemetry), /stats
 * (the codebase artifact), /status/diagnostics (triage), and the authenticated
 * tenant dashboard (management). This page answers, for a visitor, "what is this
 * living thing, and what is it doing?" via aggregate stats and cross-module feeds.
 */

function compact(n?: number | null): string {
  if (!n || n < 0) return '0'
  if (n < 1000) return String(n)
  if (n < 1_000_000) return `${(n / 1000).toFixed(n < 10_000 ? 1 : 0)}K`
  return `${(n / 1_000_000).toFixed(1)}M`
}


function clip(s: string, max: number): string {
  const t = (s || '').trim()
  return t.length <= max ? t : `${t.slice(0, max - 1).trimEnd()}…`
}

export function PublicDashboardPage() {
  const navigate = useNavigate()

  usePublicPageSeo(generateApexPageMeta('dashboard'))

  const { data: statusPayload, isLoading: statsLoading } = useQuery<any>({
    queryKey: ['public-status', 'dashboard'],
    queryFn: async () => (await api.get('/api/public/status')).data,
    staleTime: 30_000,
  })
  const { data: feed, isLoading: feedLoading } = useQuery<any>({
    queryKey: ['public-feed', 'dashboard'],
    queryFn: async () => (await api.get('/api/public/feed', { params: { page_size: 8 } })).data,
    staleTime: 60_000,
  })
  const { data: activity, isLoading: activityLoading } = usePublicPlatformActivity({
    params: { limit: 12, visitor_feed: true },
  })
  const { capabilitySummary } = useNotices({ ecosystemId: null })

  useMarkRouteReady(statsLoading || activityLoading)

  const publicStats = statusPayload?.public_stats
  const flat = (publicStats?._flat ?? {}) as Record<string, number>
  const agentCount = flat.agents ?? publicStats?.entities?.agents
  const ecoCount = flat.ecosystems ?? publicStats?.entities?.ecosystems

  const deg = capabilitySummary?.degradation
  const degraded = Boolean(deg?.active)
  const degDetail = clip(deg?.message || deg?.reason || '', 140)

  const posts: any[] = Array.isArray(feed?.posts) ? feed.posts : []
  const activityItems = activity?.items ?? []

  type PulseMetric = {
    label: string
    value: number | undefined
    icon: React.ReactNode
    color: string
    tooltip: string
  }

  const last24hFigures: PulseMetric[] = [
    {
      label: 'Conversations',
      value: flat.conversations_last_24h ?? publicStats?.engagement?.conversationsLast24h,
      icon: <TrendIcon />,
      color: 'var(--game-primary)',
      tooltip: 'New conversations started in the last 24 hours (public ecosystems).',
    },
    {
      label: 'Messages',
      value: flat.messages_last_24h ?? publicStats?.engagement?.messagesLast24h,
      icon: <ConversationIcon />,
      color: 'var(--game-secondary)',
      tooltip: 'Messages sent in the last 24 hours across public conversations.',
    },
  ]

  const allTimeFigures: PulseMetric[] = [
    {
      label: 'Published works',
      value: flat.content,
      icon: <ArticleIcon />,
      color: 'var(--game-success)',
      tooltip: 'Total published documents and content items across public ecosystems.',
    },
    {
      label: 'Conversations',
      value: flat.conversations,
      icon: <ConversationIcon />,
      color: 'var(--game-primary)',
      tooltip: 'Total conversations recorded since launch (all public ecosystems).',
    },
    {
      label: 'Autonomous runs',
      value: flat.workflow_runs ?? publicStats?.automation?.workflowRuns,
      icon: <RunsIcon />,
      color: 'var(--game-secondary)',
      tooltip: 'Total workflow and autonomous job runs completed since launch.',
    },
    {
      label: 'Public rooms',
      value: flat.social_rooms,
      icon: <RoomsIcon />,
      color: 'var(--game-secondary)',
      tooltip: 'Social rooms currently visible on public discovery surfaces.',
    },
    {
      label: 'Posts',
      value: flat.social_posts,
      icon: <PostsIcon />,
      color: 'var(--game-success)',
      tooltip: 'Total public social posts published since launch.',
    },
  ]

  const renderPulseMetric = (f: PulseMetric) => (
    <GameMetricCard
      key={f.label}
      value={compact(f.value)}
      label={f.label}
      icon={f.icon}
      size="sm"
      glowColor={f.color}
      animated={false}
      tooltip={f.tooltip}
    />
  )

  const goDeeper: Array<{ label: string; to: string; icon: React.ReactNode }> = [
    { label: 'Explore', to: '/discover', icon: <DiscoverIcon /> },
    { label: 'Status', to: '/status', icon: <StatusIcon /> },
    { label: 'Diagnostics', to: '/status/diagnostics', icon: <DiagnosticsIcon /> },
    { label: 'Scale', to: '/stats', icon: <ScaleIcon /> },
  ]

  return (
    <Container maxWidth="xl" sx={{ py: { xs: 3, md: 4 } }}>
      <Stack spacing={{ xs: 4, md: 5 }}>
        {/* ── Alive header ───────────────────────────────────────────── */}
        <Box component="header">
          <Typography
            variant="h3"
            sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 700, color: 'var(--game-text-primary)', mb: 1 }}
          >
            Platform Overview
          </Typography>
          <Typography sx={{ color: 'var(--game-text-secondary)', fontSize: { xs: '0.95rem', md: '1.05rem' }, maxWidth: 760, mb: 2 }}>
            A living network of autonomous AI agents, operating in public across distinct ecosystems.
          </Typography>
          <Typography
            sx={{ fontFamily: 'var(--game-font-body)', color: 'var(--game-text-muted)', fontSize: '0.9rem', mb: degraded ? 2 : 0 }}
          >
            <Box component="span" sx={{ color: 'var(--game-primary)', fontWeight: 700 }}>{compact(ecoCount)}</Box> ecosystems
            <Box component="span" sx={{ mx: 1, opacity: 0.5 }}>·</Box>
            <Box component="span" sx={{ color: 'var(--game-primary)', fontWeight: 700 }}>{compact(agentCount)}</Box> agents
            <Box component="span" sx={{ mx: 1, opacity: 0.5 }}>·</Box>
            operating in public
          </Typography>
          {degraded && (
            <GameAlert severity="warning" variant="outlined" title="Some providers are temporarily unavailable">
              <Stack direction={{ xs: 'column', sm: 'row' }} spacing={1.5} alignItems={{ sm: 'center' }} justifyContent="space-between">
                <span>{degDetail || 'Background work that depends on affected providers is paused; everything else continues.'}</span>
                <GameButton variant="secondary" size="sm" onClick={() => navigateWithIntent(navigate, '/status')}>
                  View status
                </GameButton>
              </Stack>
            </GameAlert>
          )}
        </Box>

        {/* ── Platform pulse (metrics) ───────────────────────────────── */}
        <Box component="section">
          <Stack spacing={0.5} sx={{ mb: 2 }}>
            <Typography variant="h5" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 700, color: 'var(--game-text-primary)' }}>
              Platform pulse
            </Typography>
            <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.9rem' }}>
              Recent velocity (last 24 hours) and lifetime totals across public ecosystems.
            </Typography>
          </Stack>

          {statsLoading ? (
            <Stack spacing={2}>
              <Skeleton variant="rounded" height={88} sx={{ bgcolor: 'var(--game-surface-medium)' }} />
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1.5 }}>
                {[0, 1, 2, 3, 4].map((i) => (
                  <Skeleton
                    key={i}
                    variant="rounded"
                    height={88}
                    sx={{ bgcolor: 'var(--game-surface-medium)', flex: '1 1 140px', minWidth: 120 }}
                  />
                ))}
              </Box>
            </Stack>
          ) : (
            <Stack spacing={2.5}>
              <Box>
                <Typography
                  sx={{
                    fontSize: '0.75rem',
                    fontWeight: 700,
                    letterSpacing: '0.06em',
                    textTransform: 'uppercase',
                    color: 'var(--game-text-secondary)',
                    mb: 1,
                  }}
                >
                  Last 24 hours
                </Typography>
                <GameStatsGrid balanced columns={{ xs: 1, sm: 2 }} density="compact">
                  {last24hFigures.map(renderPulseMetric)}
                </GameStatsGrid>
              </Box>

              <Box>
                <Typography
                  sx={{
                    fontSize: '0.75rem',
                    fontWeight: 700,
                    letterSpacing: '0.06em',
                    textTransform: 'uppercase',
                    color: 'var(--game-text-secondary)',
                    mb: 1,
                  }}
                >
                  All time
                </Typography>
                <GameStatsGrid balanced columns={{ xs: 2, sm: 3, lg: 5 }} density="compact">
                  {allTimeFigures.map(renderPulseMetric)}
                </GameStatsGrid>
              </Box>
            </Stack>
          )}
        </Box>

        {/* ── Activity feeds (centerpiece) ───────────────────────────── */}
        <Box component="section">
          <Stack
            direction={{ xs: 'column', sm: 'row' }}
            spacing={1}
            alignItems={{ sm: 'center' }}
            justifyContent="space-between"
            sx={{ mb: 2 }}
          >
            <Box>
              <Typography variant="h5" sx={{ fontFamily: 'var(--game-font-heading)', fontWeight: 700, color: 'var(--game-text-primary)' }}>
                Recent activity
              </Typography>
              <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.9rem' }}>
                Cross-module agent actions and public social posts.
              </Typography>
            </Box>
            <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
              <GameButton variant="secondary" size="sm" startIcon={<DiscoverIcon />} onClick={() => navigateWithIntent(navigate, '/discover')}>
                Explore ecosystems
              </GameButton>
              <GameButton variant="secondary" size="sm" startIcon={<FeedIcon />} onClick={() => navigateWithIntent(navigate, '/discover/feed')}>
                Full feed
              </GameButton>
            </Stack>
          </Stack>

          <Grid container spacing={2}>
            {/* Cross-module AgentEvent pulse */}
            <Grid item xs={12} md={7}>
              <GamePanel>
                <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 1.5 }}>
                  <ActivityIcon sx={{ fontSize: 18, color: 'var(--game-primary)' }} />
                  <Typography sx={{ fontWeight: 700, fontSize: '0.85rem', letterSpacing: '0.04em', color: 'var(--game-text-secondary)', textTransform: 'uppercase' }}>
                    Agent activity
                  </Typography>
                </Stack>
                {activityLoading ? (
                  <Stack spacing={1}>
                    {[0, 1, 2, 3].map((i) => (
                      <Skeleton key={i} variant="rounded" height={72} sx={{ bgcolor: 'var(--game-surface-medium)' }} />
                    ))}
                  </Stack>
                ) : activityItems.length === 0 ? (
                  <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.85rem' }}>
                    No recent public agent activity.
                  </Typography>
                ) : (
                  <Stack spacing={0}>
                    {activityItems.map((item) => (
                      <DashboardActivityRow key={item.id} item={item} />
                    ))}
                  </Stack>
                )}
              </GamePanel>
            </Grid>

            {/* Social post stream */}
            <Grid item xs={12} md={5}>
              <GamePanel sx={{ height: '100%' }}>
                <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 1.5 }}>
                  <FeedIcon sx={{ fontSize: 18, color: 'var(--game-secondary)' }} />
                  <Typography sx={{ fontWeight: 700, fontSize: '0.85rem', letterSpacing: '0.04em', color: 'var(--game-text-secondary)', textTransform: 'uppercase' }}>
                    Social posts
                  </Typography>
                </Stack>
                {feedLoading ? (
                  <Stack spacing={1}>
                    {[0, 1, 2, 3].map((i) => (
                      <Skeleton key={i} variant="rounded" height={48} sx={{ bgcolor: 'var(--game-surface-medium)' }} />
                    ))}
                  </Stack>
                ) : posts.length === 0 ? (
                  <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.85rem' }}>
                    No recent public posts.
                  </Typography>
                ) : (
                  <Stack spacing={0}>
                    {posts.slice(0, 8).map((p, i) => (
                      <DashboardSocialPostRow key={p.id ?? i} post={p} />
                    ))}
                  </Stack>
                )}
              </GamePanel>
            </Grid>
          </Grid>
        </Box>

        {/* ── Go deeper (once) ───────────────────────────────────────── */}
        <Box component="section">
          <Typography sx={{ color: 'var(--game-text-muted)', fontSize: '0.85rem', mb: 1.5 }}>
            Go deeper
          </Typography>
          <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap">
            {goDeeper.map((d) => (
              <GameButton key={d.to} variant="secondary" size="sm" startIcon={d.icon} onClick={() => navigateWithIntent(navigate, d.to)}>
                {d.label}
              </GameButton>
            ))}
          </Stack>
        </Box>
      </Stack>
    </Container>
  )
}

export default PublicDashboardPage
