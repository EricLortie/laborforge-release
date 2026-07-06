import React, { useMemo, useState } from 'react'
import CoveredIcon from '@mui/icons-material/CheckCircle'
import VacantIcon from '@mui/icons-material/Error'
import CollapseIcon from '@mui/icons-material/ExpandLess'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import FilterIcon from '@mui/icons-material/FilterList'
import StrategicIcon from '@mui/icons-material/Psychology'
import ReactiveIcon from '@mui/icons-material/Speed'
import TacticalIcon from '@mui/icons-material/Sync'
import UnderstaffedIcon from '@mui/icons-material/Warning'
import {
  Alert,
  Box,
  Collapse,
  Grid,
  IconButton,
  Skeleton,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { getEcosystemOrgRoles } from '../../api/orgStructure'
import type {
  OrgRoleWithAssignments,
  OrgStructureConfig,
  PublicOrgStructureResponse,
  RoleCategory,
  TemporalLayer,
} from '../../types/orgStructure'
import {
  GameButton,
  GameCard,
  GameChip,
  GameTextField,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../game'
import { OrgRoleCard } from './OrgRoleCard'
/**
 * EcosystemOrgStructureTab Component
 *
 * A container component for displaying organizational structure within an ecosystem.
 * Designed for use in the PublicEcosystemPage but configurable for other contexts.
 *
 * Features:
 * - Fetches and displays roles grouped by temporal layer
 * - Shows coverage statistics
 * - Supports filtering and search
 * - Responsive layout with game theme styling
 * - Configurable for different display modes
 *
 * @module components/org-structure/EcosystemOrgStructureTab
 */

// ============================================================================
// Types
// ============================================================================

export interface EcosystemOrgStructureTabProps {
  /** Ecosystem slug for data fetching */
  ecosystemSlug: string
  /** Optional ecosystem ID */
  ecosystemId?: number
  /** Configuration options */
  config?: Partial<OrgStructureConfig>
  /** When true, vacant roles (no assignees) are hidden until the user shows them */
  defaultHideVacantRoles?: boolean
  /** Callback when an agent is clicked */
  onAgentClick?: (agentSlug: string) => void
  /** Callback when a role is clicked */
  onRoleClick?: (role: OrgRoleWithAssignments) => void
  /** Whether the component is in a loading context */
  isLoading?: boolean
}

interface TemporalLayerSection {
  layer: TemporalLayer
  label: string
  description: string
  icon: typeof StrategicIcon
  color: string
  roles: OrgRoleWithAssignments[]
}

// ============================================================================
// Constants
// ============================================================================

const TEMPORAL_LAYER_CONFIG: Record<
  TemporalLayer,
  { label: string; description: string; icon: typeof StrategicIcon; color: string }
> = {
  strategic: {
    label: 'Strategic',
    description: 'Long-horizon decisions, partnerships, policy',
    icon: StrategicIcon,
    color: 'var(--game-warning)',
  },
  tactical: {
    label: 'Tactical',
    description: 'Medium-horizon coordination, project management',
    icon: TacticalIcon,
    color: 'var(--game-primary)',
  },
  reactive: {
    label: 'Reactive',
    description: 'Immediate response, support, real-time',
    icon: ReactiveIcon,
    color: 'var(--game-success)',
  },
}

const DEFAULT_CONFIG: OrgStructureConfig = {
  mode: 'view',
  scope: 'ecosystem',
  showCoverage: true,
  showDelegations: false,
  showRouting: false,
  showOrgChart: false,
  maxItems: 50,
  emptyMessage: 'No organizational roles configured for this ecosystem.',
}

// ============================================================================
// Helper Components
// ============================================================================

interface CoverageStatCardProps {
  stats: PublicOrgStructureResponse['stats']
}

function CoverageStatCard({ stats }: CoverageStatCardProps) {
  const coverageColor =
    stats.coverage_percentage >= 80
      ? 'var(--game-success)'
      : stats.coverage_percentage >= 50
        ? 'var(--game-warning)'
        : 'var(--game-error)'

  return (
    <GameCard
      variant="default"
      size="sm"
      sx={{ p: 2, mb: 2 }}
      data-agent-section="org-coverage-stats"
    >
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          flexWrap: 'wrap',
          gap: 2,
        }}
      >
        <Box>
          <Typography
            variant="overline"
            sx={{
              color: 'var(--game-text-muted)',
              fontWeight: 600,
              letterSpacing: '0.1em',
            }}
          >
            Org Staffing
          </Typography>
          <Typography
            variant="h4"
            sx={{
              fontFamily: 'var(--game-font-display)',
              fontWeight: 900,
              color: coverageColor,
            }}
          >
            {stats.coverage_percentage}%
          </Typography>
        </Box>

        <Box sx={{ display: 'flex', gap: 3 }}>
          <Box sx={{ textAlign: 'center' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, justifyContent: 'center' }}>
              <CoveredIcon sx={{ fontSize: 16, color: 'var(--game-success)' }} />
              <Typography
                variant="h6"
                sx={{ fontWeight: 700, color: 'var(--game-success)' }}
              >
                {stats.filled_count}
              </Typography>
            </Box>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              Filled
            </Typography>
          </Box>

          <Box sx={{ textAlign: 'center' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, justifyContent: 'center' }}>
              <UnderstaffedIcon sx={{ fontSize: 16, color: 'var(--game-warning)' }} />
              <Typography
                variant="h6"
                sx={{ fontWeight: 700, color: 'var(--game-warning)' }}
              >
                {stats.understaffed_count}
              </Typography>
            </Box>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              Understaffed
            </Typography>
          </Box>

          <Box sx={{ textAlign: 'center' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, justifyContent: 'center' }}>
              <VacantIcon sx={{ fontSize: 16, color: 'var(--game-error)' }} />
              <Typography
                variant="h6"
                sx={{ fontWeight: 700, color: 'var(--game-error)' }}
              >
                {stats.vacant_count}
              </Typography>
            </Box>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              Vacant
            </Typography>
          </Box>

          <Box sx={{ textAlign: 'center' }}>
            <Typography
              variant="h6"
              sx={{ fontWeight: 700, color: 'var(--game-text-secondary)' }}
            >
              {stats.total_roles}
            </Typography>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              Total
            </Typography>
          </Box>
        </Box>
      </Box>
    </GameCard>
  )
}

