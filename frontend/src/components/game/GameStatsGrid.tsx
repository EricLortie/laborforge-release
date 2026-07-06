import React, { forwardRef } from 'react'
import { Box, styled } from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'

/**
 * GameStatsGrid Component
 *
 * Responsive grid wrapper for GameMetricCards (or any uniform stat tile).
 * Replaces the hand-rolled `<Box sx={{ display: 'grid', ... }}>` layouts
 * scattered across the dashboard panels.
 */

// =============================================================================
// TYPES
// =============================================================================

export type GameStatsGridDensity = 'compact' | 'comfortable' | 'spacious'

/** Per-breakpoint column counts for `balanced` layout (mobile-first). */
export type ResponsiveColumns = Partial<
  Record<'xs' | 'sm' | 'md' | 'lg' | 'xl', number>
>

export interface GameStatsGridProps {
  /** Stat tiles (typically GameMetricCard). */
  children: React.ReactNode
  /** Density preset that controls gap + min item width. */
  density?: GameStatsGridDensity
  /** Override min item width in px. Items wrap below this. */
  minItemWidth?: number
  /** Override gap in px. */
  gap?: number
  /**
   * Force a column count instead of auto-fit. A number applies at every
   * breakpoint (grid mode); a responsive object is only honored in `balanced`
   * mode (see below).
   */
  columns?: number | ResponsiveColumns
  /**
   * Balanced layout: tiles keep a uniform width, full rows fill edge-to-edge,
   * and a trailing partial row is CENTERED rather than left-ragged or stretched.
   * Guarantees an even-looking grid for any item count (the count can vary when
   * zero-value tiles are filtered out upstream). Requires a responsive `columns`
   * object giving the max tiles-per-row at each breakpoint.
   */
  balanced?: boolean
  /** Additional className. */
  className?: string

  // Agent accessibility props
  agentId?: string
  agentName?: string
  agentSection?: string
}

// =============================================================================
// DENSITY CONFIG
// =============================================================================

const densityConfig: Record<
  GameStatsGridDensity,
  { gap: number; minItemWidth: number }
> = {
  compact: { gap: 8, minItemWidth: 120 },
  comfortable: { gap: 16, minItemWidth: 160 },
  spacious: { gap: 24, minItemWidth: 200 },
}

// =============================================================================
// STYLED
// =============================================================================

interface GridProps {
  $gap: number
  $minItemWidth: number
  $columns?: number | ResponsiveColumns
  $balanced: boolean
}

const BP_ORDER = ['xs', 'sm', 'md', 'lg', 'xl'] as const

/**
 * Width of one tile so that C tiles + (C-1) gaps exactly fill the row. A full
 * row then spans edge-to-edge (justify-center is a no-op on it), while a
 * trailing row with fewer tiles keeps this same width and centers.
 */
const tileWidth = (columns: number, gap: number): string =>
  `calc(${(100 / columns).toFixed(4)}% - ${((gap * (columns - 1)) / columns).toFixed(3)}px)`

const GridRoot = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<GridProps>(({ theme, $gap, $minItemWidth, $columns, $balanced }) => {
  // Balanced mode: uniform-width tiles laid out with flex so the last row
  // centers instead of leaving ragged empty cells (fixed columns) or stretching
  // wider (auto-fit 1fr).
  if ($balanced && $columns && typeof $columns === 'object') {
    const childStyle: Record<string, unknown> = { flexGrow: 0, flexShrink: 0 }
    let baseAssigned = false
    for (const bp of BP_ORDER) {
      const cols = ($columns as ResponsiveColumns)[bp]
      if (!cols) continue
      const width = tileWidth(cols, $gap)
      if (!baseAssigned) {
        childStyle.width = width // smallest defined breakpoint = mobile-first base
        baseAssigned = true
      } else {
        childStyle[theme.breakpoints.up(bp)] = { width }
      }
    }
    if (!baseAssigned) childStyle.width = '100%'

    return {
      display: 'flex',
      flexWrap: 'wrap',
      justifyContent: 'center',
      gap: `${$gap}px`,
      width: '100%',
      '& > *': childStyle,
    }
  }

  return {
    display: 'grid',
    gap: `${$gap}px`,
    gridTemplateColumns:
      typeof $columns === 'number'
        ? `repeat(${$columns}, minmax(0, 1fr))`
        : `repeat(auto-fit, minmax(${$minItemWidth}px, 1fr))`,
    width: '100%',
  }
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GameStatsGrid = forwardRef<HTMLDivElement, GameStatsGridProps>(
  function GameStatsGrid(
    {
      children,
      density = 'comfortable',
      minItemWidth,
      gap,
      columns,
      balanced = false,
      className,
      agentId,
      agentName,
      agentSection,
    },
    ref,
  ) {
    const preset = densityConfig[density]
    const resolvedGap = gap ?? preset.gap
    const resolvedMin = minItemWidth ?? preset.minItemWidth

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'stats-grid',
      'data-density': density,
      ...(balanced && { 'data-balanced': 'true' }),
      ...(typeof columns === 'number' && { 'data-columns': String(columns) }),
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
      ...(agentSection && { 'data-agent-section': agentSection }),
    }

    return (
      <GridRoot
        ref={ref}
        $gap={resolvedGap}
        $minItemWidth={resolvedMin}
        $columns={columns}
        $balanced={balanced}
        className={className}
        role="group"
        aria-label={agentName}
        {...agentDataAttrs}
      >
        {children}
      </GridRoot>
    )
  },
)

export default GameStatsGrid
