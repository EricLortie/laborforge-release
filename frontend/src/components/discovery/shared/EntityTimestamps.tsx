import React from 'react'
import NewIcon from '@mui/icons-material/FiberNew'
import TimeIcon from '@mui/icons-material/Schedule'
import UpdateIcon from '@mui/icons-material/Update'
import {
  Box,
  Typography,
  type SxProps,
  type Theme
} from '@mui/material'
import { GameTooltip } from '../../game'
import { formatCompactRelativeTime } from '../../../utils/dateUtils'
/**
 * EntityTimestamps - Unified timestamp display for entity cards
 *
 * Provides consistent rendering of:
 * - Created date with relative time
 * - Updated date (if different from created)
 * - "New" and "Recently updated" indicators
 */

export interface EntityTimestampsProps {
  /** Creation timestamp (ISO string or Date) */
  createdAt?: string | Date
  /** Last update timestamp (ISO string or Date) */
  updatedAt?: string | Date
  /** Threshold in days for "new" badge (default: 7) */
  newThresholdDays?: number
  /** Threshold in days for "recently updated" badge (default: 3) */
  updatedThresholdDays?: number
  /** Show relative time (e.g., "2 days ago") vs absolute date */
  relative?: boolean
  /** Show both created and updated, or just most relevant */
  showBoth?: boolean
  /** Icon size in pixels */
  iconSize?: number
  /** Additional styles */
  sx?: SxProps<Theme>
}

/**
 * Renders timestamp information for entities with optional "new" indicators.
 *
 * @example
 * ```tsx
 * <EntityTimestamps
 *   createdAt="2026-03-05T10:00:00Z"
 *   updatedAt="2026-03-08T14:30:00Z"
 *   relative
 * />
 * ```
 */
export function EntityTimestamps({
  createdAt,
  updatedAt,
  newThresholdDays = 7,
  updatedThresholdDays = 3,
  relative = true,
  showBoth = false,
  iconSize = 14,
  sx,
}: EntityTimestampsProps) {
  const createdDate = createdAt ? new Date(createdAt) : null
  const updatedDate = updatedAt ? new Date(updatedAt) : null

  const isNew = createdDate ? isWithinDays(createdDate, newThresholdDays) : false
  const isRecentlyUpdated = updatedDate
    ? isWithinDays(updatedDate, updatedThresholdDays) &&
      (!createdDate || !isSameDay(createdDate, updatedDate))
    : false

  // Determine what to show
  const showCreated = createdDate && (showBoth || !isRecentlyUpdated)
  const showUpdated = updatedDate && (showBoth || isRecentlyUpdated)

  if (!showCreated && !showUpdated) {
    return null
  }

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 1.5,
        flexWrap: 'wrap',
        color: 'var(--game-text-muted)',
        ...sx,
      }}
    >
      {showCreated && (
        <GameTooltip
          title={createdDate ? formatAbsoluteDate(createdDate) : ''}
          arrow
          placement="top"
        >
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 0.5,
            }}
          >
            {isNew ? (
              <NewIcon sx={{ fontSize: iconSize, color: 'var(--game-success)' }} />
            ) : (
              <TimeIcon sx={{ fontSize: iconSize, opacity: 0.7 }} />
            )}
            <Typography
              variant="caption"
              sx={{
                fontSize: '0.7rem',
                fontWeight: isNew ? 600 : 400,
                color: isNew ? 'var(--game-success)' : 'inherit',
              }}
            >
              {isNew
                ? 'New'
                : relative
                ? formatCompactRelativeTime(createdDate!)
                : formatShortDate(createdDate!)}
            </Typography>
          </Box>
        </GameTooltip>
      )}

      {showUpdated && (
        <GameTooltip
          title={`Updated ${formatAbsoluteDate(updatedDate!)}`}
          arrow
          placement="top"
        >
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 0.5,
            }}
          >
            <UpdateIcon
              sx={{
                fontSize: iconSize,
                color: isRecentlyUpdated ? 'var(--game-info)' : undefined,
                opacity: isRecentlyUpdated ? 1 : 0.7,
              }}
            />
            <Typography
              variant="caption"
              sx={{
                fontSize: '0.7rem',
                fontWeight: isRecentlyUpdated ? 500 : 400,
                color: isRecentlyUpdated ? 'var(--game-info)' : 'inherit',
              }}
            >
              {isRecentlyUpdated
                ? 'Updated'
                : relative
                ? formatCompactRelativeTime(updatedDate!)
                : formatShortDate(updatedDate!)}
            </Typography>
          </Box>
        </GameTooltip>
      )}
    </Box>
  )
}

/**
 * Check if a date is within N days of now
 */
function isWithinDays(date: Date, days: number): boolean {
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffDays = diffMs / (1000 * 60 * 60 * 24)
  return diffDays >= 0 && diffDays <= days
}

/**
 * Check if two dates are the same day
 */
function isSameDay(d1: Date, d2: Date): boolean {
  return (
    d1.getFullYear() === d2.getFullYear() &&
    d1.getMonth() === d2.getMonth() &&
    d1.getDate() === d2.getDate()
  )
}

/**
 * Format short date (e.g., "Mar 8")
 */
function formatShortDate(date: Date): string {
  return date.toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
  })
}

/**
 * Format absolute date for tooltip (e.g., "March 8, 2026 at 2:30 PM")
 */
function formatAbsoluteDate(date: Date): string {
  return date.toLocaleString('en-US', {
    month: 'long',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

export default EntityTimestamps
