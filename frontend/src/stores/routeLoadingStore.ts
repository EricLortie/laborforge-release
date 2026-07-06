import { useEffect } from 'react'
import { create } from 'zustand'
import { useLoadingLifecycleStore } from './loadingLifecycleStore'

/**
 * Route-readiness registry for the navigation loading overlay.
 *
 * Problem this solves: `RouteTransitionIndicator` historically decided when to
 * hide the route overlay from `useIsFetching()` + a stack of timers
 * (`FETCH_START_GRACE_MS`, `IDLE_GRACE_MS`, a drifting fetch baseline, …). That
 * is decoupled from whether the destination is actually ready, so the overlay
 * could disappear before the page rendered (or linger long after).
 *
 * This store lets a destination page/section explicitly say "I'm still loading
 * my primary data" via {@link useMarkRouteReady}. While any marker is pending,
 * the overlay stays up; when they all clear, it hides. The indicator only adopts
 * this path once it observes a marker registered during the current transition —
 * routes that never call the hook fall back to the existing heuristic, so this
 * is fully backward compatible and incrementally adoptable.
 *
 * See docs/project-management/LOADING_OVERLAY_UNIFICATION_PLAN.md (Phase B).
 */
interface RouteLoadingState {
  /** Number of currently-registered "still loading" markers. */
  pending: number
  /**
   * Monotonic counter, bumped on every register (never on unregister). Lets the
   * indicator detect that a *new* marker appeared during the current transition,
   * even if markers register and clear faster than a render.
   */
  registerSeq: number
  /** Register a pending marker. Returns an idempotent unregister function. */
  registerPending: () => () => void
}

export const useRouteLoadingStore = create<RouteLoadingState>((set) => ({
  pending: 0,
  registerSeq: 0,
  registerPending: () => {
    set((s) => ({ pending: s.pending + 1, registerSeq: s.registerSeq + 1 }))
    let active = true
    return () => {
      if (!active) return
      active = false
      set((s) => ({ pending: Math.max(0, s.pending - 1) }))
    }
  },
}))

/**
 * Mark the current route/section as still loading its primary data.
 *
 * Pass the page's primary loading flag (e.g. React Query `isLoading`, or
 * `!isReady`). While `pending` is true a marker is held so the navigation
 * overlay stays up until the data is ready — instead of the overlay guessing.
 *
 * @example
 *   const { data, isLoading } = useQuery({ queryKey: [...], queryFn })
 *   useMarkRouteReady(isLoading)
 */
export function useMarkRouteReady(pending: boolean) {
  const registerPending = useRouteLoadingStore((s) => s.registerPending)
  const setRowStatus = useLoadingLifecycleStore((s) => s.setRowStatus)

  useEffect(() => {
    if (!pending) {
      setRowStatus('data', 'done')
      setRowStatus('page', 'done')
      return
    }

    setRowStatus('data', 'active', { activate: true })
    return registerPending()
  }, [pending, registerPending, setRowStatus])
}
