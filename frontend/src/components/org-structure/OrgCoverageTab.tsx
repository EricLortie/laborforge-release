import React, { useMemo, useState } from 'react'
import CoveredIcon from '@mui/icons-material/CheckCircle'
import VacantIcon from '@mui/icons-material/Error'
import FilterIcon from '@mui/icons-material/FilterList'
import UserIcon from '@mui/icons-material/PersonOutline'
import StrategicIcon from '@mui/icons-material/Psychology'
import AgentIcon from '@mui/icons-material/SmartToy'
import ReactiveIcon from '@mui/icons-material/Speed'
import TacticalIcon from '@mui/icons-material/Sync'
import UnderstaffedIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  CircularProgress,
  Grid,
  Skeleton,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { getEcosystemOrgCoverage, orgStructureQueryKeys } from '../../api/orgStructure'
import type { OrgCoverageReport, RoleCoverageEntry, TemporalLayer } from '../../types/orgStructure'
import {
  GameButton,
  GameCard,
  GameChip,
  GameTextField,
  GameTooltip,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../game'
import { SafeAvatar } from '../common/SafeAvatar'

/**
 * OrgCoverageTab Component
 *
 * Displays organizational role coverage metrics with filtering
 * and detailed breakdown by role status.
 */

export interface OrgCoverageTabProps {
  ecosystemSlug: string
}

// Status colors
const STATUS_CONFIG = {
  covered: {
    label: 'Covered',
    color: 'var(--game-success)',
    icon: CoveredIcon,
    description: 'Role has active primary assignment',
  },
  understaffed: {
    label: 'Understaffed',
    color: 'var(--game-warning)',
    icon: UnderstaffedIcon,
    description: 'Role has only backup or trainee assignments',
  },
  vacant: {
    label: 'Vacant',
    color: 'var(--game-error)',
    icon: VacantIcon,
    description: 'Role has no active assignments',
  },
}

const LAYER_CONFIG: Record<TemporalLayer, { label: string; icon: typeof StrategicIcon; color: string }> = {
  strategic: { label: 'Strategic', icon: StrategicIcon, color: 'var(--game-warning)' },
  tactical: { label: 'Tactical', icon: TacticalIcon, color: 'var(--game-primary)' },
  reactive: { label: 'Reactive', icon: ReactiveIcon, color: 'var(--game-success)' },
}

function CoverageSummaryCard({ report }: { report: OrgCoverageReport }) {
  const coverageColor =
    report.coverage_percentage >= 80
      ? 'var(--game-success)'
      : report.coverage_percentage >= 50
        ? 'var(--game-warning)'
        : 'var(--game-error)'

  return (
    <GameCard
      variant="default"
      size="md"
      sx={{ p: 3, mb: 3 }}
      data-agent-section="coverage-summary"
    >
      <Grid container spacing={3} alignItems="center">
        <Grid item xs={12} md={4}>
          <Box sx={{ textAlign: { xs: 'center', md: 'left' } }}>
            <Typography
              variant="overline"
              sx={{
                color: 'var(--game-text-muted)',
                fontWeight: 600,
                letterSpacing: '0.1em',
              }}
            >
              Overall Coverage
            </Typography>
            <Typography
              variant="h2"
              sx={{
                fontFamily: 'var(--game-font-display)',
                fontWeight: 900,
                color: coverageColor,
                textShadow: `0 0 20px ${coverageColor}`,
              }}
            >
              {report.coverage_percentage}%
            </Typography>
            <Typography
              variant="body2"
              sx={{ color: 'var(--game-text-muted)', mt: 0.5 }}
            >
              {report.covered_count} of {report.total_roles} roles operationally staffed
            </Typography>
          </Box>
        </Grid>

        <Grid item xs={12} md={8}>
          <Grid container spacing={2}>
            <Grid item xs={4}>
              <Box sx={{ textAlign: 'center', p: 2, borderRadius: 2, bgcolor: 'rgba(0, 255, 136, 0.1)' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, justifyContent: 'center' }}>
                  <CoveredIcon sx={{ fontSize: 24, color: 'var(--game-success)' }} />
                  <Typography
                    variant="h4"
                    sx={{ fontWeight: 700, color: 'var(--game-success)' }}
                  >
                    {report.filled_count}
                  </Typography>
                </Box>
                <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', mt: 0.5 }}>
                  Filled
                </Typography>
              </Box>
            </Grid>

            <Grid item xs={4}>
              <Box sx={{ textAlign: 'center', p: 2, borderRadius: 2, bgcolor: 'rgba(255, 179, 0, 0.1)' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, justifyContent: 'center' }}>
                  <UnderstaffedIcon sx={{ fontSize: 24, color: 'var(--game-warning)' }} />
                  <Typography
                    variant="h4"
                    sx={{ fontWeight: 700, color: 'var(--game-warning)' }}
                  >
                    {report.understaffed_count}
                  </Typography>
                </Box>
                <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', mt: 0.5 }}>
                  Understaffed
                </Typography>
              </Box>
            </Grid>

            <Grid item xs={4}>
              <Box sx={{ textAlign: 'center', p: 2, borderRadius: 2, bgcolor: 'rgba(255, 100, 100, 0.1)' }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, justifyContent: 'center' }}>
                  <VacantIcon sx={{ fontSize: 24, color: 'var(--game-error)' }} />
                  <Typography
                    variant="h4"
                    sx={{ fontWeight: 700, color: 'var(--game-error)' }}
                  >
                    {report.vacant_count}
                  </Typography>
                </Box>
                <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', mt: 0.5 }}>
                  Vacant
                </Typography>
              </Box>
            </Grid>
          </Grid>
        </Grid>
      </Grid>
    </GameCard>
  )
}

