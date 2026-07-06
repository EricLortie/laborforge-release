import React from 'react'
import {
  Box,
  Typography,
  type SxProps,
  type Theme
} from '@mui/material'
import { GameTooltip } from '../../game'
/**
 * CardStatsBar - Unified stats display for entity cards
 *
 * Provides consistent stats rendering across all card types with:
 * - Icon + value pairs
 * - Tooltips for context
 * - Compact and expanded variants
 * - Responsive layout
 */

export interface StatItem {
  /** Icon component to display */
  icon: React.ReactNode
  /** Value to display (number or string) */
  value: number | string
  /** Tooltip label for the stat */
  label: string
  /** Optional activity kind for consistent cross-entity tooltips */
  activityKind?: 'content' | 'conversation' | 'execution' | 'install'
  /** Optional: hide if value is 0 or falsy */
  hideIfZero?: boolean
  /** Optional: custom color for the value */
  color?: string
  /**
   * Optional explicit singular form used when the numeric value is exactly 1
   * (e.g. "Member" for a "Members" label). When omitted, a singular is derived
   * automatically for regular plurals. Provide this for irregular nouns the
   * heuristic can't handle.
   */
  singularLabel?: string
}

/**
 * Singularize the last word of a (possibly multi-word) plural label.
 * Handles common regular English plurals — "Memories" → "Memory",
 * "MCP Servers" → "MCP Server", "Agents" → "Agent" — and leaves
 * non-plural words ("Access", "Chat") untouched.
 */
function singularizeWord(word: string): string {
  if (/ies$/i.test(word)) return word.slice(0, -3) + 'y'
  if (/(s|x|z|ch|sh)es$/i.test(word)) return word.slice(0, -2)
  if (/ss$/i.test(word)) return word
  if (/s$/i.test(word)) return word.slice(0, -1)
  return word
}

export function singularizeLabel(label: string): string {
  const spaceIdx = label.lastIndexOf(' ')
  if (spaceIdx < 0) return singularizeWord(label)
  return label.slice(0, spaceIdx + 1) + singularizeWord(label.slice(spaceIdx + 1))
}

/** The label to display for a stat, singularized when the count is exactly 1. */
function statDisplayLabel(item: StatItem): string {
  if (typeof item.value === 'number' && item.value === 1) {
    return item.singularLabel ?? singularizeLabel(item.label)
  }
  return item.label
}

/** Shared filter for stats with `hideIfZero` — use for empty-state decisions outside the bar. */
export function filterVisibleStatItems(items: StatItem[]): StatItem[] {
  return items.filter(item => {
    if (item.hideIfZero && (item.value === 0 || !item.value)) {
      return false
    }
    return true
  })
}

export interface CardStatsBarProps {
  /** Array of stat items to display */
  items: StatItem[]
  /** Display variant */
  variant?: 'compact' | 'expanded' | 'dense'
  /** Gap between items */
  gap?: number
  /** Icon size in pixels */
  iconSize?: number
  /** Additional styles */
  sx?: SxProps<Theme>
}

/**
 * Renders a horizontal bar of icon + value stat pairs.
 *
 * @example
 * ```tsx
 * <CardStatsBar
 *   items={[
 *     { icon: <SmartToyIcon />, value: 5, label: 'Agents' },
 *     { icon: <PeopleIcon />, value: 128, label: 'Members' },
 *     { icon: <ArticleIcon />, value: 42, label: 'Content' },
 *   ]}
 *   variant="compact"
 * />
 * ```
 */
export function CardStatsBar({
  items,
  variant = 'compact',
  gap = 1.5,
  iconSize = 14,
  sx,
}: CardStatsBarProps) {
  const visibleItems = filterVisibleStatItems(items)

  if (visibleItems.length === 0) {
    return null
  }

  const isExpanded = variant === 'expanded'
  const isDense = variant === 'dense'

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap,
        flexWrap: 'wrap',
        ...(isDense && {
          justifyContent: 'space-between',
          width: '100%',
        }),
        ...sx,
      }}
    >
      {visibleItems.map((item, index) => {
        const displayLabel = statDisplayLabel(item)
        return (
        <GameTooltip key={index} title={displayLabel} arrow placement="top">
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 0.5,
              color: item.color || 'var(--game-text-secondary)',
              ...(isDense && {
                flexDirection: 'column',
                gap: 0.25,
              }),
            }}
          >
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                '& svg': {
                  fontSize: iconSize,
                  opacity: 0.8,
                },
              }}
            >
              {item.icon}
            </Box>
            <Typography
              variant="caption"
              sx={{
                fontWeight: 500,
                fontSize: isDense ? '0.7rem' : '0.75rem',
                color: item.color || 'inherit',
                lineHeight: 1,
              }}
            >
              {formatStatValue(item.value)}
            </Typography>
            {isExpanded && (
              <Typography
                variant="caption"
                sx={{
                  fontSize: '0.65rem',
                  color: 'var(--game-text-muted)',
                }}
              >
                {displayLabel}
              </Typography>
            )}
          </Box>
        </GameTooltip>
        )
      })}
    </Box>
  )
}

/**
 * Format stat values for display (e.g., 1234 -> 1.2K)
 */
function formatStatValue(value: number | string): string {
  if (typeof value === 'string') return value

  if (value >= 1000000) {
    return `${(value / 1000000).toFixed(1)}M`
  }
  if (value >= 1000) {
    return `${(value / 1000).toFixed(1)}K`
  }
  return value.toString()
}

export default CardStatsBar
