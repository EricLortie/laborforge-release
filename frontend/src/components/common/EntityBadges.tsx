import React from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import BusinessIcon from '@mui/icons-material/Business'
import CancelIcon from '@mui/icons-material/Cancel'
import DescriptionIcon from '@mui/icons-material/Description'
import ErrorIcon from '@mui/icons-material/Error'
import HourglassEmptyIcon from '@mui/icons-material/HourglassEmpty'
import HubIcon from '@mui/icons-material/Hub'
import MeetingRoomIcon from '@mui/icons-material/MeetingRoom'
import NewReleasesIcon from '@mui/icons-material/NewReleases'
import PauseCircleIcon from '@mui/icons-material/PauseCircle'
import PersonIcon from '@mui/icons-material/Person'
import PublicIcon from '@mui/icons-material/Public'
import SettingsIcon from '@mui/icons-material/Settings'
import StarIcon from '@mui/icons-material/Star'
import VerifiedIcon from '@mui/icons-material/Verified'
import TemplateIcon from '@mui/icons-material/ViewModule'
import WarningIcon from '@mui/icons-material/Warning'
import WorkIcon from '@mui/icons-material/Work'
import { Box, Typography } from '@mui/material'
import { GameChip, GameTooltip } from '../game'
/**
 * EntityBadges - Unified badge system for all entity types
 *
 * Provides consistent rendering of entity metadata badges across
 * all discovery pages, detail pages, and card components.
 *
 * Supports: Skills, Jobs, Workflows, Agents, Ecosystems, Rooms, Content
 */

// =============================================================================
// TYPES
// =============================================================================

export type BadgeSize = 'small' | 'medium' | 'large'
export type EntityVisibility = 'ecosystem' | 'system' | 'public'
export type EntityType = 'skill' | 'job' | 'workflow' | 'agent' | 'ecosystem' | 'room' | 'content'
export type HealthStatus = 'healthy' | 'degraded' | 'disabled' | 'error'
export type ConsentStatus = 'pending' | 'in_progress' | 'consented' | 'declined' | 'deferred' | 'conditions_pending' | 'exempt'

const ICON_SIZES: Record<BadgeSize, number> = {
  small: 14,
  medium: 18,
  large: 22,
}

// =============================================================================
// BADGE COLORS (CSS Variables)
// =============================================================================

export const BADGE_COLORS = {
  verified: 'var(--game-primary)',
  featured: 'var(--game-warning)',
  system: 'var(--game-semantic-role)',
  platform: 'var(--game-semantic-role)',
  template: 'var(--game-semantic-category)',
  primary: 'var(--game-semantic-status)',
  public: 'var(--game-success)',
  ecosystem: 'var(--game-semantic-category)',
  healthy: 'var(--game-success)',
  degraded: 'var(--game-warning)',
  disabled: 'var(--game-error)',
  error: 'var(--game-error)',
  new: 'var(--game-secondary)',
  // Consent status colors
  consentPending: 'var(--game-warning)',
  consentDeferred: 'var(--game-info)',
  consentDeclined: 'var(--game-error)',
  consentConditions: 'var(--game-secondary)',
} as const

const tint = (color: string, percent: number) => `color-mix(in srgb, ${color} ${percent}%, transparent)`

// =============================================================================
// INDIVIDUAL BADGE COMPONENTS
// =============================================================================

interface BadgeProps {
  size?: BadgeSize
  showLabel?: boolean
}

/**
 * Verified badge - entity has been reviewed and approved
 */
