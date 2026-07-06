import React, { forwardRef } from 'react'
import { Box, Stack, Typography, styled } from '@mui/material'
import { GameTooltip, StatusPill } from '.'
import type { StatusPillSeverity } from './StatusPill'
import { shouldForwardTransientProp } from '../../utils/styled'

/**
 * StatusTimeline — visualizes a series of lifecycle state transitions.
 *
 * Intended primary use: ``DegradationEvent`` history for an entity, so
 * operators can see "this agent flipped degraded at 03:12, recovered at
 * 03:18, flipped degraded again at 04:01" at a glance.
 *
 * Renders horizontally (chip row with a connecting rail) or vertically
 * (timeline column with a left rail). Each item is a ``StatusPill`` with
 * the started/ended timestamp and an optional reason rendered nearby.
 *
 * This component is intentionally data-shape-only: it does NOT fetch
 * ``DegradationEvent`` rows — Phase 6.7 wires it to real data sources.
 */

// =============================================================================
// TYPES
// =============================================================================

export interface StatusTimelineItem {
  /** Lifecycle state during this segment */
  state: StatusPillSeverity
  /** ISO timestamp when this state started */
  started_at: string
  /** ISO timestamp when this state ended (omit for "still in this state") */
  ended_at?: string | null
  /** Short reason / context (e.g. "Provider returned 429", "Operator reset") */
  reason?: string | null
  /** Optional label override for this segment's pill */
  label?: string
}

export type StatusTimelineOrientation = 'horizontal' | 'vertical'
export type StatusTimelineSize = 'sm' | 'md' | 'lg'

export interface StatusTimelineProps {
  /** Ordered list of state segments — earliest first */
  items: StatusTimelineItem[]
  /** Layout direction */
  orientation?: StatusTimelineOrientation
  /** Size of the underlying status pills + connecting rail */
  size?: StatusTimelineSize
  /** Show timestamps next to each segment (default true) */
  showTimestamps?: boolean
  /** Show reason text next to each segment (default true) */
  showReasons?: boolean
  /** Display string when no items are provided */
  emptyLabel?: string
  /** Click handler invoked with the clicked item */
  onItemClick?: (item: StatusTimelineItem, index: number) => void
  /** Additional className */
  className?: string

  // Agent accessibility props
  agentId?: string
  agentName?: string
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const sizeToPillSize = {
  sm: 'xs',
  md: 'sm',
  lg: 'md',
} as const

const sizeConfig = {
  sm: { rail: 1, dot: 8, gap: 8, textSize: '0.65rem' },
  md: { rail: 2, dot: 10, gap: 12, textSize: '0.7rem' },
  lg: { rail: 2, dot: 12, gap: 16, textSize: '0.8rem' },
} as const

// =============================================================================
// STYLED
// =============================================================================

const HorizontalRail = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: StatusTimelineSize }>(({ $size }) => {
  const config = sizeConfig[$size]
  return {
    flex: 1,
    height: `${config.rail}px`,
    background: 'var(--game-border-subtle)',
    borderRadius: '999px',
    minWidth: '16px',
  }
})

const VerticalRail = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: StatusTimelineSize }>(({ $size }) => {
  const config = sizeConfig[$size]
  return {
    width: `${config.rail}px`,
    flexGrow: 1,
    background: 'var(--game-border-subtle)',
    borderRadius: '999px',
    minHeight: '12px',
    marginLeft: `${(config.dot - config.rail) / 2}px`,
  }
})

const VerticalDot = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: StatusTimelineSize; $color: string }>(({ $size, $color }) => {
  const config = sizeConfig[$size]
  return {
    width: `${config.dot}px`,
    height: `${config.dot}px`,
    borderRadius: '50%',
    background: $color,
    boxShadow: `0 0 6px ${$color}`,
    flexShrink: 0,
  }
})

// =============================================================================
// UTILITIES
// =============================================================================

function formatTimestamp(iso: string): string {
  try {
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return iso
    return d.toLocaleString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return iso
  }
}

function formatRange(item: StatusTimelineItem): string {
  const start = formatTimestamp(item.started_at)
  if (!item.ended_at) return `${start} → now`
  return `${start} → ${formatTimestamp(item.ended_at)}`
}

function severityToVar(severity: StatusPillSeverity): string {
  switch (severity) {
    case 'healthy':
      return 'var(--game-success)'
    case 'degraded':
      return 'var(--game-degraded)'
    case 'blocked':
      return 'var(--game-danger)'
    case 'disabled':
      return 'var(--game-disabled)'
    case 'unknown':
    default:
      return 'var(--game-unknown)'
  }
}

// =============================================================================
// COMPONENT
// =============================================================================

