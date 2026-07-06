import React, { forwardRef } from 'react'
import { Box, styled } from '@mui/material'
import { motion } from 'framer-motion'

import { shouldForwardTransientProp } from '../../utils/styled'
import { severityColors, type GameBadgeSeverity } from './GameBadge'
import { GameTooltip } from './GameTooltip'

/**
 * GameStatusDot — the canonical small "status dot" primitive.
 *
 * A compact colored dot (optionally pulsing, ringed, and/or labelled) for any
 * single-axis state: entity health, presence/availability, live/recording,
 * connection, sync, etc. It deliberately carries NO domain semantics — callers
 * map their own vocabulary (lifecycle severity, presence state, …) onto a
 * `tone`. For richer text+icon status, use `StatusPill`; for a labelled chip,
 * `GameBadge`. The dot is the form factor those two don't cover (dense rows,
 * avatar overlays).
 *
 * `tone` reuses `GameBadgeSeverity` + `severityColors`, so a dot and a badge of
 * the same tone are guaranteed to match — one color source of truth.
 */

export type GameStatusDotTone = GameBadgeSeverity
export type GameStatusDotSize = 'xs' | 'sm' | 'md' | 'lg'

export interface GameStatusDotProps {
  /** Color tone — shares GameBadge's severity palette. */
  tone: GameStatusDotTone
  /** Dot diameter. xs=8 sm=10 md=12 lg=16 (px). */
  size?: GameStatusDotSize
  /** Soft pulsing animation (e.g. "live" / actively online). Off by default. */
  pulse?: boolean
  /** Contrast ring — use when overlaying on an avatar/photo. */
  ring?: boolean
  /** Accessible label; also renders a tooltip. */
  label?: string
  className?: string
  // Agent accessibility / instrumentation
  agentId?: string
  agentAction?: string
  agentContext?: Record<string, string | number | boolean | null | undefined>
}

const SIZE_PX: Record<GameStatusDotSize, number> = {
  xs: 8,
  sm: 10,
  md: 12,
  lg: 16,
}

const Dot = styled(motion.span, { shouldForwardProp: shouldForwardTransientProp })<{
  $tone: GameStatusDotTone
  $size: GameStatusDotSize
  $ring: boolean
}>(({ $tone, $size, $ring }) => {
  const size = SIZE_PX[$size]
  const color = severityColors[$tone]
  return {
    display: 'inline-flex',
    width: size,
    height: size,
    borderRadius: '50%',
    background: color,
    border: $ring ? '2px solid var(--game-surface-dark)' : 'none',
    boxShadow: `0 0 ${Math.max(size - 2, 6)}px ${color}`,
    flexShrink: 0,
  }
})

function dotDataAttrs(
  tone: GameStatusDotTone,
  size: GameStatusDotSize,
  agentId?: string,
  agentAction?: string,
  agentContext?: Record<string, string | number | boolean | null | undefined>,
) {
  return {
    'data-game-component': 'status-dot',
    'data-tone': tone,
    'data-size': size,
    ...(agentId && { 'data-agent-id': agentId }),
    ...(agentAction && { 'data-agent-action': agentAction }),
    ...Object.fromEntries(
      Object.entries(agentContext || {})
        .filter(([, value]) => value !== null && value !== undefined)
        .map(([key, value]) => [`data-agent-${key}`, String(value)]),
    ),
  }
}

export const GameStatusDot = forwardRef<HTMLSpanElement, GameStatusDotProps>(function GameStatusDot(
  { tone, size = 'md', pulse = false, ring = false, label, className, agentId, agentAction, agentContext },
  ref,
) {
  const dot = (
    <Dot
      ref={ref}
      className={className}
      $tone={tone}
      $size={size}
      $ring={ring}
      role="status"
      aria-label={label}
      animate={pulse ? { scale: [1, 1.12, 1] } : undefined}
      transition={pulse ? { duration: 1.8, repeat: Infinity, ease: 'easeInOut' } : undefined}
      {...dotDataAttrs(tone, size, agentId, agentAction, agentContext)}
    />
  )

  return label ? <GameTooltip title={label}>{dot}</GameTooltip> : dot
})

export interface GameAvatarWithStatusDotProps {
  /** The avatar (or any element) the dot is overlaid onto. */
  children: React.ReactNode
  /** Tone for the overlaid dot. When omitted (or `show=false`), no dot renders. */
  tone?: GameStatusDotTone
  label?: string
  size?: GameStatusDotSize
  show?: boolean
  className?: string
  agentId?: string
  agentAction?: string
}

const AvatarWrap = styled(Box)({
  position: 'relative',
  display: 'inline-flex',
  lineHeight: 0,
})

const DotSlot = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{
  $size: GameStatusDotSize
}>(({ $size }) => ({
  position: 'absolute',
  right: $size === 'lg' ? 0 : -1,
  bottom: $size === 'lg' ? 0 : -1,
  display: 'inline-flex',
  zIndex: 2,
}))

/** Avatar (or any element) with a status dot overlaid at the bottom-right. */
export function GameAvatarWithStatusDot({
  children,
  tone,
  label,
  size = 'md',
  show = true,
  className,
  agentId,
  agentAction,
}: GameAvatarWithStatusDotProps) {
  return (
    <AvatarWrap className={className} data-game-component="avatar-with-status-dot">
      {children}
      {show && tone ? (
        <DotSlot $size={size}>
          <GameStatusDot
            tone={tone}
            label={label}
            size={size}
            ring
            agentId={agentId}
            agentAction={agentAction}
          />
        </DotSlot>
      ) : null}
    </AvatarWrap>
  )
}

export default GameStatusDot
