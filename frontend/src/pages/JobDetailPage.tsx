import React, { useMemo } from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import BuildIcon from '@mui/icons-material/Build'
import CategoryIcon from '@mui/icons-material/Category'
import CheckCircleIcon from '@mui/icons-material/CheckCircle'
import DownloadIcon from '@mui/icons-material/Download'
import ExtensionIcon from '@mui/icons-material/Extension'
import HubIcon from '@mui/icons-material/Hub'
import ScheduleIcon from '@mui/icons-material/Schedule'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import WorkIcon from '@mui/icons-material/Work'
import {
  Box,
  Container,
  Divider,
  Grid,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { CardSkeleton, PublicErrorState } from '../components/common'
import {
  DISCOVER_PAGE_CONTAINER_SX,
} from '../components/discover'
import { DiscoverDetailHeader } from '../components/discover/DiscoverShared'
import { GameButton, GameCard, GameChip } from '../components/game'
import SubscriptionMenu from '../components/social/SubscriptionMenu'
import { getJobCategoryColor } from '../types/jobs'
import { navigateWithIntent } from '../utils/navigationLoading'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverErrorMeta, generateJobMeta } from '../utils/seo'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { useWebMCP } from '../webmcp'
/**
 * JobDetailPage
 *
 * Public-facing page for viewing job template details.
 * Shows job metadata, capabilities, tools, scheduled tasks, and install stats.
 */

interface JobDetail {
  id: number
  slug: string
  display_name: string
  description: string | null
  category: string
  visibility: string
  icon: string | null
  key_points: string[]
  version: string
  provides_capabilities: string[]
  requires_capabilities: string[]
  provides_tools: string[]
  required_mcp_servers: string[]
  scheduled_tasks: Array<{
    name: string
    description?: string
    schedule?: string
    cron_expression?: string
  }>
  tasks_count: number
  tools_count: number
  install_count: number
  agent_count: number
  ecosystem_count: number
  created_at: string | null
  updated_at: string | null
  summary: {
    title: string
    summary: string
    key_points: string[]
    tags: string[]
  } | null
}

