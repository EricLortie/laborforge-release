import { useEffect } from 'react'
import { Box, Fade } from '@mui/material'
import LoadingShell from './LoadingShell'
import type { LoadingTier } from './LoadingShell'
import { useLoadingLifecycleStore } from '../../stores/loadingLifecycleStore'

/**
 * RouteLoadingOverlay — the single, shared visual for navigation / route
 * loading. This is the ONE "modal" loading element the app should use for
 * route transitions and lazy-route loading, so the user always sees the same
 * overlay instead of several near-duplicates.
 *
 * Consumed by:
 *  - `RouteTransitionIndicator` (controlled — pass `visible`).
 *  - The lazy-route `Suspense` fallback via `LoadingIndicator variant="route"`
 *    (uncontrolled — visible while mounted).
 *
 * See docs/project-management/LOADING_OVERLAY_UNIFICATION_PLAN.md (Phase A/C).
 */

export interface RouteLoadingOverlayProps {
  /**
   * Controls visibility. When omitted the overlay is shown while mounted
   * (the Suspense-fallback case, where React mounts/unmounts the fallback).
   * When provided, visibility is driven by the caller (RouteTransitionIndicator).
   */
  visible?: boolean
  /** Message shown under the spinner. */
  message?: string
  /** Render the sliding top progress bar. */
  showProgressBar?: boolean
  /** Complexity tier passed to the inner LoadingShell. Default 'standard'. */
  tier?: LoadingTier
}

// Single source of truth for the overlay stacking order.
const PROGRESS_BAR_Z = 2000
const BACKDROP_Z = 1999

export function RouteLoadingOverlay({
  visible = true,
  message = 'Opening page...',
  showProgressBar = true,
  tier = 'standard',
}: RouteLoadingOverlayProps) {
  const beginPhase = useLoadingLifecycleStore((s) => s.beginPhase)

  useEffect(() => {
    if (visible) {
      beginPhase('navigation', message)
    }
  }, [visible, message, beginPhase])

  return (
    <>
      {showProgressBar && (
        <Fade in={visible} unmountOnExit>
          <Box
            sx={{
              position: 'fixed',
              top: 0,
              left: 0,
              right: 0,
              height: 3,
              zIndex: PROGRESS_BAR_Z,
              pointerEvents: 'none',
              overflow: 'hidden',
            }}
          >
            <Box
              sx={{
                width: '35%',
                height: '100%',
                borderRadius: 999,
                background:
                  'linear-gradient(90deg, transparent 0%, var(--game-primary, #00f0ff) 25%, var(--game-secondary, #ff00ff) 100%)',
                boxShadow: '0 0 16px rgba(0, 240, 255, 0.45)',
                animation: 'routeTransitionSlide 1s ease-in-out infinite',
              }}
            />
          </Box>
        </Fade>
      )}

      <Fade in={visible} unmountOnExit>
        <Box
          sx={{
            position: 'fixed',
            inset: 0,
            zIndex: BACKDROP_Z,
            pointerEvents: 'none',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            bgcolor: 'rgba(7, 10, 18, 0.18)',
            backdropFilter: 'blur(4px)',
          }}
        >
          <LoadingShell message={message} phase="navigation" variant="overlay" tier={tier} />
        </Box>
      </Fade>

      <style>{`
        @keyframes routeTransitionSlide {
          0% { transform: translateX(-120%); opacity: 0.2; }
          15% { opacity: 1; }
          100% { transform: translateX(320%); opacity: 0.9; }
        }
      `}</style>
    </>
  )
}

export default RouteLoadingOverlay