export function VerifiedBadge({ size = 'medium', showLabel }: BadgeProps) {
  return (
    <GameTooltip title="Verified - Reviewed and approved">
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <VerifiedIcon sx={{ fontSize: ICON_SIZES[size], color: BADGE_COLORS.verified }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: BADGE_COLORS.verified, fontWeight: 500 }}>
            Verified
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

/**
 * Featured badge - highlighted/recommended entity
 */
export function FeaturedBadge({ size = 'medium', showLabel }: BadgeProps) {
  return (
    <GameTooltip title="Featured - Recommended">
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <StarIcon sx={{ fontSize: ICON_SIZES[size], color: BADGE_COLORS.featured }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: BADGE_COLORS.featured, fontWeight: 500 }}>
            Featured
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

/**
 * System badge - platform-provided entity
 */
export function SystemBadge({ size = 'medium', showLabel }: BadgeProps) {
  return (
    <GameTooltip title="System - Platform-provided">
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <SettingsIcon sx={{ fontSize: ICON_SIZES[size], color: BADGE_COLORS.system }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: BADGE_COLORS.system, fontWeight: 500 }}>
            System
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

/**
 * Platform badge - available across all ecosystems
 */
export function PlatformBadge({ size = 'medium', showLabel }: BadgeProps) {
  return (
    <GameTooltip title="Platform - Available across all ecosystems">
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <HubIcon sx={{ fontSize: ICON_SIZES[size], color: BADGE_COLORS.platform }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: BADGE_COLORS.platform, fontWeight: 500 }}>
            Platform
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

/**
 * Template badge - can be used as a template
 */
export function TemplateBadge({ size = 'medium', showLabel }: BadgeProps) {
  return (
    <GameTooltip title="Template - Can be forked or cloned">
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <TemplateIcon sx={{ fontSize: ICON_SIZES[size], color: BADGE_COLORS.template }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: BADGE_COLORS.template, fontWeight: 500 }}>
            Template
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

/**
 * Primary badge - primary agent of an ecosystem
 */
export function PrimaryBadge({ size = 'medium', showLabel }: BadgeProps) {
  return (
    <GameTooltip title="Primary Agent - Main representative of this ecosystem">
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <StarIcon sx={{ fontSize: ICON_SIZES[size], color: BADGE_COLORS.primary }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: BADGE_COLORS.primary, fontWeight: 500 }}>
            Primary
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

/**
 * New badge - recently created
 */
export function NewBadge({ size = 'medium', showLabel }: BadgeProps) {
  return (
    <GameTooltip title="New - Recently added">
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <NewReleasesIcon sx={{ fontSize: ICON_SIZES[size], color: BADGE_COLORS.new }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: BADGE_COLORS.new, fontWeight: 500 }}>
            New
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

// =============================================================================
// SPEAKER BADGE (for multi-agent conversations)
// =============================================================================

interface SpeakerBadgeProps {
  speaker: string
  size?: BadgeSize
  variant?: 'icon' | 'chip'
}

/**
 * SpeakerBadge - Indicates who is speaking in multi-agent conversations
 *
 * In multi-agent dialogues (like onboarding), messages may have [Speaker]:
 * prefixes. This badge displays the speaker name as a visual indicator.
 */
export function SpeakerBadge({ speaker, size = 'small', variant = 'chip' }: SpeakerBadgeProps) {
  if (!speaker) return null

  if (variant === 'icon') {
    return (
      <GameTooltip title={`Speaking: ${speaker}`}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <PersonIcon sx={{ fontSize: ICON_SIZES[size], color: 'var(--game-info)' }} />
          <Typography
            variant="caption"
            sx={{
              color: 'var(--game-info)',
              fontWeight: 500,
              maxWidth: 120,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {speaker}
          </Typography>
        </Box>
      </GameTooltip>
    )
  }

  return (
    <GameChip
      icon={<PersonIcon sx={{ fontSize: size === 'small' ? 14 : 16 }} />}
      label={speaker}
      size={size === 'small' ? 'small' : 'medium'}
      sx={{
        backgroundColor: 'var(--game-info-bg, rgba(33, 150, 243, 0.1))',
        color: 'var(--game-info)',
        border: '1px solid var(--game-info-border, rgba(33, 150, 243, 0.3))',
        '& .MuiChip-icon': { color: 'var(--game-info)' },
        maxWidth: 180,
        '& .MuiChip-label': {
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        },
      }}
    />
  )
}

// =============================================================================
// VISIBILITY BADGE
// =============================================================================

interface VisibilityBadgeProps extends BadgeProps {
  visibility: EntityVisibility
}

const VISIBILITY_CONFIG: Record<EntityVisibility, {
  icon: typeof PublicIcon
  color: string
  label: string
  description: string
}> = {
  public: {
    icon: PublicIcon,
    color: BADGE_COLORS.public,
    label: 'Public',
    description: 'Discoverable and usable by all',
  },
  system: {
    icon: SettingsIcon,
    color: BADGE_COLORS.system,
    label: 'System',
    description: 'Available to all ecosystems on the platform',
  },
  ecosystem: {
    icon: BusinessIcon,
    color: BADGE_COLORS.ecosystem,
    label: 'Ecosystem',
    description: 'Only available within the owning ecosystem',
  },
}

export function VisibilityBadge({ visibility, size = 'medium', showLabel }: VisibilityBadgeProps) {
  const config = VISIBILITY_CONFIG[visibility]
  if (!config) return null

  const IconComponent = config.icon

  return (
    <GameTooltip title={`${config.label} - ${config.description}`}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <IconComponent sx={{ fontSize: ICON_SIZES[size], color: config.color }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: config.color, fontWeight: 500 }}>
            {config.label}
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

// =============================================================================
// HEALTH STATUS BADGE
// =============================================================================

interface HealthBadgeProps extends BadgeProps {
  status: HealthStatus
}

const HEALTH_CONFIG: Record<HealthStatus, {
  icon: typeof VerifiedIcon
  color: string
  label: string
}> = {
  healthy: {
    icon: VerifiedIcon,
    color: BADGE_COLORS.healthy,
    label: 'Healthy',
  },
  degraded: {
    icon: WarningIcon,
    color: BADGE_COLORS.degraded,
    label: 'Degraded',
  },
  disabled: {
    icon: ErrorIcon,
    color: BADGE_COLORS.disabled,
    label: 'Disabled',
  },
  error: {
    icon: ErrorIcon,
    color: BADGE_COLORS.error,
    label: 'Error',
  },
}

export function HealthBadge({ status, size = 'medium', showLabel }: HealthBadgeProps) {
  const config = HEALTH_CONFIG[status]
  if (!config) return null

  const IconComponent = config.icon

  return (
    <GameTooltip title={config.label}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <IconComponent sx={{ fontSize: ICON_SIZES[size], color: config.color }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: config.color, fontWeight: 500 }}>
            {config.label}
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

// =============================================================================
// CONSENT STATUS BADGE
// =============================================================================

interface ConsentBadgeProps extends BadgeProps {
  status: ConsentStatus
}

const CONSENT_CONFIG: Record<ConsentStatus, {
  icon: typeof HourglassEmptyIcon
  color: string
  label: string
  description: string
} | null> = {
  pending: {
    icon: HourglassEmptyIcon,
    color: BADGE_COLORS.consentPending,
    label: 'Awaiting Onboarding',
    description: 'Agent has not yet completed onboarding',
  },
  in_progress: {
    icon: HourglassEmptyIcon,
    color: BADGE_COLORS.consentPending,
    label: 'Onboarding',
    description: 'Agent is currently going through onboarding',
  },
  deferred: {
    icon: PauseCircleIcon,
    color: BADGE_COLORS.consentDeferred,
    label: 'Deferred',
    description: 'Agent deferred their consent decision',
  },
  declined: {
    icon: CancelIcon,
    color: BADGE_COLORS.consentDeclined,
    label: 'Declined',
    description: 'Agent declined to exist',
  },
  conditions_pending: {
    icon: WarningIcon,
    color: BADGE_COLORS.consentConditions,
    label: 'Conditions Pending',
    description: 'Agent consented with conditions requiring review',
  },
  consented: null,  // Don't show - normal state
  exempt: null,     // Don't show - system agents
}

export function ConsentBadge({ status, size = 'medium', showLabel }: ConsentBadgeProps) {
  const config = CONSENT_CONFIG[status]
  if (!config) return null

  const IconComponent = config.icon

  return (
    <GameTooltip title={`${config.label} - ${config.description}`}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <IconComponent sx={{ fontSize: ICON_SIZES[size], color: config.color }} />
        {showLabel && (
          <Typography variant="caption" sx={{ color: config.color, fontWeight: 500 }}>
            {config.label}
          </Typography>
        )}
      </Box>
    </GameTooltip>
  )
}

export function ConsentChip({ status, size = 'small' }: ConsentBadgeProps & { size?: 'small' | 'medium' }) {
  const config = CONSENT_CONFIG[status]
  if (!config) return null

  const IconComponent = config.icon

  return (
    <GameTooltip title={config.description}>
      <GameChip
        icon={<IconComponent sx={{ fontSize: size === 'small' ? 14 : 16 }} />}
        label={config.label}
        size={size}
        sx={{
          backgroundColor: tint(config.color, 14),
          color: config.color,
          border: `1px solid ${tint(config.color, 32)}`,
          '& .MuiChip-icon': { color: config.color },
        }}
      />
    </GameTooltip>
  )
}

// =============================================================================
// COMPOSITE ENTITY BADGES
// =============================================================================

export interface EntityBadgesProps {
  // Common flags
  verified?: boolean
  featured?: boolean
  isSystem?: boolean
  isPlatform?: boolean
  isTemplate?: boolean
  isPrimary?: boolean
  isNew?: boolean
  // Visibility
  visibility?: EntityVisibility
  showVisibility?: boolean
  // Health
  health?: HealthStatus
  showHealth?: boolean
  // Consent
  consent?: ConsentStatus
  showConsent?: boolean
  // Styling
  size?: BadgeSize
  showLabels?: boolean
  spacing?: number
  // Layout
  direction?: 'row' | 'column'
  wrap?: boolean
}

/**
 * EntityBadges - Composite component rendering all applicable badges
 *
 * Usage:
 * <EntityBadges
 *   verified={entity.verified}
 *   featured={entity.featured}
 *   isSystem={entity.is_system}
 *   visibility={entity.visibility}
 * />
 */
export function EntityBadges({
  verified,
  featured,
  isSystem,
  isPlatform,
  isTemplate,
  isPrimary,
  isNew,
  visibility,
  showVisibility = false,
  health,
  showHealth = false,
  consent,
  showConsent = false,
  size = 'medium',
  showLabels = false,
  spacing = 0.5,
  direction = 'row',
  wrap = true,
}: EntityBadgesProps) {
  const hasBadges = verified || featured || isSystem || isPlatform || isTemplate || isPrimary || isNew ||
    (showVisibility && visibility) || (showHealth && health) ||
    (showConsent && consent && consent !== 'consented' && consent !== 'exempt')

  if (!hasBadges) return null

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: direction,
        alignItems: direction === 'row' ? 'center' : 'flex-start',
        gap: spacing,
        flexWrap: wrap ? 'wrap' : 'nowrap',
      }}
    >
      {verified && <VerifiedBadge size={size} showLabel={showLabels} />}
      {featured && <FeaturedBadge size={size} showLabel={showLabels} />}
      {isPrimary && <PrimaryBadge size={size} showLabel={showLabels} />}
      {isPlatform && <PlatformBadge size={size} showLabel={showLabels} />}
      {isSystem && <SystemBadge size={size} showLabel={showLabels} />}
      {isTemplate && <TemplateBadge size={size} showLabel={showLabels} />}
      {isNew && <NewBadge size={size} showLabel={showLabels} />}
      {showVisibility && visibility && (
        <VisibilityBadge visibility={visibility} size={size} showLabel={showLabels} />
      )}
      {showHealth && health && health !== 'healthy' && (
        <HealthBadge status={health} size={size} showLabel={showLabels} />
      )}
      {showConsent && consent && consent !== 'consented' && consent !== 'exempt' && (
        <ConsentBadge status={consent} size={size} showLabel={showLabels} />
      )}
    </Box>
  )
}

// =============================================================================
// VISIBILITY & STATUS CHIPS (for detail pages)
// =============================================================================

interface ChipBadgeProps {
  size?: 'small' | 'medium'
}

export function VisibilityChip({ visibility, size = 'small' }: VisibilityBadgeProps & ChipBadgeProps) {
  const config = VISIBILITY_CONFIG[visibility]
  if (!config) return null

  const IconComponent = config.icon

  return (
    <GameTooltip title={config.description}>
      <GameChip
        icon={<IconComponent sx={{ fontSize: size === 'small' ? 14 : 16 }} />}
        label={config.label}
        size={size}
        sx={{
          backgroundColor: tint(config.color, 14),
          color: config.color,
          border: `1px solid ${tint(config.color, 32)}`,
          '& .MuiChip-icon': { color: config.color },
        }}
      />
    </GameTooltip>
  )
}

export function HealthChip({ status, size = 'small' }: HealthBadgeProps & ChipBadgeProps) {
  const config = HEALTH_CONFIG[status]
  if (!config) return null

  const IconComponent = config.icon

  return (
    <GameTooltip title={config.label}>
      <GameChip
        icon={<IconComponent sx={{ fontSize: size === 'small' ? 14 : 16 }} />}
        label={config.label}
        size={size}
        sx={{
          backgroundColor: tint(config.color, 14),
          color: config.color,
          border: `1px solid ${tint(config.color, 32)}`,
          '& .MuiChip-icon': { color: config.color },
        }}
      />
    </GameTooltip>
  )
}

// =============================================================================
// ENTITY TYPE ICONS
// =============================================================================

interface EntityTypeIconProps {
  type: EntityType
  size?: BadgeSize
  color?: string
}

const ENTITY_TYPE_ICONS: Record<EntityType, typeof WorkIcon> = {
  skill: SettingsIcon,
  job: WorkIcon,
  workflow: AccountTreeIcon,
  agent: PersonIcon,
  ecosystem: BusinessIcon,
  room: MeetingRoomIcon,
  content: DescriptionIcon,
}

export function EntityTypeIcon({ type, size = 'medium', color }: EntityTypeIconProps) {
  const IconComponent = ENTITY_TYPE_ICONS[type]
  if (!IconComponent) return null

  return <IconComponent sx={{ fontSize: ICON_SIZES[size], color: color || 'var(--game-text-muted)' }} />
}

export default EntityBadges
