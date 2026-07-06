import React, { Suspense, useMemo, useState } from 'react'
import ArrowBack from '@mui/icons-material/ArrowBack'
import BugReport from '@mui/icons-material/BugReport'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Description from '@mui/icons-material/Description'
import Folder from '@mui/icons-material/Folder'
import NavigateNext from '@mui/icons-material/NavigateNext'
import RocketLaunch from '@mui/icons-material/RocketLaunch'
import Settings from '@mui/icons-material/Settings'
import {
  Alert,
  Box,
  Container,
  Grid,
  Stack,
  Typography
} from '@mui/material'
import { keepPreviousData, useSuspenseQuery } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../../api'
import { EmptyState } from '../../components/common'
import {
  DISCOVER_PAGE_CONTAINER_SX,
  DISCOVER_SECTION_SX,
} from '../../components/discover'
import {
  DiscoverDetailHeader,
  DiscoverResultsToolbar,
} from '../../components/discover/DiscoverShared'
import type { PublicProject } from '../../components/discovery'
import {
  GameCard,
  GameChip,
  GamePaginationControls,
  GameSearchFilterPanel,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../../components/game'
import { navigateWithIntent } from '../../utils/navigationLoading'
import IssueWatchButton from '../../components/social/IssueWatchButton'
import { DiscoverPageSkeleton } from '../../components/skeletons'
import { usePublicPageSeo } from '../../hooks/usePublicPageSeo'
import { generateProjectMeta } from '../../utils/seo'
import { useWebMCP } from '../../webmcp'
/**
 * PublicProjectDetailPage
 *
 * Public view of a specific project showing its details and issues.
 */

// Direct imports

// =============================================================================
// TYPES
// =============================================================================

interface PublicLabel {
  id: number
  name: string
  color?: string | null
}

interface PublicIssue {
  id: number
  identifier: string
  title: string
  description?: string | null
  status: string
  priority: string
  issue_type: string
  labels: PublicLabel[]
  comment_count: number
  created_at: string
  updated_at: string
}

interface PublicProjectDetail extends PublicProject {
  labels: PublicLabel[]
  status_counts: Record<string, number>
}

interface PublicIssuesResponse {
  total: number
  skip: number
  limit: number
  project: {
    id: number
    key: string
    name: string
  }
  results: PublicIssue[]
}

// =============================================================================
// CONSTANTS
// =============================================================================

const STATUS_OPTIONS = [
  { value: '', label: 'All Statuses' },
  { value: 'backlog', label: 'Backlog' },
  { value: 'todo', label: 'To Do' },
  { value: 'in_progress', label: 'In Progress' },
  { value: 'in_review', label: 'In Review' },
  { value: 'done', label: 'Done' },
  { value: 'cancelled', label: 'Cancelled' },
]

const PRIORITY_OPTIONS = [
  { value: '', label: 'All Priorities' },
  { value: 'urgent', label: 'Urgent' },
  { value: 'high', label: 'High' },
  { value: 'medium', label: 'Medium' },
  { value: 'low', label: 'Low' },
  { value: 'none', label: 'None' },
]

const iconMap: Record<string, React.ElementType> = {
  rocket: RocketLaunch,
  settings: Settings,
  book: Description,
  folder: Folder,
  bug: BugReport,
  check: CheckCircle,
}

function getProjectIcon(icon?: string | null): React.ElementType {
  if (!icon) return Folder
  return iconMap[icon.toLowerCase()] || Folder
}

function getStatusColor(status: string): string {
  switch (status) {
    case 'backlog': return 'var(--game-text-muted)'
    case 'todo': return 'var(--game-primary)'
    case 'in_progress': return 'var(--game-warning)'
    case 'in_review': return 'var(--game-accent)'
    case 'done': return 'var(--game-success)'
    case 'cancelled': return 'var(--game-error)'
    default: return 'var(--game-text-secondary)'
  }
}

function getPriorityColor(priority: string): string {
  switch (priority) {
    case 'urgent': return '#dc2626'
    case 'high': return '#f59e0b'
    case 'medium': return '#3b82f6'
    case 'low': return '#6b7280'
    default: return 'var(--game-text-muted)'
  }
}

// =============================================================================
// ISSUE CARD COMPONENT
// =============================================================================

function IssueCard({ issue, projectId }: { issue: PublicIssue; projectId: number }) {
  const navigate = useNavigate()
  const { projectKey } = useParams<{ projectKey: string }>()

  return (
    <GameCard
      variant="default"
      size="sm"
      interactive
      glowIntensity="subtle"
      onClick={() => navigateWithIntent(navigate, `/discover/projects/${projectKey}/issues/${issue.identifier}`)}
      sx={{ cursor: 'pointer' }}
    >
      <Box sx={{ p: 2 }}>
        {/* Header */}
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
          <Typography
            variant="caption"
            sx={{
              fontFamily: 'monospace',
              color: 'var(--game-primary)',
              fontWeight: 600,
            }}
          >
            {issue.identifier}
          </Typography>
          <Box sx={{ display: 'flex', gap: 0.5 }}>
            <GameChip
              label={issue.status.replace('_', ' ')}
              size="small"
              sx={{
                height: 18,
                fontSize: '0.6rem',
                fontWeight: 600,
                textTransform: 'uppercase',
                bgcolor: `${getStatusColor(issue.status)}20`,
                color: getStatusColor(issue.status),
                border: `1px solid ${getStatusColor(issue.status)}40`,
              }}
            />
            <GameChip
              label={issue.priority}
              size="small"
              sx={{
                height: 18,
                fontSize: '0.6rem',
                fontWeight: 600,
                textTransform: 'uppercase',
                bgcolor: `${getPriorityColor(issue.priority)}20`,
                color: getPriorityColor(issue.priority),
                border: `1px solid ${getPriorityColor(issue.priority)}40`,
              }}
            />
          </Box>
        </Box>

        {/* Title */}
        <Typography
          variant="subtitle1"
          sx={{
            fontWeight: 600,
            fontSize: '0.95rem',
            lineHeight: 1.3,
            color: 'var(--game-text-primary)',
            mb: 1,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
          }}
        >
          {issue.title}
        </Typography>

        {/* Labels */}
        {issue.labels.length > 0 && (
          <Stack direction="row" spacing={0.5} sx={{ flexWrap: 'wrap', gap: 0.5, mb: 1 }}>
            {issue.labels.slice(0, 3).map((label) => (
              <GameChip
                key={label.id}
                label={label.name}
                size="small"
                sx={{
                  height: 18,
                  fontSize: '0.6rem',
                  bgcolor: `${label.color || '#6b7280'}20`,
                  color: label.color || 'var(--game-text-secondary)',
                  border: `1px solid ${label.color || '#6b7280'}40`,
                }}
              />
            ))}
            {issue.labels.length > 3 && (
              <GameChip
                label={`+${issue.labels.length - 3}`}
                size="small"
                sx={{
                  height: 18,
                  fontSize: '0.6rem',
                  bgcolor: 'var(--game-surface-medium)',
                  color: 'var(--game-text-muted)',
                }}
              />
            )}
          </Stack>
        )}

        {/* Meta */}
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              {issue.issue_type}
            </Typography>
            {issue.comment_count > 0 && (
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                {issue.comment_count} comment{issue.comment_count !== 1 ? 's' : ''}
              </Typography>
            )}
          </Box>
          <IssueWatchButton projectId={projectId} issueId={issue.id} />
        </Box>
      </Box>
    </GameCard>
  )
}

// =============================================================================
// MAIN COMPONENT
// =============================================================================

/**
 * PublicProjectDetailPage - Wrapper with Suspense boundary
 */
export function PublicProjectDetailPage() {
  useWebMCP('project-detail')
  const { projectKey } = useParams<{ projectKey: string }>()

  if (!projectKey) {
    return (
      <Container maxWidth="xl" sx={{ py: 4 }}>
        <Alert severity="error">No project key provided</Alert>
      </Container>
    )
  }

  return (
    <Suspense fallback={<DiscoverPageSkeleton />}>
      <PublicProjectDetailContent projectKey={projectKey} />
    </Suspense>
  )
}

/**
 * PublicProjectDetailContent - Main content using useSuspenseQuery
 */
function PublicProjectDetailContent({ projectKey }: { projectKey: string }) {
  const navigate = useNavigate()
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [priorityFilter, setPriorityFilter] = useState('')
  const [page, setPage] = useState(0)
  const pageSize = 20

  // Fetch project details - useSuspenseQuery
  const { data: project } = useSuspenseQuery<PublicProjectDetail>({
    queryKey: ['public-project', projectKey],
    queryFn: async () => {
      const response = await api.get(`/api/public/projects/${projectKey}`)
      return response.data
    },
  })

  // Fetch project issues - useSuspenseQuery with keepPreviousData for smooth filter transitions
  const { data: issuesData } = useSuspenseQuery<PublicIssuesResponse>({
    queryKey: ['public-project-issues', projectKey, searchQuery, statusFilter, priorityFilter, page],
    queryFn: async () => {
      const params = new URLSearchParams({
        skip: String(page * pageSize),
        limit: String(pageSize),
      })

      if (searchQuery) params.append('q', searchQuery)
      if (statusFilter) params.append('status', statusFilter)
      if (priorityFilter) params.append('priority', priorityFilter)

      const response = await api.get(`/api/public/projects/${projectKey}/issues?${params}`)
      return response.data
    },
    placeholderData: keepPreviousData,
  })

  const pageMeta = useMemo(() => {
    if (!project) return null
    return generateProjectMeta({
      project_key: project.key,
      name: project.name,
      description: project.description,
    })
  }, [project])
  usePublicPageSeo(pageMeta)

  const hasActiveFilters = searchQuery.trim() || statusFilter || priorityFilter

  const handleResetFilters = () => {
    setSearchQuery('')
    setStatusFilter('')
    setPriorityFilter('')
    setPage(0)
  }

  const totalPages = issuesData ? Math.ceil(issuesData.total / pageSize) : 0

  const ProjectIcon = getProjectIcon(project.icon)
  const projectColor = project.color || '#3b82f6'

  return (
    <Container maxWidth="xl" sx={DISCOVER_PAGE_CONTAINER_SX}>
      {/* Breadcrumbs */}
      <DiscoverDetailHeader
        title={project.name}
        description={project.description || 'Public project roadmap and issue tracker.'}
        icon={<ProjectIcon />}
        backLabel="Back to Projects"
        onBack={() => navigateWithIntent(navigate, '/discover/projects')}
        breadcrumbs={[
          { label: 'Discover', href: '/discover' },
          { label: 'Projects', href: '/discover/projects' },
          { label: project.key || projectKey },
        ]}
        meta={
          <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
            <GameChip
              label={project.key}
              size="small"
              sx={{
                height: 24,
                fontSize: '0.75rem',
                fontWeight: 700,
                bgcolor: `${projectColor}20`,
                color: projectColor,
                border: `1px solid ${projectColor}`,
              }}
            />
            <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
              {project.ecosystem.name}
            </Typography>
          </Stack>
        }
      />

      {/* Project Header */}
      <GameCard
        variant="elevated"
        size="md"
        glowIntensity="medium"
        glowColor={projectColor}
        cornerAccents
        sx={{ mb: { xs: 4, sm: 5 } }}
      >
        <Box sx={{ p: 3 }}>
          <Typography
            variant="h6"
            sx={{
              mb: 2,
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
            }}
          >
            Status Overview
          </Typography>
          <Grid container spacing={2}>
            {Object.entries(project.status_counts).map(([status, count]) => (
              <Grid item xs={6} sm={4} md={2} key={status}>
                <Box
                  sx={{
                    p: 1.5,
                    borderRadius: 1,
                    bgcolor: 'var(--game-surface-medium)',
                    border: '1px solid var(--game-border-subtle)',
                    textAlign: 'center',
                  }}
                >
                  <Typography
                    variant="h5"
                    sx={{
                      fontWeight: 700,
                      color: getStatusColor(status),
                      fontFamily: 'var(--game-font-display)',
                    }}
                  >
                    {count}
                  </Typography>
                  <Typography
                    variant="caption"
                    sx={{
                      color: 'var(--game-text-muted)',
                      textTransform: 'capitalize',
                    }}
                  >
                    {status.replace('_', ' ')}
                  </Typography>
                </Box>
              </Grid>
            ))}
          </Grid>
        </Box>
      </GameCard>

      {/* Issues Section */}
      <Typography
        variant="h5"
        sx={{
          fontFamily: 'var(--game-font-heading)',
          fontWeight: 600,
          color: 'var(--game-text-primary)',
          mb: 3,
        }}
      >
        Issues
      </Typography>

      {/* Filters */}
      <GameSearchFilterPanel
        searchPlaceholder="Search issues..."
        searchValue={searchQuery}
        onSearchChange={(value) => {
          setSearchQuery(value)
          setPage(0)
        }}
        searchAriaLabel="Search issues"
        filters={[
          {
            key: 'status',
            label: 'Status',
            value: statusFilter,
            options: STATUS_OPTIONS,
            onChange: (value) => {
              setStatusFilter(value)
              setPage(0)
            },
            width: { xs: 12, sm: 6, md: 3 },
          },
          {
            key: 'priority',
            label: 'Priority',
            value: priorityFilter,
            options: PRIORITY_OPTIONS,
            onChange: (value) => {
              setPriorityFilter(value)
              setPage(0)
            },
            width: { xs: 12, sm: 6, md: 3 },
          },
        ]}
        sx={DISCOVER_SECTION_SX.filters}
      />

      {/* Results Count */}
      {issuesData && (
        <DiscoverResultsToolbar
          shown={issuesData.results.length}
          total={issuesData.total}
          entityName="issues"
          onClearFilters={hasActiveFilters ? handleResetFilters : undefined}
        />
      )}

      {/* Issues Grid */}
      {issuesData && issuesData.results.length > 0 && (
        <Grid
          container
          spacing={3}
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          animate="visible"
        >
          {issuesData.results.map((issue) => (
            <Grid
              item
              xs={12}
              sm={6}
              md={4}
              key={issue.id}
              component={motion.div}
              variants={staggerItemVariants}
            >
              <IssueCard issue={issue} projectId={project.id} />
            </Grid>
          ))}
        </Grid>
      )}

      {/* Empty State */}
      {issuesData && issuesData.results.length === 0 && (
        <EmptyState
          title="No issues found"
          message={
            hasActiveFilters
              ? 'No issues match your filters. Try adjusting your search criteria.'
              : 'This project has no issues yet.'
          }
          action={
            hasActiveFilters
              ? { label: 'Clear filters', onClick: handleResetFilters }
              : undefined
          }
        />
      )}

      {/* Pagination */}
      {issuesData && totalPages > 1 && (
        <GamePaginationControls
          page={page}
          totalPages={totalPages}
          onPageChange={setPage}
          size="sm"
          styledPageInfo
          agentId="discover-project-issues-pagination"
          sx={DISCOVER_SECTION_SX.pagination}
        />
      )}
    </Container>
  )
}

export default PublicProjectDetailPage
