import React from 'react'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import {
  Box,
  IconButton,
  Skeleton,
  SxProps,
  Theme,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { CardStatsRow } from './CardStatsRow'
import type { StatItem } from './CardStatsRow'
import { SafeAvatar } from './SafeAvatar'
import { GameTooltip } from '../game'
/**
 * EntityDetailHeader
 *
 * Standardized header component for entity detail pages.
 * Provides consistent hero section with avatar, title, badges, and actions.
 *
 * Features:
 * - Large avatar/icon display
 * - Title with badges
 * - Subtitle and description
 * - Stats row
 * - Action buttons
 * - Back navigation
 * - Responsive layout
 */

// =============================================================================
// TYPES
// =============================================================================

export interface EntityDetailHeaderProps {
  /** Entity title/name */
  title: string
  /** Subtitle (e.g., slug, category) */
  subtitle?: string
  /** Description text */
  description?: string
  /** Avatar configuration */
  avatar?: {
    src?: string | null
    fallback: string
    icon?: React.ReactNode
    size?: 'sm' | 'md' | 'lg'
    glowColor?: string
  }
  /** Badges to display next to title */
  badges?: React.ReactNode
  /** Stats to display */
  stats?: StatItem[]
  /** Action buttons */
  actions?: React.ReactNode
  /** Back link configuration */
  backLink?: {
    label: string
    href: string
  }
  /** Ecosystem/context label */
  contextLabel?: string
  /** Is loading */
  isLoading?: boolean
  /** Cover image URL */
  coverImage?: string
  /** Additional content below header */
  children?: React.ReactNode
  /** Additional styling */
  sx?: SxProps<Theme>
}

// =============================================================================
// CONSTANTS
// =============================================================================

const AVATAR_SIZES = {
  sm: { size: 64, fontSize: '1.5rem', iconSize: 32 },
  md: { size: 96, fontSize: '2rem', iconSize: 48 },
  lg: { size: 128, fontSize: '2.5rem', iconSize: 64 },
}

// =============================================================================
// COMPONENT
// =============================================================================

export function EntityDetailHeader({
  title,
  subtitle,
  description,
  avatar,
  badges,
  stats,
  actions,
  backLink,
  contextLabel,
  isLoading = false,
  coverImage,
  children,
  sx,
}: EntityDetailHeaderProps) {
  const navigate = useNavigate()
  const avatarConfig = avatar ? AVATAR_SIZES[avatar.size || 'md'] : AVATAR_SIZES.md

  // Handle back navigation
  const handleBack = () => {
    if (backLink?.href) {
      navigate(backLink.href)
    } else {
      navigate(-1)
    }
  }

  // Loading state
  if (isLoading) {
    return (
      <Box sx={{ mb: 4, ...sx }}>
        {/* Back button skeleton */}
        <Skeleton variant="rectangular" width={100} height={32} sx={{ mb: 2, borderRadius: 1 }} />

        {/* Main content skeleton */}
        <Box sx={{ display: 'flex', gap: 3 }}>
          <Skeleton variant="circular" width={avatarConfig.size} height={avatarConfig.size} />
          <Box sx={{ flex: 1 }}>
            <Skeleton variant="text" width="40%" height={40} />
            <Skeleton variant="text" width="60%" height={24} sx={{ mt: 1 }} />
            <Skeleton variant="text" width="80%" height={20} sx={{ mt: 1 }} />
          </Box>
        </Box>
      </Box>
    )
  }

  return (
    <Box
      component="header"
      sx={{
        mb: 4,
        ...sx,
      }}
    >
      {/* Cover Image */}
      {coverImage && (
        <Box
          sx={{
            height: { xs: 120, sm: 160, md: 200 },
            mb: -6,
            mx: -3,
            mt: -3,
            backgroundImage: `url(${coverImage})`,
            backgroundSize: 'cover',
            backgroundPosition: 'center',
            position: 'relative',
            '&::after': {
              content: '""',
              position: 'absolute',
              inset: 0,
              background: 'linear-gradient(180deg, transparent 40%, var(--game-surface-dark) 100%)',
            },
          }}
        />
      )}

      {/* Back Button */}
      {backLink && (
        <Box sx={{ mb: 2, position: 'relative', zIndex: 1 }}>
          <GameTooltip title={`Back to ${backLink.label}`}>
            <IconButton
              onClick={handleBack}
              size="small"
              sx={{
                color: 'var(--game-text-secondary)',
                bgcolor: coverImage ? 'rgba(0, 0, 0, 0.5)' : 'transparent',
                '&:hover': {
                  color: 'var(--game-primary)',
                  bgcolor: coverImage ? 'rgba(0, 0, 0, 0.7)' : 'rgba(0, 240, 255, 0.1)',
                },
              }}
            >
              <ArrowBackIcon />
            </IconButton>
          </GameTooltip>
        </Box>
      )}

      {/* Main Header Content */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'flex-start',
          gap: { xs: 2, sm: 3 },
          flexWrap: { xs: 'wrap', sm: 'nowrap' },
          position: 'relative',
          zIndex: 1,
        }}
      >
        {/* Avatar */}
        {avatar && (
          <SafeAvatar
            src={avatar.src}
            alt={title}
            sx={{
              width: avatarConfig.size,
              height: avatarConfig.size,
              fontSize: avatarConfig.fontSize,
              bgcolor: avatar.src ? 'transparent' : (avatar.glowColor || 'var(--game-primary)'),
              color: 'var(--game-surface-dark)',
              border: '4px solid',
              borderColor: avatar.glowColor || 'var(--game-primary)',
              boxShadow: `0 0 24px ${avatar.glowColor || 'var(--game-primary)'}60`,
              flexShrink: 0,
              '& svg': {
                fontSize: avatarConfig.iconSize,
              },
            }}
          >
            {avatar.icon || avatar.fallback}
          </SafeAvatar>
        )}

        {/* Text Content */}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          {/* Context Label */}
          {contextLabel && (
            <Typography
              variant="overline"
              sx={{
                color: 'var(--game-primary)',
                fontWeight: 600,
                letterSpacing: '0.1em',
                mb: 0.5,
                display: 'block',
              }}
            >
              {contextLabel}
            </Typography>
          )}

          {/* Title Row with Badges */}
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 1,
              flexWrap: 'wrap',
              mb: 0.5,
            }}
          >
            <Typography
              variant="h4"
              component="h1"
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontWeight: 700,
                color: 'var(--game-text-primary)',
                lineHeight: 1.2,
              }}
            >
              {title}
            </Typography>
            {badges}
          </Box>

          {/* Subtitle */}
          {subtitle && (
            <Typography
              variant="body2"
              sx={{
                color: 'var(--game-text-muted)',
                fontFamily: 'monospace',
                mb: 1,
              }}
            >
              {subtitle}
            </Typography>
          )}

          {/* Description */}
          {description && (
            <Typography
              variant="body1"
              sx={{
                color: 'var(--game-text-secondary)',
                lineHeight: 1.6,
                maxWidth: 700,
              }}
            >
              {description}
            </Typography>
          )}

          {/* Stats Row */}
          {stats && stats.length > 0 && (
            <CardStatsRow
              stats={stats}
              variant="flex-start"
              borderTop={false}
              padding={0}
              gap={3}
              iconSize={16}
              sx={{ mt: 2 }}
            />
          )}
        </Box>

        {/* Actions */}
        {actions && (
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 1,
              flexShrink: 0,
              mt: { xs: 0, sm: 0 },
              width: { xs: '100%', sm: 'auto' },
              justifyContent: { xs: 'stretch', sm: 'flex-end' },
              '& > *': {
                flex: { xs: 1, sm: 'none' },
              },
            }}
          >
            {actions}
          </Box>
        )}
      </Box>

      {/* Additional Content */}
      {children}
    </Box>
  )
}

