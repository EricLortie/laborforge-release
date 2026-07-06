import React from 'react'
import AdminIcon from '@mui/icons-material/AdminPanelSettings'
import HowToRegIcon from '@mui/icons-material/HowToReg'
import MemberIcon from '@mui/icons-material/Person'
import OwnerIcon from '@mui/icons-material/Star'
import SuperuserIcon from '@mui/icons-material/SupervisorAccount'
import ViewerIcon from '@mui/icons-material/Visibility'
import SchoolIcon from '@mui/icons-material/School'
import EditIcon from '@mui/icons-material/Edit'
import EngineeringIcon from '@mui/icons-material/Engineering'
import CollectionsIcon from '@mui/icons-material/Collections'
import ShieldIcon from '@mui/icons-material/Shield'
import GroupIcon from '@mui/icons-material/Group'
import { ChipProps } from '@mui/material'
import { GameChip, GameTooltip } from '../game'
import type { MembershipRoleInfo as ApiMembershipRoleInfo } from '../../api'
/**
 * MembershipBadge Component
 *
 * Displays a visual indicator for the viewer's membership role in an ecosystem.
 * Used in discovery pages to show users their relationship to content.
 *
 * Supports both legacy role slugs and dynamic role data from the API.
 */

// Legacy role types for backward compatibility
export type MembershipRole = 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | 'intern' | 'author' | 'contributor' | 'curator' | 'moderator' | string | null | undefined

/**
 * Rich role metadata used by the badge.  Aligned with the backend
 * ``MembershipRoleInfo`` schema at
 * ``modules/schemas/user.py::MembershipRoleInfo`` — see also
 * ``modules/api/discover.py::_discover_ecosystem_members``.
 */
export type MembershipRoleInfo = ApiMembershipRoleInfo

interface MembershipConfig {
  icon: React.ReactElement
  label: string
  color: ChipProps['color']
  tooltip: string
}

// Map icon names to components.  Keep in lockstep with the MUI icon names
// used in imports/packages/platform/system/membership_roles.yaml and any
// ecosystem-custom roles created through the CRUD API.  Unknown names fall
// back to MemberIcon via the || path in the render.
const ICON_MAP: Record<string, React.ReactElement> = {
  Star: <OwnerIcon fontSize="small" />,
  AdminPanelSettings: <AdminIcon fontSize="small" />,
  Person: <MemberIcon fontSize="small" />,
  HowToReg: <HowToRegIcon fontSize="small" />,
  Visibility: <ViewerIcon fontSize="small" />,
  SupervisorAccount: <SuperuserIcon fontSize="small" />,
  School: <SchoolIcon fontSize="small" />,
  Edit: <EditIcon fontSize="small" />,
  Engineering: <EngineeringIcon fontSize="small" />,
  Collections: <CollectionsIcon fontSize="small" />,
  Shield: <ShieldIcon fontSize="small" />,
  Group: <GroupIcon fontSize="small" />,
}

// Map color names to MUI chip colors
const COLOR_MAP: Record<string, ChipProps['color']> = {
  warning: 'warning',
  secondary: 'secondary',
  primary: 'primary',
  default: 'default',
  error: 'error',
  success: 'success',
  info: 'info',
}

// Legacy config for backward compatibility (when API doesn't provide rich role data)
const MEMBERSHIP_CONFIG: Record<string, MembershipConfig> = {
  owner: {
    icon: <OwnerIcon fontSize="small" />,
    label: 'Owner',
    color: 'warning',
    tooltip: 'You own this ecosystem',
  },
  admin: {
    icon: <AdminIcon fontSize="small" />,
    label: 'Admin',
    color: 'secondary',
    tooltip: 'You are an administrator of this ecosystem',
  },
  member: {
    icon: <MemberIcon fontSize="small" />,
    label: 'Member',
    color: 'primary',
    tooltip: 'You are a member of this ecosystem',
  },
  viewer: {
    icon: <ViewerIcon fontSize="small" />,
    label: 'Viewer',
    color: 'default',
    tooltip: 'You have view-only access to this ecosystem',
  },
  superuser: {
    icon: <SuperuserIcon fontSize="small" />,
    label: 'Superuser',
    color: 'error',
    tooltip: 'You have superuser access to all ecosystems',
  },
  // New roles
  intern: {
    icon: <SchoolIcon fontSize="small" />,
    label: 'Intern',
    color: 'info',
    tooltip: 'You are an intern in this ecosystem',
  },
  author: {
    icon: <EditIcon fontSize="small" />,
    label: 'Author',
    color: 'success',
    tooltip: 'You are an author in this ecosystem',
  },
  contributor: {
    icon: <EngineeringIcon fontSize="small" />,
    label: 'Contributor',
    color: 'primary',
    tooltip: 'You are a contributor in this ecosystem',
  },
  curator: {
    icon: <CollectionsIcon fontSize="small" />,
    label: 'Curator',
    color: 'secondary',
    tooltip: 'You are a curator in this ecosystem',
  },
  moderator: {
    icon: <ShieldIcon fontSize="small" />,
    label: 'Moderator',
    color: 'error',
    tooltip: 'You are a moderator in this ecosystem',
  },
}