function RoleCoverageCard({ role }: { role: RoleCoverageEntry }) {
  const statusConfig = STATUS_CONFIG[role.status]
  const layerConfig = LAYER_CONFIG[role.temporal_layer]
  const StatusIcon = statusConfig.icon
  const LayerIcon = layerConfig.icon

  return (
    <GameCard
      variant="default"
      size="sm"
      sx={{
        p: 2,
        borderLeft: `3px solid ${statusConfig.color}`,
      }}
    >
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', mb: 1.5 }}>
        <Box sx={{ flex: 1 }}>
          <Typography
            variant="subtitle1"
            sx={{
              fontWeight: 700,
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
            }}
          >
            {role.role_display_name}
          </Typography>
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)' }}
          >
            {role.role_slug}
          </Typography>
        </Box>
        <GameChip
          size="small"
          icon={<StatusIcon sx={{ fontSize: 14 }} />}
          label={statusConfig.label}
          sx={{
            bgcolor: `${statusConfig.color}20`,
            color: statusConfig.color,
            fontWeight: 600,
            '& .MuiChip-icon': { color: statusConfig.color },
          }}
        />
      </Box>

      <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
        <GameChip
          size="small"
          icon={<LayerIcon sx={{ fontSize: 12 }} />}
          label={layerConfig.label}
          variant="outlined"
          sx={{
            borderColor: layerConfig.color,
            color: layerConfig.color,
            '& .MuiChip-icon': { color: layerConfig.color },
          }}
        />
        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
          {role.assigned_count} assigned
          {role.backup_count > 0 && ` (${role.backup_count} backup)`}
        </Typography>
      </Box>

      {/* Show primary assignee (prefer primary_assignee, fallback to primary_agent for backward compat) */}
      {(role.primary_assignee || role.primary_agent) && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 1.5, pt: 1.5, borderTop: '1px solid var(--game-border-subtle)' }}>
          <Box sx={{ position: 'relative' }}>
            <SafeAvatar
              src={role.primary_assignee?.avatar_url ?? role.primary_agent?.avatar_url}
              alt={role.primary_assignee?.name ?? role.primary_agent?.name}
              sx={{ width: 24, height: 24 }}
              fallbackText={role.primary_assignee?.name ?? role.primary_agent?.name}
            />
            {/* Type indicator - show only for polymorphic primary_assignee */}
            {role.primary_assignee && (
              <GameTooltip title={role.primary_assignee.type === 'user' ? 'Human' : 'AI Agent'}>
                <Box
                  sx={{
                    position: 'absolute',
                    bottom: -2,
                    right: -2,
                    width: 12,
                    height: 12,
                    borderRadius: '50%',
                    bgcolor: 'var(--game-surface-dark)',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                  }}
                >
                  {role.primary_assignee.type === 'user' ? (
                    <UserIcon sx={{ fontSize: 8, color: 'var(--game-success)' }} />
                  ) : (
                    <AgentIcon sx={{ fontSize: 8, color: 'var(--game-primary)' }} />
                  )}
                </Box>
              </GameTooltip>
            )}
          </Box>
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
            {role.primary_assignee?.name ?? role.primary_agent?.name}
          </Typography>
          {role.primary_assignee?.type === 'user' && (
            <GameChip
              label="Human"
              size="small"
              sx={{
                height: 16,
                fontSize: '0.6rem',
                bgcolor: 'rgba(100, 255, 150, 0.2)',
                color: 'var(--game-success)',
              }}
            />
          )}
        </Box>
      )}
    </GameCard>
  )
}

