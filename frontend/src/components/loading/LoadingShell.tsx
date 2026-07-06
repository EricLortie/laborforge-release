import { Box, Typography } from '@mui/material'
import type { LoadingPhase } from '../../stores/loadingLifecycleStore'
import { useLoadingLifecycleStore } from '../../stores/loadingLifecycleStore'
import LoadingLifecycleList from './LoadingLifecycleList'
import LoadingMark from './LoadingMark'
import { LaborForgeWordmark } from '../common/LaborForgeWordmark'
import { GameElapsedCounter } from '../game/GameElapsedCounter'

export type LoadingShellVariant = 'overlay' | 'fullscreen' | 'embedded'

/**
 * Loader complexity tier. 'glance' = mark + headline only (sub-second navs);
 * 'standard'/'vital' add the lifecycle checklist. See LOADER_VITAL_SIGNS.md.
 */
export type LoadingTier = 'glance' | 'standard' | 'vital'

export interface LoadingShellProps {
  /** Override headline; falls back to store headline. */
  message?: string
  /** Lifecycle phase hint for writers (optional when store already set). */
  phase?: LoadingPhase
  /** Layout variant — overlay card vs full viewport centering. */
  variant?: LoadingShellVariant
  /** Show lifecycle checklist rows. Default true for overlay/fullscreen. */
  showChecklist?: boolean
  /** Min width of the card shell. */
  minWidth?: number
  /** Complexity tier. 'glance' shows the mark + headline only. Default 'standard'. */
  tier?: LoadingTier
}

/**
 * Advanced loading surface with lifecycle checklist.
 * Use for full-screen / route overlays — not inline or section spinners.
 */
export function LoadingShell({
  message,
  phase,
  variant = 'overlay',
  showChecklist = true,
  minWidth = 280,
  tier = 'standard',
}: LoadingShellProps) {
  const headline = useLoadingLifecycleStore((s) => s.headline)
  const rows = useLoadingLifecycleStore((s) => s.rows)
  const storePhase = useLoadingLifecycleStore((s) => s.phase)

  const isGlance = tier === 'glance'
  const displayMessage = message ?? headline
  const checklistVisible =
    showChecklist && !isGlance && (phase ?? storePhase) !== 'idle' && rows.length > 0

  const card = (
    <Box
      sx={{
        minWidth: isGlance ? Math.min(minWidth, 200) : minWidth,
        px: 3,
        py: isGlance ? 2 : 2.5,
        borderRadius: 3,
        border: '1px solid rgba(0, 240, 255, 0.18)',
        bgcolor:
          'color-mix(in srgb, var(--game-surface-dark, rgba(10, 12, 18, 0.95)) 94%, transparent)',
        boxShadow: '0 18px 60px rgba(0, 0, 0, 0.35)',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
      }}
    >
      <LaborForgeWordmark size="md" sx={{ mb: 1.5 }} />
      <LoadingMark size={40} />
      <Typography
        role="status"
        sx={{
          mt: 1.5,
          fontFamily: 'Rajdhani, sans-serif',
          fontSize: 15,
          fontWeight: 600,
          letterSpacing: '0.06em',
          textTransform: 'uppercase',
          color: 'rgba(255, 255, 255, 0.92)',
          textAlign: 'center',
        }}
      >
        {displayMessage}
      </Typography>
      {!isGlance && <GameElapsedCounter sx={{ mt: 0.75 }} />}
      {checklistVisible && <LoadingLifecycleList rows={rows} />}
    </Box>
  )

  if (variant === 'embedded') {
    return card
  }

  if (variant === 'fullscreen') {
    return (
      <Box
        sx={{
          position: 'fixed',
          inset: 0,
          zIndex: 1999,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          bgcolor: 'var(--game-surface-dark, rgba(7, 10, 18, 0.98))',
        }}
      >
        {card}
      </Box>
    )
  }

  return card
}

export default LoadingShell
