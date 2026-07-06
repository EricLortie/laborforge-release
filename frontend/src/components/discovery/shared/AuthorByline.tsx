import React from 'react'
import EcosystemIcon from '@mui/icons-material/Business'
import PersonIcon from '@mui/icons-material/Person'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Avatar,
  Box,
  Typography,
  type SxProps,
  type Theme
} from '@mui/material'
import { Link } from 'react-router-dom'
import { GameTooltip } from '../../game'
/**
 * AuthorByline - Unified author/creator display for entity cards
 *
 * Provides consistent rendering of:
 * - User avatar (image or initials)
 * - Display name with optional link
 * - Ecosystem attribution
 * - Role badge
 */

export type AuthorType = 'user' | 'agent' | 'ecosystem' | 'system'

export interface AuthorInfo {
  /** Author ID (user_id, agent_id, or ecosystem_id) */
  id?: number | string
  /** Display name */
  name: string
  /** Avatar URL */
  avatarUrl?: string
  /** Author type */
  type?: AuthorType
  /** Ecosystem slug for routing */
  ecosystemSlug?: string
  /** Additional badge/role label */
  role?: string
}

export interface AuthorBylineProps {
  /** Author information */
  author: AuthorInfo
  /** Whether author name is clickable */
  linkable?: boolean
  /** Show "by" prefix */
  showPrefix?: boolean
  /** Prefix text (default: "by") */
  prefix?: string
  /** Avatar size */
  avatarSize?: number
  /** Additional styles */
  sx?: SxProps<Theme>
}

/**
 * Renders an author attribution with avatar and name.
 *
 * @example
 * ```tsx
 * <AuthorByline
 *   author={{
 *     name: "John Doe",
 *     avatarUrl: "/avatar.jpg",
 *     type: "user",
 *     ecosystemSlug: "admin"
 *   }}
 *   linkable
 *   showPrefix
 * />
 * ```
 */
export function AuthorByline({
  author,
  linkable = false,
  showPrefix = true,
  prefix = 'by',
  avatarSize = 20,
  sx,
}: AuthorBylineProps) {
  const { name, avatarUrl, type = 'user', ecosystemSlug, role } = author

  const authorLink = linkable && ecosystemSlug
    ? getAuthorLink(author)
    : null

  const avatarContent = avatarUrl ? (
    <Avatar
      src={avatarUrl}
      alt={name}
      sx={{
        width: avatarSize,
        height: avatarSize,
        fontSize: avatarSize * 0.5,
      }}
    />
  ) : (
    <Avatar
      sx={{
        width: avatarSize,
        height: avatarSize,
        fontSize: avatarSize * 0.5,
        bgcolor: getAvatarColor(type),
      }}
    >
      {getAuthorIcon(type, avatarSize * 0.6)}
    </Avatar>
  )

  const nameElement = (
    <Typography
      variant="caption"
      sx={{
        fontSize: '0.75rem',
        fontWeight: 500,
        color: linkable ? 'var(--game-primary)' : 'var(--game-text-secondary)',
        '&:hover': linkable ? { textDecoration: 'underline' } : {},
      }}
    >
      {name}
    </Typography>
  )

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 0.75,
        ...sx,
      }}
    >
      {showPrefix && (
        <Typography
          variant="caption"
          sx={{
            fontSize: '0.7rem',
            color: 'var(--game-text-muted)',
            opacity: 0.8,
          }}
        >
          {prefix}
        </Typography>
      )}

      <GameTooltip title={`View ${name}'s profile`} arrow placement="top" disableHoverListener={!linkable}>
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 0.5,
          }}
        >
          {avatarContent}
          {authorLink ? (
            <Link to={authorLink} style={{ textDecoration: 'none' }}>
              {nameElement}
            </Link>
          ) : (
            nameElement
          )}
        </Box>
      </GameTooltip>

      {role && (
        <Typography
          variant="caption"
          sx={{
            fontSize: '0.65rem',
            color: 'var(--game-text-muted)',
            bgcolor: 'rgba(255, 255, 255, 0.05)',
            px: 0.75,
            py: 0.25,
            borderRadius: 0.5,
          }}
        >
          {role}
        </Typography>
      )}
    </Box>
  )
}

/**
 * Get link for author based on type
 */
function getAuthorLink(author: AuthorInfo): string | null {
  const { type = 'user', ecosystemSlug, id } = author
  if (!ecosystemSlug || !id) return null

  switch (type) {
    case 'user':
      return null
    case 'agent':
      return null
    case 'ecosystem':
      return `/discover/ecosystem/${ecosystemSlug}`
    default:
      return null
  }
}

/**
 * Get avatar background color based on author type
 */
function getAvatarColor(type: AuthorType): string {
  switch (type) {
    case 'user':
      return 'var(--game-primary)'
    case 'agent':
      return 'var(--game-accent)'
    case 'ecosystem':
      return 'var(--game-secondary)'
    case 'system':
      return 'var(--game-warning)'
    default:
      return 'var(--game-primary)'
  }
}

/**
 * Get icon for author type
 */
function getAuthorIcon(type: AuthorType, size: number): React.ReactNode {
  const iconSx = { fontSize: size }
  switch (type) {
    case 'user':
      return <PersonIcon sx={iconSx} />
    case 'agent':
      return <AgentIcon sx={iconSx} />
    case 'ecosystem':
      return <EcosystemIcon sx={iconSx} />
    case 'system':
      return <AgentIcon sx={iconSx} />
    default:
      return <PersonIcon sx={iconSx} />
  }
}

/**
 * Helper to extract author info from common entity shapes
 */
export function extractAuthorInfo(
  entity: {
    created_by_user?: { id: number; display_name?: string; avatar_url?: string }
    creator?: { id: number; display_name?: string; avatar_url?: string }
    owner?: { id: number; display_name?: string; avatar_url?: string }
    ecosystem?: { id: number; name: string; slug: string }
    agent?: { id: number; name: string }
  },
  fallbackType: AuthorType = 'user'
): AuthorInfo | null {
  // Try created_by_user first
  if (entity.created_by_user) {
    return {
      id: entity.created_by_user.id,
      name: entity.created_by_user.display_name || 'Unknown',
      avatarUrl: entity.created_by_user.avatar_url,
      type: 'user',
      ecosystemSlug: entity.ecosystem?.slug,
    }
  }

  // Try creator
  if (entity.creator) {
    return {
      id: entity.creator.id,
      name: entity.creator.display_name || 'Unknown',
      avatarUrl: entity.creator.avatar_url,
      type: 'user',
      ecosystemSlug: entity.ecosystem?.slug,
    }
  }

  // Try owner
  if (entity.owner) {
    return {
      id: entity.owner.id,
      name: entity.owner.display_name || 'Unknown',
      avatarUrl: entity.owner.avatar_url,
      type: 'user',
      ecosystemSlug: entity.ecosystem?.slug,
    }
  }

  // Try agent
  if (entity.agent) {
    return {
      id: entity.agent.id,
      name: entity.agent.name,
      type: 'agent',
      ecosystemSlug: entity.ecosystem?.slug,
    }
  }

  // Fall back to ecosystem
  if (entity.ecosystem) {
    return {
      id: entity.ecosystem.id,
      name: entity.ecosystem.name,
      type: 'ecosystem',
      ecosystemSlug: entity.ecosystem.slug,
    }
  }

  return null
}

export default AuthorByline