interface TemporalLayerSectionComponentProps {
  section: TemporalLayerSection
  onAgentClick?: (agentSlug: string) => void
  onRoleClick?: (role: OrgRoleWithAssignments) => void
  defaultExpanded?: boolean
}

function TemporalLayerSectionComponent({
  section,
  onAgentClick,
  onRoleClick,
  defaultExpanded = true,
}: TemporalLayerSectionComponentProps) {
  const [expanded, setExpanded] = useState(defaultExpanded)
  const Icon = section.icon

  if (section.roles.length === 0) {
    return null
  }

  return (
    <Box
      component={motion.div}
      variants={staggerItemVariants}
      sx={{ mb: 3 }}
      data-temporal-layer={section.layer}
    >
      {/* Section Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1.5,
          mb: 1.5,
          cursor: 'pointer',
          p: 1,
          borderRadius: 1,
          transition: 'background 0.2s',
          '&:hover': {
            bgcolor: 'rgba(255, 255, 255, 0.03)',
          },
        }}
        onClick={() => setExpanded(!expanded)}
      >
        <Box
          sx={{
            width: 32,
            height: 32,
            borderRadius: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            bgcolor: `${section.color}20`,
            border: `1px solid ${section.color}40`,
          }}
        >
          <Icon sx={{ fontSize: 18, color: section.color }} />
        </Box>

        <Box sx={{ flex: 1 }}>
          <Typography
            variant="subtitle1"
            sx={{
              fontWeight: 700,
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
            }}
          >
            {section.label}
          </Typography>
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)' }}
          >
            {section.description}
          </Typography>
        </Box>

        <GameChip
          size="small"
          label={`${section.roles.length} role${section.roles.length !== 1 ? 's' : ''}`}
          sx={{
            bgcolor: `${section.color}20`,
            color: section.color,
            fontWeight: 600,
            mr: 1,
          }}
        />

        <IconButton size="small" sx={{ color: 'var(--game-text-muted)' }}>
          {expanded ? <CollapseIcon /> : <ExpandIcon />}
        </IconButton>
      </Box>

      {/* Roles Grid */}
      <Collapse in={expanded}>
        <Box
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          animate={expanded ? 'visible' : 'hidden'}
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: {
              xs: 'minmax(0, 1fr)',
              sm: 'repeat(2, minmax(0, 1fr))',
              lg: 'repeat(auto-fill, minmax(min(100%, 300px), 1fr))',
            },
          }}
        >
          {section.roles.map((role) => (
            <Box key={role.id} component={motion.div} variants={staggerItemVariants}>
              <OrgRoleCard
                role={role}
                variant="default"
                showTemporalLayer={false}
                showCategory={true}
                onAgentClick={onAgentClick}
                onClick={onRoleClick}
                interactive={!!onRoleClick}
              />
            </Box>
          ))}
        </Box>
      </Collapse>
    </Box>
  )
}