export interface MembershipBadgeProps {
  /** The membership role slug to display (legacy) */
  role?: MembershipRole
  /** Rich role info from API (preferred) */
  roleInfo?: MembershipRoleInfo
  /** Size of the badge */
  size?: 'small' | 'medium'
  /** Whether to show the label text */
  showLabel?: boolean
  /** Whether to show the tooltip on hover */
  showTooltip?: boolean
  /**
   * Perspective for tooltip phrasing.  ``'self'`` (default) says
   * "You are a …"; ``'third-person'`` says "They are a …".  Use
   * third-person when the badge is rendered on *another* user's
   * profile or in a public member roster.
   */
  perspective?: 'self' | 'third-person'
  /** Custom sx styles */
  sx?: ChipProps['sx']
}

/**
 * Displays a badge indicating the viewer's membership role.
 *
 * Supports two modes:
 * 1. Legacy: Pass `role` as a string slug (uses hardcoded config)
 * 2. Dynamic: Pass `roleInfo` object from API (uses dynamic config)
 *
 * @example
 * ```tsx
 * // Legacy mode with role slug
 * <MembershipBadge role="intern" />
 *
 * // Dynamic mode with API data
 * <MembershipBadge roleInfo={{ role: 'intern', display_name: 'Intern', badge_color: 'info', badge_icon: 'School' }} />
 *
 * // Compact version (icon only)
 * <MembershipBadge role="member" showLabel={false} />
 * ```
 */
export function MembershipBadge({
  role,
  roleInfo,
  size = 'small',
  showLabel = true,
  showTooltip = true,
  perspective = 'self',
  sx,
}: MembershipBadgeProps) {
  // Don't render if no membership
  if (!role && !roleInfo) {
    return null
  }

  const subject = perspective === 'third-person' ? 'They are' : 'You are'

  let icon: React.ReactElement
  let label: string
  let color: ChipProps['color']
  let tooltip: string

  if (roleInfo) {
    // Dynamic mode: use API-provided role info
    icon = ICON_MAP[roleInfo.badge_icon || 'Person'] || <MemberIcon fontSize="small" />
    label = roleInfo.display_name
    color = COLOR_MAP[roleInfo.badge_color] || 'default'
    tooltip = `${subject} a ${roleInfo.display_name.toLowerCase()} in this ecosystem`
  } else if (role) {
    // Legacy mode: use hardcoded config
    const config = MEMBERSHIP_CONFIG[role]
    if (!config) {
      // Unknown role - render with defaults
      icon = <MemberIcon fontSize="small" />
      label = role.charAt(0).toUpperCase() + role.slice(1)
      color = 'default'
      tooltip = `${subject} a ${role} in this ecosystem`
    } else {
      icon = config.icon
      label = config.label
      color = config.color
      // If caller wants third-person phrasing, rewrite the hardcoded tooltip.
      tooltip = perspective === 'third-person'
        ? config.tooltip.replace(/^You are /, 'They are ')
        : config.tooltip
    }
  } else {
    return null
  }

  const chip = (
    <GameChip
      icon={icon}
      label={showLabel ? label : undefined}
      color={color}
      size={size}
      sx={{
        '& .MuiChip-icon': {
          marginLeft: showLabel ? undefined : '4px',
          marginRight: showLabel ? undefined : '-4px',
        },
        ...sx,
      }}
    />
  )

  if (showTooltip) {
    return (
      <GameTooltip title={tooltip} arrow>
        {chip}
      </GameTooltip>
    )
  }

  return chip
}

/**
 * Displays a "Can Join" badge for ecosystems the user can join.
 */
export function CanJoinBadge({
  size = 'small',
  showTooltip = true,
}: {
  size?: 'small' | 'medium'
  showTooltip?: boolean
}) {
  const chip = (
    <GameChip
      label="Join"
      color="success"
      size={size}
      variant="outlined"
    />
  )

  if (showTooltip) {
    return (
      <GameTooltip title="You can join this ecosystem" arrow>
        {chip}
      </GameTooltip>
    )
  }

  return chip
}

export default MembershipBadge
