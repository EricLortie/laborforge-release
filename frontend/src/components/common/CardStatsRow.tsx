import React from 'react'
import {
  Box,
  SxProps,
  Theme,
  Typography
} from '@mui/material'
import { GameTooltip } from '../game'
/**
 * CardStatsRow
 *
 * Unified statistics display component for card footers.
 * Provides consistent layout, spacing, and styling for entity stats.
 *
 * Features:
 * - Flexible stat display with icons, values, and labels
 * - Multiple layout variants (flex, spaced, compact)
 * - Tooltips for detailed information
 * - Responsive sizing
 * - Number formatting for large values (1.2k, 1.5M)
 * - Color customization per stat
 */

// =============================================================================
// TYPES
// =============================================================================

export interface StatItem {
  /** Icon element to display */
  icon: React.ReactNode
  /** Stat value (number or string) */
  value: string | number
  /** Short label (e.g., "runs", "forks") */
  label?: string
  /** Tooltip text for hover */
  tooltip?: string
  /** Icon color override */
  color?: string
  /** Hide this stat if value is 0 or empty */
  hideIfZero?: boolean
  /** Custom formatter for value */
  formatter?: (value: number) => string
}

export type StatsRowVariant = 'flex-start' | 'space-around' | 'space-between' | 'center'

export interface CardStatsRowProps {
  /** Array of stat items to display */
  stats: StatItem[]
  /** Layout variant */
  variant?: StatsRowVariant
  /** Show labels next to values */
  showLabels?: boolean
  /** Show top border */
  borderTop?: boolean
  /** Show bottom border */
  borderBottom?: boolean
  /** Background style */
  background?: 'none' | 'subtle' | 'medium'
  /** Icon size in pixels */
  iconSize?: number
  /** Gap between stats */
  gap?: number
  /** Padding */
  padding?: number | string
  /** Additional styling */
  sx?: SxProps<Theme>
}

// =============================================================================
// UTILITIES
// =============================================================================

/**
 * Format large numbers with K/M suffixes
 */
export function formatStatValue(value: number): string {
  if (value >= 1000000) {
    return `${(value / 1000000).toFixed(1)}M`
  }
  if (value >= 1000) {
    return `${(value / 1000).toFixed(1)}k`
  }
  return value.toLocaleString()
}

// =============================================================================
// CONSTANTS
// =============================================================================

const BACKGROUND_STYLES = {
  none: {},
  subtle: {
    bgcolor: 'var(--game-surface-dark)',
  },
  medium: {
    bgcolor: 'var(--game-surface-medium)',
  },
}

// =============================================================================
// STAT ITEM COMPONENT
// =============================================================================

interface StatItemDisplayProps {
  stat: StatItem
  showLabel: boolean
  iconSize: number
}

function StatItemDisplay({ stat, showLabel, iconSize }: StatItemDisplayProps) {
  // Handle hide if zero
  if (stat.hideIfZero) {
    const numValue = typeof stat.value === 'number' ? stat.value : parseFloat(stat.value)
    if (!numValue || numValue === 0) {
      return null
    }
  }

  // Format value
  const displayValue =
    typeof stat.value === 'number'
      ? stat.formatter
        ? stat.formatter(stat.value)
        : formatStatValue(stat.value)
      : stat.value

  const content = (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 0.5,
      }}
    >
      {/* Icon */}
      <Box
        component="span"
        sx={{
          display: 'flex',
          alignItems: 'center',
          color: stat.color || 'var(--game-text-muted)',
          '& > svg': {
            fontSize: iconSize,
          },
        }}
      >
        {stat.icon}
      </Box>

      {/* Value */}
      <Typography
        component="span"
        variant="caption"
        sx={{
          fontWeight: 600,
          color: 'var(--game-text-primary)',
          fontSize: '0.75rem',
          fontFamily: 'var(--game-font-display)',
        }}
      >
        {displayValue}
      </Typography>

      {/* Label */}
      {showLabel && stat.label && (
        <Typography
          component="span"
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            fontSize: '0.65rem',
          }}
        >
          {stat.label}
        </Typography>
      )}
    </Box>
  )

  // Wrap in tooltip if provided
  if (stat.tooltip) {
    return (
      <GameTooltip title={stat.tooltip} arrow>
        {content}
      </GameTooltip>
    )
  }

  return content
}