export const StatusTimeline = forwardRef<HTMLDivElement, StatusTimelineProps>(
  function StatusTimeline(
    {
      items,
      orientation = 'horizontal',
      size = 'md',
      showTimestamps = true,
      showReasons = true,
      emptyLabel = 'No history',
      onItemClick,
      className,
      agentId,
      agentName,
    },
    ref,
  ) {
    const dataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'status-timeline',
      'data-orientation': orientation,
      'data-size': size,
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
    }

    if (!items || items.length === 0) {
      return (
        <Box
          ref={ref}
          className={className}
          {...dataAttrs}
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: 'var(--game-space-md)',
            color: 'var(--game-text-muted)',
            fontFamily: 'var(--game-font-body)',
            fontSize: sizeConfig[size].textSize,
            fontStyle: 'italic',
          }}
        >
          {emptyLabel}
        </Box>
      )
    }

    const pillSize = sizeToPillSize[size]
    const config = sizeConfig[size]

    // -------- Horizontal layout: chips connected by a rail
    if (orientation === 'horizontal') {
      return (
        <Box
          ref={ref}
          className={className}
          {...dataAttrs}
          sx={{
            display: 'flex',
            alignItems: 'center',
            flexWrap: 'wrap',
            gap: `${config.gap}px`,
            width: '100%',
          }}
        >
          {items.map((item, idx) => {
            const tooltipParts: string[] = []
            if (showTimestamps) tooltipParts.push(formatRange(item))
            if (showReasons && item.reason) tooltipParts.push(item.reason)
            const tooltipText = tooltipParts.join(' · ') || undefined

            return (
              <React.Fragment key={`${item.started_at}-${idx}`}>
                <Box
                  sx={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    gap: '4px',
                  }}
                >
                  <StatusPill
                    severity={item.state}
                    label={item.label}
                    size={pillSize}
                    tooltip={tooltipText}
                    onClick={onItemClick ? () => onItemClick(item, idx) : undefined}
                  />
                  {(showTimestamps || (showReasons && item.reason)) && (
                    <Box
                      sx={{
                        display: 'flex',
                        flexDirection: 'column',
                        alignItems: 'center',
                        gap: '2px',
                      }}
                    >
                      {showTimestamps && (
                        <Typography
                          variant="caption"
                          sx={{
                            fontFamily: 'var(--game-font-body)',
                            fontSize: config.textSize,
                            color: 'var(--game-text-muted)',
                            whiteSpace: 'nowrap',
                          }}
                        >
                          {formatTimestamp(item.started_at)}
                        </Typography>
                      )}
                      {showReasons && item.reason && (
                        <GameTooltip title={item.reason}>
                          <Typography
                            variant="caption"
                            sx={{
                              fontFamily: 'var(--game-font-body)',
                              fontSize: config.textSize,
                              color: 'var(--game-text-secondary)',
                              maxWidth: '180px',
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                            }}
                          >
                            {item.reason}
                          </Typography>
                        </GameTooltip>
                      )}
                    </Box>
                  )}
                </Box>
                {idx < items.length - 1 && <HorizontalRail $size={size} />}
              </React.Fragment>
            )
          })}
        </Box>
      )
    }

    // -------- Vertical layout: dots in a column rail, label/details on the right
    return (
      <Stack
        ref={ref}
        className={className}
        {...dataAttrs}
        sx={{ width: '100%' }}
      >
        {items.map((item, idx) => {
          const isLast = idx === items.length - 1
          return (
            <Box
              key={`${item.started_at}-${idx}`}
              sx={{ display: 'flex', alignItems: 'stretch', gap: `${config.gap}px` }}
            >
              <Box
                sx={{
                  display: 'flex',
                  flexDirection: 'column',
                  alignItems: 'center',
                  paddingTop: '4px',
                }}
              >
                <VerticalDot $size={size} $color={severityToVar(item.state)} />
                {!isLast && <VerticalRail $size={size} />}
              </Box>
              <Box
                sx={{
                  flex: 1,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '4px',
                  paddingBottom: isLast ? 0 : `${config.gap}px`,
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                  <StatusPill
                    severity={item.state}
                    label={item.label}
                    size={pillSize}
                    onClick={onItemClick ? () => onItemClick(item, idx) : undefined}
                  />
                  {showTimestamps && (
                    <Typography
                      variant="caption"
                      sx={{
                        fontFamily: 'var(--game-font-body)',
                        fontSize: config.textSize,
                        color: 'var(--game-text-muted)',
                      }}
                    >
                      {formatRange(item)}
                    </Typography>
                  )}
                </Box>
                {showReasons && item.reason && (
                  <Typography
                    variant="body2"
                    sx={{
                      fontFamily: 'var(--game-font-body)',
                      fontSize: config.textSize,
                      color: 'var(--game-text-secondary)',
                    }}
                  >
                    {item.reason}
                  </Typography>
                )}
              </Box>
            </Box>
          )
        })}
      </Stack>
    )
  },
)

export default StatusTimeline