// =============================================================================
// COMPACT VARIANT
// =============================================================================

export interface EntityDetailHeaderCompactProps {
  /** Entity title/name */
  title: string
  /** Subtitle */
  subtitle?: string
  /** Back navigation */
  onBack?: () => void
  /** Action buttons */
  actions?: React.ReactNode
  /** Badges */
  badges?: React.ReactNode
  /** Additional styling */
  sx?: SxProps<Theme>
}

/**
 * EntityDetailHeaderCompact - Minimal header for secondary detail views
 */
export function EntityDetailHeaderCompact({
  title,
  subtitle,
  onBack,
  actions,
  badges,
  sx,
}: EntityDetailHeaderCompactProps) {
  return (
    <Box
      component="header"
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 2,
        mb: 3,
        pb: 2,
        borderBottom: '1px solid var(--game-border-subtle)',
        ...sx,
      }}
    >
      {/* Back Button */}
      {onBack && (
        <IconButton
          onClick={onBack}
          size="small"
          sx={{
            color: 'var(--game-text-secondary)',
            '&:hover': {
              color: 'var(--game-primary)',
            },
          }}
        >
          <ArrowBackIcon />
        </IconButton>
      )}

      {/* Title */}
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
          <Typography
            variant="h6"
            component="h1"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 600,
              color: 'var(--game-text-primary)',
            }}
          >
            {title}
          </Typography>
          {badges}
        </Box>
        {subtitle && (
          <Typography
            variant="caption"
            sx={{
              color: 'var(--game-text-muted)',
            }}
          >
            {subtitle}
          </Typography>
        )}
      </Box>

      {/* Actions */}
      {actions}
    </Box>
  )
}

export default EntityDetailHeader
