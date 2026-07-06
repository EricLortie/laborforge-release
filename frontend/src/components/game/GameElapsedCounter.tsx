import React, { useEffect, useRef, useState } from 'react'
import { Box } from '@mui/material'
import type { SxProps, Theme } from '@mui/material'

export interface GameElapsedCounterProps {
  /** Epoch ms when the work started. Defaults to the component's first mount. */
  startedAt?: number
  /**
   * Delay before the counter becomes visible, in ms (default 3000). While
   * hidden it STILL reserves its layout space, so the reveal never shifts the
   * content around it. Pass 0 to show immediately.
   */
  revealAfterMs?: number
  /** Optional leading label, e.g. "Working". */
  label?: string
  /** Text size. */
  size?: 'sm' | 'md'
  /** sx passthrough for spacing/placement in the host. */
  sx?: SxProps<Theme>
}

const FONT_SIZE: Record<'sm' | 'md', number> = { sm: 11, md: 13 }

/** mm:ss (minutes grow unbounded: 0:07, 1:23, 75:00). */
function formatElapsed(elapsedMs: number): string {
  const totalSeconds = Math.max(0, Math.floor(elapsedMs / 1000))
  const minutes = Math.floor(totalSeconds / 60)
  const seconds = totalSeconds % 60
  return `${minutes}:${seconds.toString().padStart(2, '0')}`
}

/**
 * GameElapsedCounter
 *
 * Display-only "how long has this been running" counter. Shared by loading
 * surfaces (`LoadingShell`) and the chat waiting indicator
 * (`GameTypingIndicator`).
 *
 * Frontend-only by design: it measures elapsed UI wait from `startedAt` (or
 * mount), NOT authoritative server work-duration — it's a reassurance affordance,
 * not a metric.
 *
 * Two behaviours matter:
 *  - It stays hidden until `revealAfterMs` (default 5s) so quick operations never
 *    flash a timer.
 *  - While hidden it reserves its space (visibility, not display), so appearing
 *    never reflows the surrounding layout.
 */
export function GameElapsedCounter({
  startedAt,
  revealAfterMs = 3000,
  label,
  size = 'sm',
  sx,
}: GameElapsedCounterProps) {
  const startRef = useRef<number>(startedAt ?? Date.now())
  useEffect(() => {
    if (startedAt != null) startRef.current = startedAt
  }, [startedAt])

  const [elapsedMs, setElapsedMs] = useState<number>(() => Date.now() - startRef.current)

  useEffect(() => {
    const tick = () => setElapsedMs(Date.now() - startRef.current)
    tick()
    const id = window.setInterval(tick, 1000)
    return () => window.clearInterval(id)
  }, [startedAt])

  const visible = elapsedMs >= revealAfterMs

  return (
    <Box
      component="span"
      role="timer"
      aria-hidden={!visible}
      data-game-component="elapsed-counter"
      sx={{
        // Reserve space at all times so the reveal never reflows neighbours.
        visibility: visible ? 'visible' : 'hidden',
        display: 'inline-flex',
        alignItems: 'baseline',
        gap: 0.5,
        fontFamily: 'var(--game-font-body)',
        fontVariantNumeric: 'tabular-nums',
        fontSize: FONT_SIZE[size],
        lineHeight: 1.4,
        color: 'var(--game-text-muted, #64748b)',
        whiteSpace: 'nowrap',
        ...sx,
      }}
    >
      {label && (
        <Box component="span" sx={{ opacity: 0.8 }}>
          {label}
        </Box>
      )}
      <Box component="span" sx={{ fontWeight: 600 }}>
        {formatElapsed(elapsedMs)}
      </Box>
    </Box>
  )
}

export default GameElapsedCounter