export function JobDetailPage() {
  useWebMCP('discover-jobs')
  const { jobSlug } = useParams<{ jobSlug: string }>()
  const navigate = useNavigate()

  // Fetch job details
  const { data: job, isLoading, error } = useQuery<JobDetail>({
    queryKey: ['public-job-detail', jobSlug],
    queryFn: async () => {
      const response = await api.get(`/api/public/jobs/${jobSlug}`)
      return response.data
    },
    enabled: !!jobSlug,
  })
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading)

  const pageMeta = useMemo(() => {
    if (job) return generateJobMeta(job)
    if (error) return generateDiscoverErrorMeta({ resourceLabel: 'job', error })
    return null
  }, [job, error])
  usePublicPageSeo(pageMeta)

  if (isLoading) {
    return (
      <Container maxWidth="lg" sx={DISCOVER_PAGE_CONTAINER_SX}>
        <CardSkeleton height={400} />
      </Container>
    )
  }

  if (error || !job) {
    return (
      <Container maxWidth="lg" sx={DISCOVER_PAGE_CONTAINER_SX}>
        <PublicErrorState
          title="Job Not Found"
          message="The job you're looking for doesn't exist or isn't publicly available."
          action={{
            label: 'Browse Jobs',
            onClick: () => navigateWithIntent(navigate, '/discover/jobs'),
          }}
        />
      </Container>
    )
  }

  const categoryColor = getJobCategoryColor(job.category)

  return (
    <Container maxWidth="lg" sx={DISCOVER_PAGE_CONTAINER_SX}>
      <DiscoverDetailHeader
        title={job.display_name}
        description={job.summary?.summary || job.description || 'Public job template.'}
        icon={<WorkIcon />}
        backLabel="Back to Jobs"
        onBack={() => navigateWithIntent(navigate, '/discover/jobs')}
        breadcrumbs={[
          { label: 'Discover', href: '/discover' },
          { label: 'Jobs', href: '/discover/jobs' },
          { label: job.display_name },
        ]}
        meta={
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
            <GameChip
              label={job.category}
              size="small"
              sx={{
                bgcolor: `${categoryColor}20`,
                color: categoryColor,
                fontWeight: 600,
                textTransform: 'capitalize',
              }}
            />
            <Typography
              variant="body2"
              sx={{ color: 'var(--game-text-muted)', fontFamily: 'var(--game-font-body)' }}
            >
              v{job.version} • {job.slug}
            </Typography>
          </Box>
        }
      />

      {/* Header Card */}
      <GameCard variant="default" sx={{ mb: 3 }}>
        <Box sx={{ p: 3 }}>
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 2, mb: 2 }}>
            <Box
              sx={{
                width: 64,
                height: 64,
                borderRadius: 2,
                bgcolor: `${categoryColor}20`,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <WorkIcon sx={{ fontSize: 32, color: categoryColor }} />
            </Box>
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography
                variant="h6"
                sx={{
                  fontFamily: 'var(--game-font-heading)',
                  fontWeight: 700,
                  color: 'var(--game-text-primary)',
                  mb: 0.5,
                }}
              >
                Package Overview
              </Typography>
              <Typography
                variant="body2"
                sx={{ color: 'var(--game-text-secondary)', fontFamily: 'var(--game-font-body)' }}
              >
                Capabilities, tools, and runtime footprint for this job template.
              </Typography>
            </Box>
            <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 0.75 }}>
              <SubscriptionMenu
                targetScopeType="job_template"
                targetScopeId={job.id}
                label="Subscribe"
              />
              <Typography variant="caption" sx={{ maxWidth: 220, textAlign: 'right', color: 'var(--game-text-muted)' }}>
                Subscribe to template updates, installs, and lifecycle changes.
              </Typography>
            </Box>
          </Box>

          {/* Key Points */}
          {job.key_points.length > 0 && (
            <Box sx={{ mb: 3 }}>
              <Typography
                variant="subtitle2"
                sx={{
                  color: 'var(--game-text-primary)',
                  fontFamily: 'var(--game-font-heading)',
                  mb: 1,
                }}
              >
                Key Features
              </Typography>
              <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1 }}>
                {job.key_points.map((point, i) => (
                  <GameChip
                    key={i}
                    icon={<CheckCircleIcon sx={{ fontSize: 14 }} />}
                    label={point}
                    size="small"
                    sx={{
                      bgcolor: 'rgba(0, 255, 136, 0.1)',
                      color: 'var(--game-success)',
                      '& .MuiChip-icon': { color: 'var(--game-success)' },
                    }}
                  />
                ))}
              </Box>
            </Box>
          )}

          {/* Stats Row */}
          <Grid container spacing={2}>
            <Grid item xs={6} sm={3}>
              <Box sx={{ textAlign: 'center', p: 2, bgcolor: 'var(--game-surface-dark)', borderRadius: 1 }}>
                <DownloadIcon sx={{ color: 'var(--game-primary)', fontSize: 24, mb: 0.5 }} />
                <Typography
                  variant="h5"
                  sx={{ fontFamily: 'var(--game-font-display)', color: 'var(--game-text-primary)' }}
                >
                  {job.install_count}
                </Typography>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Installs
                </Typography>
              </Box>
            </Grid>
            <Grid item xs={6} sm={3}>
              <Box sx={{ textAlign: 'center', p: 2, bgcolor: 'var(--game-surface-dark)', borderRadius: 1 }}>
                <SmartToyIcon sx={{ color: 'var(--game-success)', fontSize: 24, mb: 0.5 }} />
                <Typography
                  variant="h5"
                  sx={{ fontFamily: 'var(--game-font-display)', color: 'var(--game-text-primary)' }}
                >
                  {job.agent_count}
                </Typography>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Agents
                </Typography>
              </Box>
            </Grid>
            <Grid item xs={6} sm={3}>
              <Box sx={{ textAlign: 'center', p: 2, bgcolor: 'var(--game-surface-dark)', borderRadius: 1 }}>
                <BuildIcon sx={{ color: 'var(--game-warning)', fontSize: 24, mb: 0.5 }} />
                <Typography
                  variant="h5"
                  sx={{ fontFamily: 'var(--game-font-display)', color: 'var(--game-text-primary)' }}
                >
                  {job.tools_count}
                </Typography>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Tools
                </Typography>
              </Box>
            </Grid>
            <Grid item xs={6} sm={3}>
              <Box sx={{ textAlign: 'center', p: 2, bgcolor: 'var(--game-surface-dark)', borderRadius: 1 }}>
                <ScheduleIcon sx={{ color: 'var(--game-secondary)', fontSize: 24, mb: 0.5 }} />
                <Typography
                  variant="h5"
                  sx={{ fontFamily: 'var(--game-font-display)', color: 'var(--game-text-primary)' }}
                >
                  {job.tasks_count}
                </Typography>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  Scheduled Tasks
                </Typography>
              </Box>
            </Grid>
          </Grid>
        </Box>
      </GameCard>

      <Grid container spacing={3}>
        {/* Tools */}
        {job.provides_tools.length > 0 && (
          <Grid item xs={12} md={6}>
            <GameCard variant="default" sx={{ height: '100%' }}>
              <Box sx={{ p: 3 }}>
                <Typography
                  variant="h6"
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    color: 'var(--game-text-primary)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 1,
                    mb: 2,
                  }}
                >
                  <BuildIcon sx={{ color: 'var(--game-warning)' }} />
                  Provided Tools
                </Typography>
                <List dense>
                  {job.provides_tools.map((tool, i) => (
                    <ListItem key={i} disablePadding sx={{ py: 0.5 }}>
                      <ListItemIcon sx={{ minWidth: 28 }}>
                        <CheckCircleIcon sx={{ fontSize: 16, color: 'var(--game-success)' }} />
                      </ListItemIcon>
                      <ListItemText
                        primary={tool}
                        primaryTypographyProps={{
                          variant: 'body2',
                          sx: { color: 'var(--game-text-primary)', fontFamily: 'monospace' },
                        }}
                      />
                    </ListItem>
                  ))}
                </List>
              </Box>
            </GameCard>
          </Grid>
        )}

        {/* Scheduled Tasks */}
        {job.scheduled_tasks.length > 0 && (
          <Grid item xs={12} md={6}>
            <GameCard variant="default" sx={{ height: '100%' }}>
              <Box sx={{ p: 3 }}>
                <Typography
                  variant="h6"
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    color: 'var(--game-text-primary)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 1,
                    mb: 2,
                  }}
                >
                  <ScheduleIcon sx={{ color: 'var(--game-secondary)' }} />
                  Scheduled Tasks
                </Typography>
                <List dense>
                  {job.scheduled_tasks.map((task, i) => (
                    <ListItem key={i} disablePadding sx={{ py: 0.75 }}>
                      <ListItemText
                        primary={task.name}
                        secondary={task.description || task.schedule || task.cron_expression}
                        primaryTypographyProps={{
                          variant: 'body2',
                          sx: { color: 'var(--game-text-primary)', fontWeight: 600 },
                        }}
                        secondaryTypographyProps={{
                          variant: 'caption',
                          sx: { color: 'var(--game-text-muted)' },
                        }}
                      />
                    </ListItem>
                  ))}
                </List>
              </Box>
            </GameCard>
          </Grid>
        )}

        {/* Capabilities */}
        {(job.provides_capabilities.length > 0 || job.requires_capabilities.length > 0) && (
          <Grid item xs={12} md={6}>
            <GameCard variant="default" sx={{ height: '100%' }}>
              <Box sx={{ p: 3 }}>
                <Typography
                  variant="h6"
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    color: 'var(--game-text-primary)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 1,
                    mb: 2,
                  }}
                >
                  <CategoryIcon sx={{ color: 'var(--game-primary)' }} />
                  Capabilities
                </Typography>

                {job.provides_capabilities.length > 0 && (
                  <Box sx={{ mb: 2 }}>
                    <Typography
                      variant="caption"
                      sx={{ color: 'var(--game-text-muted)', display: 'block', mb: 1 }}
                    >
                      Provides
                    </Typography>
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                      {job.provides_capabilities.map((cap, i) => (
                        <GameChip
                          key={i}
                          label={cap}
                          size="small"
                          sx={{
                            bgcolor: 'rgba(0, 255, 136, 0.1)',
                            color: 'var(--game-success)',
                            fontSize: '0.7rem',
                          }}
                        />
                      ))}
                    </Box>
                  </Box>
                )}

                {job.requires_capabilities.length > 0 && (
                  <Box>
                    <Typography
                      variant="caption"
                      sx={{ color: 'var(--game-text-muted)', display: 'block', mb: 1 }}
                    >
                      Requires
                    </Typography>
                    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                      {job.requires_capabilities.map((cap, i) => (
                        <GameChip
                          key={i}
                          label={cap}
                          size="small"
                          sx={{
                            bgcolor: 'rgba(255, 170, 0, 0.1)',
                            color: 'var(--game-warning)',
                            fontSize: '0.7rem',
                          }}
                        />
                      ))}
                    </Box>
                  </Box>
                )}
              </Box>
            </GameCard>
          </Grid>
        )}

        {/* MCP Servers */}
        {job.required_mcp_servers.length > 0 && (
          <Grid item xs={12} md={6}>
            <GameCard variant="default" sx={{ height: '100%' }}>
              <Box sx={{ p: 3 }}>
                <Typography
                  variant="h6"
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    color: 'var(--game-text-primary)',
                    display: 'flex',
                    alignItems: 'center',
                    gap: 1,
                    mb: 2,
                  }}
                >
                  <ExtensionIcon sx={{ color: 'var(--game-secondary)' }} />
                  Required MCP Servers
                </Typography>
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                  {job.required_mcp_servers.map((server, i) => (
                    <GameChip
                      key={i}
                      label={server}
                      size="small"
                      sx={{
                        bgcolor: 'rgba(255, 0, 255, 0.1)',
                        color: 'var(--game-secondary)',
                        fontSize: '0.7rem',
                      }}
                    />
                  ))}
                </Box>
              </Box>
            </GameCard>
          </Grid>
        )}
      </Grid>
    </Container>
  )
}
