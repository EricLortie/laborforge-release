import React from 'react'
import BugReport from '@mui/icons-material/BugReport'
import Business from '@mui/icons-material/Business'
import CheckCircle from '@mui/icons-material/CheckCircle'
import Description from '@mui/icons-material/Description'
import Folder from '@mui/icons-material/Folder'
import Public from '@mui/icons-material/Public'
import RocketLaunch from '@mui/icons-material/RocketLaunch'
import Settings from '@mui/icons-material/Settings'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import type { DiscoverProject } from '../../api/discover'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { getCardConfig } from '../common'
import { GameCard, GameChip, GameTooltip } from '../game'
import { buildDiscoveryGameCardGlossProps, discoveryCatalogTileContainerSx, discoveryCardStickyFooterSx } from './shell'
import { CardLink } from './shared'
import { DISCOVERY_CARD_TOKENS, PROJECT_CARD_TOKENS } from './cardThemeTokens'
// Direct imports for better tree-shaking (bundle-barrel-imports)

// =============================================================================
// TYPES
// =============================================================================

export interface PublicProjectEcosystem {
  id: number
  slug: string
  name: string
  logo_url?: string | null
}

export interface PublicProject {
  id: number
  key: string
  name: string
  description?: string | null
  icon?: string | null
  color?: string | null
  issue_count: number
  open_issue_count: number
  ecosystem: PublicProjectEcosystem
  created_at: string
  updated_at: string
}

export interface PublicProjectCardProps {
  project: PublicProject | DiscoverProject
  showEcosystem?: boolean
  onClick?: () => void
  layoutMode?: import('./shell').DiscoveryCardLayoutMode
  compact?: boolean
}

// Type guard to check if it's a DiscoverProject
function isDiscoverProject(project: PublicProject | DiscoverProject): project is DiscoverProject {
  return 'ecosystem_slug' in project || 'viewer_ecosystem_membership' in project
}

// =============================================================================
// ICON MAPPING
// =============================================================================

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

// =============================================================================
// COMPONENT
// =============================================================================