export function OrgCoverageTab({ ecosystemSlug }: OrgCoverageTabProps) {
  const [searchQuery, setSearchQuery] = useState('')
  const [statusFilter, setStatusFilter] = useState<'all' | 'covered' | 'understaffed' | 'vacant'>('all')
  const [layerFilter, setLayerFilter] = useState<TemporalLayer | 'all'>('all')

  const { data: report, isLoading, error } = useQuery<OrgCoverageReport>({
    queryKey: orgStructureQueryKeys.coverage(ecosystemSlug),
    queryFn: () => getEcosystemOrgCoverage(ecosystemSlug),
    staleTime: 5 * 60 * 1000,
  })

  const filteredRoles = useMemo(() => {
    if (!report?.roles) return []

    return report.roles.filter((role) => {
      // Search filter
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase()
        const matchesSearch =
          role.role_display_name.toLowerCase().includes(q) ||
          role.role_slug.toLowerCase().includes(q) ||
          role.primary_assignee?.name?.toLowerCase().includes(q) ||
          role.primary_agent?.name?.toLowerCase().includes(q)
        if (!matchesSearch) return false
      }

      // Status filter
      if (statusFilter !== 'all' && role.status !== statusFilter) return false

      // Layer filter
      if (layerFilter !== 'all' && role.temporal_layer !== layerFilter) return false

      return true
    })
  }, [report?.roles, searchQuery, statusFilter, layerFilter])

  // Loading state
  if (isLoading) {
    return (
      <Box data-agent-section="coverage-tab">
        <Skeleton
          variant="rectangular"
          height={150}
          sx={{ mb: 3, bgcolor: 'var(--game-surface-light)', borderRadius: 1 }}
        />
        <Grid container spacing={2}>
          {[...Array(6)].map((_, i) => (
            <Grid item xs={12} sm={6} md={4} key={i}>
              <Skeleton
                variant="rectangular"
                height={120}
                sx={{ bgcolor: 'var(--game-surface-light)', borderRadius: 1 }}
              />
            </Grid>
          ))}
        </Grid>
      </Box>
    )
  }

  // Error state
  if (error) {
    return (
      <Alert
        severity="error"
        sx={{
          bgcolor: 'rgba(255, 100, 100, 0.1)',
          border: '1px solid var(--game-error)',
          color: 'var(--game-text-secondary)',
        }}
      >
        Failed to load coverage data. Please try again later.
      </Alert>
    )
  }

  if (!report) return null

  return (
    <Box
      component={motion.div}
      initial="hidden"
      animate="visible"
      variants={staggerContainerVariants}
      data-agent-section="coverage-tab"
    >
      {/* Summary Card */}
      <motion.div variants={staggerItemVariants}>
        <CoverageSummaryCard report={report} />
      </motion.div>

      {/* Filters */}
      <Box
        component={motion.div}
        variants={staggerItemVariants}
        sx={{
          display: 'flex',
          gap: 2,
          mb: 2,
          flexWrap: 'wrap',
          alignItems: 'center',
        }}
      >
        <Box sx={{ flex: 1, minWidth: 200 }}>
          <GameTextField
            fullWidth
            gameVariant="search"
            placeholder="Search roles..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </Box>

        <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
          {/* Status filters */}
          <GameChip
            size="small"
            label="All"
            onClick={() => setStatusFilter('all')}
            sx={{
              bgcolor: statusFilter === 'all' ? 'var(--game-primary)' : 'transparent',
              color: statusFilter === 'all' ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
              fontWeight: 600,
            }}
          />
          {(Object.keys(STATUS_CONFIG) as Array<keyof typeof STATUS_CONFIG>).map((status) => {
            const config = STATUS_CONFIG[status]
            return (
              <GameChip
                key={status}
                size="small"
                label={config.label}
                onClick={() => setStatusFilter(status)}
                sx={{
                  bgcolor: statusFilter === status ? config.color : 'transparent',
                  color: statusFilter === status ? 'var(--game-surface-dark)' : config.color,
                  fontWeight: 600,
                  borderColor: config.color,
                }}
              />
            )
          })}
        </Box>

        <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
          {/* Layer filters */}
          <GameChip
            size="small"
            label="All layers"
            onClick={() => setLayerFilter('all')}
            sx={{
              bgcolor: layerFilter === 'all' ? 'var(--game-primary)' : 'transparent',
              color: layerFilter === 'all' ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
              fontWeight: 600,
            }}
          />
          {(Object.keys(LAYER_CONFIG) as TemporalLayer[]).map((layer) => {
            const config = LAYER_CONFIG[layer]
            const LayerIcon = config.icon
            return (
              <GameChip
                key={layer}
                size="small"
                icon={<LayerIcon sx={{ fontSize: 14 }} />}
                label={config.label}
                onClick={() => setLayerFilter(layer)}
                sx={{
                  bgcolor: layerFilter === layer ? config.color : 'transparent',
                  color: layerFilter === layer ? 'var(--game-surface-dark)' : config.color,
                  fontWeight: 600,
                  '& .MuiChip-icon': { color: layerFilter === layer ? 'var(--game-surface-dark)' : config.color },
                }}
              />
            )
          })}
        </Box>
      </Box>

      {/* Role Grid */}
      {filteredRoles.length > 0 ? (
        <Grid
          container
          spacing={2}
          component={motion.div}
          variants={staggerContainerVariants}
        >
          {filteredRoles.map((role) => (
            <Grid
              item
              xs={12}
              sm={6}
              md={4}
              key={role.role_slug}
              component={motion.div}
              variants={staggerItemVariants}
            >
              <RoleCoverageCard role={role} />
            </Grid>
          ))}
        </Grid>
      ) : (
        <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
          <Typography variant="body1" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>
            {searchQuery || statusFilter !== 'all' || layerFilter !== 'all'
              ? 'No roles match your filters.'
              : 'No roles configured in this ecosystem.'}
          </Typography>
          {(searchQuery || statusFilter !== 'all' || layerFilter !== 'all') && (
            <GameButton
              variant="ghost"
              size="sm"
              onClick={() => {
                setSearchQuery('')
                setStatusFilter('all')
                setLayerFilter('all')
              }}
            >
              Clear filters
            </GameButton>
          )}
        </GameCard>
      )}
    </Box>
  )
}

export default OrgCoverageTab
