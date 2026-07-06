import React from 'react'
import HealthyIcon from '@mui/icons-material/CheckCircle'
import DisabledIcon from '@mui/icons-material/Error'
import NewIcon from '@mui/icons-material/NewReleases'
import PlatformIcon from '@mui/icons-material/Public'
import SystemIcon from '@mui/icons-material/Settings'
import FeaturedIcon from '@mui/icons-material/Star'
import VerifiedIcon from '@mui/icons-material/Verified'
import DegradedIcon from '@mui/icons-material/Warning'
import {
  Box,
  type SxProps,
  type Theme
} from '@mui/material'
import { GameChip, GameTooltip } from '../../game'
/**
 * EntityBadgeRow - Compact badge row for discovery cards
 *
 * Simplified badge row for card grids, providing:
 * - Featured status
 * - System/Platform designation
 * - Verification status
 * - Health status
 *
 * Note: For full badge system with chip variants and more options,
 * use components/common/EntityBadges instead.
 */

export type HealthStatus = 'healthy' | 'degraded' | 'disabled' | undefined

export interface EntityBadgeFlags {
  featured?: boolean
  is_system?: boolean
  is_platform?: boolean
  is_verified?: boolean
  is_new?: boolean
  health_status?: HealthStatus
}

export interface EntityBadgeRowProps {
  /** Entity with badge flags */
  entity: EntityBadgeFlags
  /** Which badges to show (defaults to all applicable) */
  show?: ('featured' | 'system' | 'platform' | 'verified' | 'health' | 'new')[]
  /** Badge size */
  size?: 'small' | 'medium'
  /** Use icon-only badges (no labels) */
  iconOnly?: boolean
  /** Additional styles */
  sx?: SxProps<Theme>
}

interface BadgeConfig {
  icon: React.ReactNode
  label: string
  color: 'warning' | 'info' | 'success' | 'error' | 'default' | 'primary' | 'secondary'
  tooltip: string
}

const BADGE_CONFIGS: Record<string, BadgeConfig> = {
  featured: {
    icon: <FeaturedIcon sx={{ fontSize: 14 }} />,
    label: 'Featured',
    color: 'warning',
    tooltip: 'Featured content',
  },
  system: {
    icon: <SystemIcon sx={{ fontSize: 14 }} />,
    label: 'System',
    color: 'info',
    tooltip: 'System-level entity',
  },
  platform: {
    icon: <PlatformIcon sx={{ fontSize: 14 }} />,
    label: 'Platform',
    color: 'primary',
    tooltip: 'Platform-wide entity',
  },
  verified: {
    icon: <VerifiedIcon sx={{ fontSize: 14 }} />,
    label: 'Verified',
    color: 'success',
    tooltip: 'Verified entity',
  },
  new: {
    icon: <NewIcon sx={{ fontSize: 14 }} />,
    label: 'New',
    color: 'secondary',
    tooltip: 'Recently created',
  },
}

const HEALTH_CONFIGS: Record<string, BadgeConfig> = {
  healthy: {
    icon: <HealthyIcon sx={{ fontSize: 14 }} />,
    label: 'Healthy',
    color: 'success',
    tooltip: 'Operating normally',
  },
  degraded: {
    icon: <DegradedIcon sx={{ fontSize: 14 }} />,
    label: 'Degraded',
    color: 'warning',
    tooltip: 'Experiencing issues',
  },
  disabled: {
    icon: <DisabledIcon sx={{ fontSize: 14 }} />,
    label: 'Disabled',
    color: 'error',
    tooltip: 'Currently disabled',
  },
}

/**
 * Renders a compact row of status badges for an entity card.
 *
 * @example
 * ```tsx
 * <EntityBadgeRow
 *   entity={{ featured: true, is_system: true, health_status: 'healthy' }}
 *   show={['featured', 'system', 'health']}
 *   iconOnly
 * />
 * ```
 */
export function EntityBadgeRow({
  entity,
  show,
  size = 'small',
  iconOnly = false,
  sx,
}: EntityBadgeRowProps) {
  const badges: React.ReactNode[] = []

  // Determine which badges to show
  const showSet = new Set(show || ['featured', 'system', 'platform', 'verified', 'health', 'new'])

  // Featured badge
  if (showSet.has('featured') && entity.featured) {
    badges.push(renderBadge('featured', BADGE_CONFIGS.featured, size, iconOnly))
  }

  // New badge
  if (showSet.has('new') && entity.is_new) {
    badges.push(renderBadge('new', BADGE_CONFIGS.new, size, iconOnly))
  }

  // Verified badge
  if (showSet.has('verified') && entity.is_verified) {
    badges.push(renderBadge('verified', BADGE_CONFIGS.verified, size, iconOnly))
  }

  // Platform badge (takes precedence over system)
  if (showSet.has('platform') && entity.is_platform) {
    badges.push(renderBadge('platform', BADGE_CONFIGS.platform, size, iconOnly))
  } else if (showSet.has('system') && entity.is_system) {
    badges.push(renderBadge('system', BADGE_CONFIGS.system, size, iconOnly))
  }

  // Health badge (only show non-healthy states by default, or all if explicitly requested)
  if (showSet.has('health') && entity.health_status) {
    const healthConfig = HEALTH_CONFIGS[entity.health_status]
    if (healthConfig && entity.health_status !== 'healthy') {
      badges.push(renderBadge(`health-${entity.health_status}`, healthConfig, size, iconOnly))
    }
  }

  if (badges.length === 0) {
    return null
  }

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 0.5,
        flexWrap: 'wrap',
        ...sx,
      }}
    >
      {badges}
    </Box>
  )
}

function renderBadge(
  key: string,
  config: BadgeConfig,
  size: 'small' | 'medium',
  iconOnly: boolean
): React.ReactNode {
  const chip = (
    <GameChip
      key={key}
      icon={iconOnly ? undefined : config.icon}
      label={iconOnly ? config.icon : config.label}
      color={config.color}
      size={size}
      sx={{
        height: size === 'small' ? 20 : 24,
        fontSize: size === 'small' ? '0.65rem' : '0.75rem',
        fontWeight: 500,
        ...(iconOnly && {
          '& .MuiChip-label': {
            px: 0.5,
            display: 'flex',
            alignItems: 'center',
          },
        }),
      }}
    />
  )

  return (
    <GameTooltip key={key} title={config.tooltip} arrow placement="top">
      {chip}
    </GameTooltip>
  )
}

/**
 * Check if an entity was created within the last N days
 */
export function isNewEntity(createdAt: string | undefined, daysThreshold = 7): boolean {
  if (!createdAt) return false
  const created = new Date(createdAt)
  const now = new Date()
  const diffDays = (now.getTime() - created.getTime()) / (1000 * 60 * 60 * 24)
  return diffDays <= daysThreshold
}

export default EntityBadgeRow