export function PublicProjectCard({
  project,
  showEcosystem = true,
  onClick,
}: PublicProjectCardProps) {
  const navigate = useNavigate()

  // Handle both project types
  const icon = isDiscoverProject(project) ? undefined : project.icon
  const color = isDiscoverProject(project) ? undefined : project.color
  const ecosystemName = isDiscoverProject(project)
    ? project.ecosystem_name
    : project.ecosystem?.name

  const ProjectIcon = getProjectIcon(icon)
  const projectColor = color || 'var(--game-semantic-category)'

  const handleClick = () => {
    if (onClick) {
      onClick()
    } else {
      navigateWithIntent(navigate, `/discover/projects/${project.key}`)
    }
  }

  // Calculate completion percentage (closed issues / total issues)
  const closedIssues = isDiscoverProject(project)
    ? project.closed_issue_count
    : project.issue_count - project.open_issue_count
  const completionPct = project.issue_count > 0
    ? Math.round((closedIssues / project.issue_count) * 100)
    : 0

  const projectCardConfig = {
    ...getCardConfig({}),
    glowColor: projectColor,
    glowIntensity: 'subtle' as const,
    hoverGlow: `color-mix(in srgb, ${projectColor} 42%, transparent)`,
  }

  return (
    <CardLink to={`/discover/projects/${project.key}`} ariaLabel={`View project ${project.name || project.key}`}>
    <GameCard
      variant="default"
      size="sm"
      interactive
      cornerAccents
      {...buildDiscoveryGameCardGlossProps(projectCardConfig)}
      onClick={onClick ? handleClick : undefined}
      sx={discoveryCatalogTileContainerSx(projectCardConfig)}
    >
      {/* Project Key Badge + Visibility */}
      <Box
        sx={{
          px: 2,
          pt: 1.5,
          pb: 1,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 1,
        }}
      >
        <GameChip
          label={project.key}
          size="small"
          sx={{
            height: 22,
            fontSize: '0.7rem',
            fontWeight: 700,
            letterSpacing: '0.05em',
            bgcolor: PROJECT_CARD_TOKENS.keyBadgeBg(projectColor),
            color: projectColor,
            border: PROJECT_CARD_TOKENS.keyBadgeBorder(projectColor),
            '& .MuiChip-label': { px: 1.5 },
          }}
        />
        <GameTooltip title="Public Project">
          <Public
            sx={{
              fontSize: 16,
              color: 'var(--game-text-muted)',
            }}
          />
        </GameTooltip>
      </Box>

      {/* Ecosystem eyebrow */}
      {showEcosystem && ecosystemName && (
        <Box
          sx={{
            px: 2,
            pb: 0.5,
            display: 'flex',
            alignItems: 'center',
            gap: 0.5,
          }}
        >
          <Business sx={{ fontSize: 12, color: 'var(--game-text-muted)' }} />
          <Typography
            variant="overline"
            sx={{
              fontWeight: 600,
              lineHeight: 1,
              color: 'var(--game-text-muted)',
              letterSpacing: '0.08em',
              fontSize: '0.6rem',
            }}
          >
            {ecosystemName}
          </Typography>
        </Box>
      )}

      {/* Main Content */}
      <Box sx={{ flexGrow: 1, px: 2, pb: 1.5 }}>
        {/* Project Name with Icon */}
        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1, mb: 1 }}>
          <ProjectIcon
            sx={{
              fontSize: 22,
              color: projectColor,
              mt: 0.25,
              filter: PROJECT_CARD_TOKENS.iconGlow(projectColor),
            }}
          />
          <Typography
            variant="h6"
            sx={{
              fontWeight: 600,
              fontSize: '1rem',
              lineHeight: 1.3,
              color: 'var(--game-text-primary)',
              fontFamily: 'var(--game-font-heading)',
            }}
          >
            {project.name}
          </Typography>
        </Box>

        {/* Description */}
        <Typography
          variant="body2"
          title={project.description || undefined}
          sx={{
            mb: 1,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            display: '-webkit-box',
            WebkitLineClamp: 3,
            WebkitBoxOrient: 'vertical',
            lineHeight: 1.5,
            fontSize: '0.85rem',
            minHeight: '3.75em',
            color: 'var(--game-text-secondary)',
            fontFamily: 'var(--game-font-body)',
          }}
        >
          {project.description || 'No description available'}
        </Typography>

        {/* Progress bar */}
        {project.issue_count > 0 && (
          <Box sx={{ mb: 1 }}>
            <Box
              sx={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                mb: 0.5,
              }}
            >
              <Typography
                variant="caption"
                sx={{
                  fontSize: '0.65rem',
                  color: 'var(--game-text-muted)',
                }}
              >
                Progress
              </Typography>
              <Typography
                variant="caption"
                sx={{
                  fontSize: '0.65rem',
                  color: 'var(--game-text-muted)',
                  fontWeight: 600,
                }}
              >
                {completionPct}%
              </Typography>
            </Box>
            <Box
              sx={{
                height: 4,
                borderRadius: 2,
                bgcolor: PROJECT_CARD_TOKENS.progressTrackBg,
                overflow: 'hidden',
              }}
            >
              <Box
                sx={{
                  height: '100%',
                  width: `${completionPct}%`,
                  bgcolor: 'var(--game-success)',
                  borderRadius: 2,
                  transition: 'width var(--game-transition-normal) ease',
                }}
              />
            </Box>
          </Box>
        )}
      </Box>

      {/* Stats Bar */}
      <Box
        sx={{
          px: 2,
          py: 1,
          bgcolor: 'var(--game-surface-medium)',
          borderTop: DISCOVERY_CARD_TOKENS.actionTopBorder,
          display: 'flex',
          justifyContent: 'space-around',
          ...discoveryCardStickyFooterSx,
        }}
      >
        <GameTooltip title={`${project.issue_count} total issues`}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <BugReport sx={{ fontSize: 14, color: projectColor }} />
            <Typography
              variant="caption"
              sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}
            >
              {project.issue_count}
            </Typography>
            <Typography
              variant="caption"
              sx={{ fontSize: '0.6rem', color: 'var(--game-text-muted)' }}
            >
              issues
            </Typography>
          </Box>
        </GameTooltip>

        <GameTooltip title={`${project.open_issue_count} open issues`}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <Folder
              sx={{
                fontSize: 14,
                color: project.open_issue_count > 0
                  ? 'var(--game-warning)'
                  : 'var(--game-text-muted)',
              }}
            />
            <Typography
              variant="caption"
              sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}
            >
              {project.open_issue_count}
            </Typography>
            <Typography
              variant="caption"
              sx={{ fontSize: '0.6rem', color: 'var(--game-text-muted)' }}
            >
              open
            </Typography>
          </Box>
        </GameTooltip>

        <GameTooltip title={`${closedIssues} completed issues`}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <CheckCircle
              sx={{
                fontSize: 14,
                color: closedIssues > 0
                  ? 'var(--game-success)'
                  : 'var(--game-text-muted)',
              }}
            />
            <Typography
              variant="caption"
              sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}
            >
              {closedIssues}
            </Typography>
            <Typography
              variant="caption"
              sx={{ fontSize: '0.6rem', color: 'var(--game-text-muted)' }}
            >
              done
            </Typography>
          </Box>
        </GameTooltip>
      </Box>
    </GameCard>
    </CardLink>
  )
}

export default PublicProjectCard