// =============================================================================
// MAIN COMPONENT
// =============================================================================

export function CardStatsRow({
  stats,
  variant = 'flex-start',
  showLabels = true,
  borderTop = true,
  borderBottom = false,
  background = 'none',
  iconSize = 14,
  gap = 2,
  padding = 1,
  sx,
}: CardStatsRowProps) {
  // Filter out hidden stats
  const visibleStats = stats.filter((stat) => {
    if (stat.hideIfZero) {
      const numValue = typeof stat.value === 'number' ? stat.value : parseFloat(stat.value)
      return numValue && numValue > 0
    }
    return true
  })

  // Don't render if no visible stats
  if (visibleStats.length === 0) {
    return null
  }

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: variant,
        gap,
        px: typeof padding === 'number' ? padding : undefined,
        py: typeof padding === 'number' ? padding : undefined,
        p: typeof padding === 'string' ? padding : undefined,
        borderTop: borderTop ? '1px solid var(--game-border-subtle)' : undefined,
        borderBottom: borderBottom ? '1px solid var(--game-border-subtle)' : undefined,
        ...BACKGROUND_STYLES[background],
        ...sx,
      }}
      role="group"
      aria-label="Statistics"
    >
      {visibleStats.map((stat, index) => (
        <StatItemDisplay
          key={index}
          stat={stat}
          showLabel={showLabels}
          iconSize={iconSize}
        />
      ))}
    </Box>
  )
}

// =============================================================================
// PRESET CONFIGURATIONS
// =============================================================================

/**
 * Common stat configurations for reuse
 */
export const STAT_PRESETS = {
  /** Execution count stat */
  executions: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'runs',
    tooltip: `${count.toLocaleString()} executions`,
    color: 'var(--game-success)',
  }),

  /** Fork count stat */
  forks: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'forks',
    tooltip: `${count.toLocaleString()} times forked`,
    color: 'var(--game-primary)',
    hideIfZero: true,
  }),

  /** View count stat */
  views: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'views',
    tooltip: `${count.toLocaleString()} views`,
    color: 'var(--game-text-muted)',
    hideIfZero: true,
  }),

  /** Chat/conversation count stat */
  chats: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'chats',
    tooltip: `${count.toLocaleString()} conversations`,
    color: 'var(--game-primary)',
    hideIfZero: true,
  }),

  /** Tool count stat */
  tools: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'tools',
    tooltip: `${count} tools included`,
    color: 'var(--game-primary)',
  }),

  /** Agent count stat */
  agents: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'agents',
    tooltip: `${count} agents using this`,
    color: 'var(--game-accent)',
  }),

  /** Install count stat */
  installs: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'installs',
    tooltip: `Installed in ${count} ecosystems`,
    color: 'var(--game-warning)',
    hideIfZero: true,
  }),

  /** Content count stat */
  content: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'docs',
    tooltip: `${count} content pieces`,
    color: 'var(--game-success)',
    hideIfZero: true,
  }),

  /** Subscriber count stat */
  subscribers: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'subscribers',
    tooltip: `${count} subscribers`,
    color: 'var(--game-primary)',
    hideIfZero: true,
  }),

  /** Message count stat */
  messages: (count: number, icon: React.ReactNode) => ({
    icon,
    value: count,
    label: 'messages',
    tooltip: `${count.toLocaleString()} messages`,
    color: 'var(--game-text-muted)',
  }),
}

export default CardStatsRow
