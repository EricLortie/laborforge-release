import React, { forwardRef, useMemo } from 'react'
import { Box, styled } from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'

/**
 * GameSparkline Component
 *
 * Tiny inline trend chart for embedding in metric cards, table rows, and
 * leaderboards. SVG-based — no Chart.js, no axes, no labels. Matches the
 * --game-* token system so it inherits the active preset and any per-tenant
 * brand override.
 */

// =============================================================================
// TYPES
// =============================================================================

export type GameSparklineSize = 'xs' | 'sm' | 'md'

export interface GameSparklineProps {
  /** Series of numeric values to plot. Empty array renders an empty frame. */
  values: number[]
  /** Size variant. Custom width/height override the preset. */
  size?: GameSparklineSize
  /** Custom width in px. Overrides size preset. */
  width?: number
  /** Custom height in px. Overrides size preset. */
  height?: number
  /** Line / fill color. Defaults to var(--game-primary). */
  glowColor?: string
  /** Render a soft gradient fill under the line. */
  showArea?: boolean
  /** Line stroke width in px. */
  strokeWidth?: number
  /** Highlight the last point with a dot. */
  showLastPoint?: boolean
  /** Additional className. */
  className?: string

  // Agent accessibility props
  agentId?: string
  agentName?: string
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const sizeConfig: Record<GameSparklineSize, { width: number; height: number }> = {
  xs: { width: 56, height: 16 },
  sm: { width: 80, height: 24 },
  md: { width: 120, height: 32 },
}

// =============================================================================
// STYLED
// =============================================================================

const SparkRoot = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $width: number; $height: number }>(({ $width, $height }) => ({
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: `${$width}px`,
  height: `${$height}px`,
  lineHeight: 0,
}))

// =============================================================================
// COMPONENT
// =============================================================================

export const GameSparkline = forwardRef<SVGSVGElement, GameSparklineProps>(
  function GameSparkline(
    {
      values,
      size = 'sm',
      width,
      height,
      glowColor = 'var(--game-primary)',
      showArea = true,
      strokeWidth = 1.5,
      showLastPoint = false,
      className,
      agentId,
      agentName,
    },
    ref,
  ) {
    const w = width ?? sizeConfig[size].width
    const h = height ?? sizeConfig[size].height

    const { linePath, areaPath, lastPoint, hasData } = useMemo(() => {
      if (!values || values.length === 0) {
        return { linePath: '', areaPath: '', lastPoint: null, hasData: false }
      }

      const padding = Math.max(1, strokeWidth)
      const innerW = Math.max(1, w - padding * 2)
      const innerH = Math.max(1, h - padding * 2)

      const min = Math.min(...values)
      const max = Math.max(...values)
      const range = max - min || 1

      const n = values.length

      const points: Array<[number, number]> = values.map((v, i) => {
        const x = n === 1 ? innerW / 2 + padding : (i / (n - 1)) * innerW + padding
        const y = h - padding - ((v - min) / range) * innerH
        return [x, y]
      })

      const line = points
        .map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(2)},${y.toFixed(2)}`)
        .join(' ')

      const area =
        points.length > 1
          ? `${line} L${points[points.length - 1][0].toFixed(2)},${(h - padding).toFixed(
              2,
            )} L${points[0][0].toFixed(2)},${(h - padding).toFixed(2)} Z`
          : ''

      const last = points[points.length - 1]

      return { linePath: line, areaPath: area, lastPoint: last, hasData: true }
    }, [values, w, h, strokeWidth])

    const gradientId = useMemo(
      () => `game-sparkline-grad-${Math.random().toString(36).slice(2, 9)}`,
      [],
    )

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'sparkline',
      'data-size': size,
      'data-empty': hasData ? 'false' : 'true',
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
    }

    return (
      <SparkRoot $width={w} $height={h} className={className} {...agentDataAttrs}>
        <svg
          ref={ref}
          width={w}
          height={h}
          viewBox={`0 0 ${w} ${h}`}
          role="img"
          aria-label={agentName ?? 'Sparkline trend'}
        >
          {hasData && showArea && (
            <defs>
              <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={glowColor} stopOpacity="0.35" />
                <stop offset="100%" stopColor={glowColor} stopOpacity="0" />
              </linearGradient>
            </defs>
          )}

          {hasData && showArea && areaPath && (
            <path d={areaPath} fill={`url(#${gradientId})`} />
          )}

          {hasData && linePath && (
            <path
              d={linePath}
              fill="none"
              stroke={glowColor}
              strokeWidth={strokeWidth}
              strokeLinecap="round"
              strokeLinejoin="round"
              filter={`drop-shadow(0 0 2px ${glowColor})`}
            />
          )}

          {hasData && showLastPoint && lastPoint && (
            <circle
              cx={lastPoint[0]}
              cy={lastPoint[1]}
              r={Math.max(1.5, strokeWidth * 1.2)}
              fill={glowColor}
              filter={`drop-shadow(0 0 3px ${glowColor})`}
            />
          )}
        </svg>
      </SparkRoot>
    )
  },
)

export default GameSparkline
