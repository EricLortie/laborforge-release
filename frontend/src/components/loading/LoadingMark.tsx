import { Box } from '@mui/material'

/**
 * LoadingMark — the animated brand mark shown inside the loading card.
 *
 * A lightweight, pure-CSS pulsing orb (breathing core + expanding rings) that
 * replaces the generic MUI <CircularProgress>. Deliberately NOT the canvas
 * `OrbVisualizer`: this sits on the navigation critical path, so it must be
 * instant and cheap — no AudioContext, no requestAnimationFrame, no bundle
 * weight. GPU-composited transforms only.
 *
 * Themed through `--game-*` so per-ecosystem brand overrides flow through, and
 * decorative (`aria-hidden`) — the loading card's headline carries the
 * `role="status"` announcement. Honors `prefers-reduced-motion` by collapsing
 * to a static glowing core.
 *
 * The richer, data-driven canvas mark (orb pulsing to live throughput) is the
 * T2 "vital signs" centerpiece — see docs/project-management/LOADER_VITAL_SIGNS.md.
 */

export interface LoadingMarkProps {
  /** Diameter of the mark in px (the rings expand within this box). Default 44. */
  size?: number
  /** MUI sx override on the container. */
  sx?: object
}

const CORE_RATIO = 0.34
const MAX_RING_SCALE = 2.4

export function LoadingMark({ size = 44, sx }: LoadingMarkProps) {
  const coreSize = Math.max(8, Math.round(size * CORE_RATIO))
  const glow = Math.round(size * 0.3)

  const stacked = {
    gridArea: '1 / 1',
    width: coreSize,
    height: coreSize,
    borderRadius: '50%',
  } as const

  return (
    <Box
      aria-hidden
      data-game-component="loading-mark"
      sx={{
        position: 'relative',
        width: size,
        height: size,
        display: 'grid',
        placeItems: 'center',
        color: 'var(--game-primary, #00f0ff)',
        ...sx,
      }}
    >
      <Box
        component="span"
        sx={{
          ...stacked,
          border: '1.5px solid currentColor',
          opacity: 0,
          animation: 'lfMarkRing 1.8s ease-out infinite',
          '@media (prefers-reduced-motion: reduce)': { animation: 'none', opacity: 0 },
        }}
      />
      <Box
        component="span"
        sx={{
          ...stacked,
          border: '1.5px solid currentColor',
          opacity: 0,
          animation: 'lfMarkRing 1.8s ease-out 0.9s infinite',
          '@media (prefers-reduced-motion: reduce)': { animation: 'none', opacity: 0 },
        }}
      />
      <Box
        component="span"
        sx={{
          ...stacked,
          backgroundColor: 'currentColor',
          boxShadow: `0 0 ${glow}px currentColor`,
          animation: 'lfMarkCore 2.4s ease-in-out infinite',
          '@media (prefers-reduced-motion: reduce)': { animation: 'none' },
        }}
      />
      <style>{`
        @keyframes lfMarkRing {
          0% { transform: scale(0.7); opacity: 0.6; }
          100% { transform: scale(${MAX_RING_SCALE}); opacity: 0; }
        }
        @keyframes lfMarkCore {
          0%, 100% { transform: scale(1); }
          50% { transform: scale(1.18); }
        }
      `}</style>
    </Box>
  )
}

export default LoadingMark