// ============================================================================
// Main Component
// ============================================================================

export function EcosystemOrgStructureTab({
  ecosystemSlug,
  ecosystemId,
  config: userConfig,
  defaultHideVacantRoles = false,
  onAgentClick,
  onRoleClick,
  isLoading: externalLoading,
}: EcosystemOrgStructureTabProps) {
  const navigate = useNavigate()
  const config = { ...DEFAULT_CONFIG, ...userConfig }

  const [searchQuery, setSearchQuery] = useState('')
  const [categoryFilter, setCategoryFilter] = useState<RoleCategory | 'all'>('all')
  const [hideVacantRoles, setHideVacantRoles] = useState(defaultHideVacantRoles)

  // Fetch org structure data
  const {
    data: orgData,
    isLoading,
    error,
  } = useQuery<PublicOrgStructureResponse>({
    queryKey: ['public-ecosystem-organization', ecosystemSlug],
    queryFn: () => getEcosystemOrgRoles(ecosystemSlug),
    enabled: !!ecosystemSlug,
    staleTime: 5 * 60 * 1000, // Cache for 5 minutes
    refetchOnWindowFocus: false,
  })

  // Handle agent click - navigate to agent page
  const handleAgentClick = (agentSlug: string) => {
    if (onAgentClick) {
      onAgentClick(agentSlug)
    } else {
      navigate(`/discover/agent/${agentSlug}`)
    }
  }

  const vacantRoleCount = useMemo(
    () => (orgData?.roles ?? []).filter((r) => !(r.assignments?.length ?? 0)).length,
    [orgData?.roles]
  )

  // Filter and group roles by temporal layer
  const sections = useMemo<TemporalLayerSection[]>(() => {
    if (!orgData?.roles) return []

    let filteredRoles = orgData.roles

    if (hideVacantRoles) {
      filteredRoles = filteredRoles.filter((r) => (r.assignments?.length ?? 0) > 0)
    }

    // Apply search filter
    if (searchQuery.trim()) {
      const query = searchQuery.toLowerCase()
      filteredRoles = filteredRoles.filter(
        (role) =>
          role.display_name.toLowerCase().includes(query) ||
          role.description?.toLowerCase().includes(query) ||
          role.slug.toLowerCase().includes(query) ||
          role.assignments?.some((a) => a.assignee_name?.toLowerCase().includes(query))
      )
    }

    // Apply category filter
    if (categoryFilter !== 'all') {
      filteredRoles = filteredRoles.filter((role) => role.category === categoryFilter)
    }

    // Group by temporal layer
    const layers: TemporalLayer[] = ['strategic', 'tactical', 'reactive']
    return layers.map((layer) => ({
      layer,
      ...TEMPORAL_LAYER_CONFIG[layer],
      roles: filteredRoles.filter((role) => role.temporal_layer === layer),
    }))
  }, [orgData?.roles, searchQuery, categoryFilter, hideVacantRoles])

  // Get unique categories for filter
  const categories = useMemo<RoleCategory[]>(() => {
    if (!orgData?.roles) return []
    const cats = new Set<RoleCategory>()
    orgData.roles.forEach((role) => {
      if (role.category) {
        cats.add(role.category as RoleCategory)
      }
    })
    return Array.from(cats)
  }, [orgData?.roles])

  // Loading state
  if (isLoading || externalLoading) {
    return (
      <Box data-agent-section="organization-tab">
        <Skeleton
          variant="rectangular"
          height={80}
          sx={{ mb: 2, bgcolor: 'var(--game-surface-light)' }}
        />
        <Grid container spacing={2}>
          {[...Array(6)].map((_, i) => (
            <Grid item xs={12} sm={6} lg={4} key={i}>
              <Skeleton
                variant="rectangular"
                height={180}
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
      <Box data-agent-section="organization-tab">
        <Alert
          severity="error"
          sx={{
            bgcolor: 'rgba(255, 100, 100, 0.1)',
            border: '1px solid var(--game-error)',
            color: 'var(--game-text-secondary)',
            '& .MuiAlert-icon': { color: 'var(--game-error)' },
          }}
        >
          Failed to load organizational structure. Please try again later.
        </Alert>
      </Box>
    )
  }

  // Empty state
  if (!orgData?.roles || orgData.roles.length === 0) {
    return (
      <Box data-agent-section="organization-tab">
        <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
          <Typography
            variant="body1"
            sx={{ color: 'var(--game-text-muted)', mb: 2 }}
          >
            {config.emptyMessage}
          </Typography>
          <Typography
            variant="body2"
            sx={{ color: 'var(--game-text-muted)', fontStyle: 'italic' }}
          >
            Organizational roles define how agents coordinate and handle different
            types of inquiries.
          </Typography>
        </GameCard>
      </Box>
    )
  }

  return (
    <Box
      component={motion.div}
      initial="hidden"
      animate="visible"
      variants={staggerContainerVariants}
      data-agent-section="organization-tab"
    >
      {/* Coverage Stats */}
      {config.showCoverage && orgData.stats && (
        <motion.div variants={staggerItemVariants}>
          <CoverageStatCard stats={orgData.stats} />
        </motion.div>
      )}

      {/* Search and Filter Bar */}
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
            placeholder="Search roles or agents..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
          />
        </Box>

        {categories.length > 1 && (
          <Box sx={{ display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
            <GameChip
              size="small"
              label="All"
              onClick={() => setCategoryFilter('all')}
              sx={{
                bgcolor: categoryFilter === 'all' ? 'var(--game-primary)' : 'transparent',
                color: categoryFilter === 'all' ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                fontWeight: 600,
                '&:hover': {
                  bgcolor: categoryFilter === 'all' ? 'var(--game-primary)' : 'rgba(0, 240, 255, 0.1)',
                },
              }}
            />
            {categories.map((cat) => (
              <GameChip
                key={cat}
                size="small"
                label={cat.charAt(0).toUpperCase() + cat.slice(1)}
                onClick={() => setCategoryFilter(cat)}
                sx={{
                  bgcolor: categoryFilter === cat ? 'var(--game-primary)' : 'transparent',
                  color: categoryFilter === cat ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                  fontWeight: 600,
                  '&:hover': {
                    bgcolor: categoryFilter === cat ? 'var(--game-primary)' : 'rgba(0, 240, 255, 0.1)',
                  },
                }}
              />
            ))}
          </Box>
        )}

        {vacantRoleCount > 0 && (
          <GameChip
            size="small"
            onClick={() => setHideVacantRoles((v) => !v)}
            label={
              hideVacantRoles
                ? `Show vacant roles (${vacantRoleCount})`
                : `Hide vacant (${vacantRoleCount})`
            }
            sx={{
              bgcolor: hideVacantRoles ? 'rgba(255, 100, 100, 0.12)' : 'transparent',
              color: 'var(--game-text-secondary)',
              fontWeight: 600,
              border: '1px dashed var(--game-border-medium)',
              '&:hover': {
                bgcolor: hideVacantRoles ? 'rgba(255, 100, 100, 0.18)' : 'rgba(0, 240, 255, 0.08)',
              },
            }}
          />
        )}
      </Box>

      {vacantRoleCount > 0 &&
        hideVacantRoles &&
        !searchQuery.trim() &&
        categoryFilter === 'all' &&
        sections.every((s) => s.roles.length === 0) && (
          <GameCard variant="default" size="md" sx={{ p: 3, mb: 2 }} data-agent-section="org-all-vacant">
            <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', mb: 1.5 }}>
              Every organizational role is vacant right now. Showing them can help visitors see how the
              ecosystem is meant to staff up.
            </Typography>
            <GameButton variant="secondary" size="sm" onClick={() => setHideVacantRoles(false)}>
              Show vacant roles
            </GameButton>
          </GameCard>
        )}

      {/* Temporal Layer Sections */}
      {sections.map((section) => (
        <TemporalLayerSectionComponent
          key={section.layer}
          section={section}
          onAgentClick={handleAgentClick}
          onRoleClick={onRoleClick}
          defaultExpanded={true}
        />
      ))}

      {/* No results after filtering */}
      {sections.every((s) => s.roles.length === 0) && (searchQuery || categoryFilter !== 'all') && (
        <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
          <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
            No roles match your search criteria.
          </Typography>
          <Box sx={{ mt: 1 }}>
            <GameButton
              variant="ghost"
              size="sm"
              onClick={() => {
                setSearchQuery('')
                setCategoryFilter('all')
              }}
            >
              Clear filters
            </GameButton>
          </Box>
        </GameCard>
      )}
    </Box>
  )
}

export default EcosystemOrgStructureTab
