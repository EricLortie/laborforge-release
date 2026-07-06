import { useEffect, useRef, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { useIsFetching } from '@tanstack/react-query'
import RouteLoadingOverlay from './RouteLoadingOverlay'
import type { LoadingTier } from './LoadingShell'
import { useRouteLoadingStore } from '../../stores/routeLoadingStore'
import { useLoadingLifecycleStore } from '../../stores/loadingLifecycleStore'
import { recordStartupTelemetry, startStartupSpan } from '../../utils/startupTelemetry'

// Visibility floor: once we show, we stay up at least this long so fast navs
// don't flash. Ceiling: hard stop even if fetches never drain (runaway query,
// network hang, etc.) so the user is never stuck behind the overlay.
const MIN_VISIBLE_MS = 250
const MAX_VISIBLE_MS = 6000
// If intent fires but no route change arrives within this window, the click
// didn't actually navigate (handler swallowed it, guard redirected inline,
// etc.) — drop the overlay so it doesn't linger on screen.
const INTENT_WITHOUT_ROUTE_MS = 1500
// After pathname has arrived AND fetches have drained back to their
// pre-transition baseline for this long, we consider the destination
// "settled" and begin the hide. The baseline captures background pollers
// (notifications, status, etc.) so they don't keep the overlay pinned up.
// A short grace avoids hiding in the gap between one query finishing and
// the next starting.
const IDLE_GRACE_MS = 150
// After the route arrives, wait at least this long for the destination's
// first fetch(es) to start. Without this, a momentary isFetching===baseline
// reading between route change and query start would hide the overlay
// before the destination has even begun loading.
const FETCH_START_GRACE_MS = 400
// Fast navigations show the minimal "glance" tier (animated mark + headline
// only). If the overlay is still up after this long, the destination is doing
// real work — escalate to the standard tier so the lifecycle checklist appears.
const GLANCE_ESCALATE_MS = 900

export function RouteTransitionIndicator() {
  const location = useLocation()
  const isFetching = useIsFetching()
  // Route-readiness markers (see routeLoadingStore). When a destination
  // registers a marker during the transition, the overlay hides on marker-clear
  // instead of the fetch/timer heuristic — tying hide to actual readiness.
  const routePending = useRouteLoadingStore((s) => s.pending)
  const routeRegisterSeq = useRouteLoadingStore((s) => s.registerSeq)

  const [visible, setVisible] = useState(false)
  const [tier, setTier] = useState<LoadingTier>('glance')

  const startedAtRef = useRef<number>(0)
  const routeArrivedAtRef = useRef<number | null>(null)
  const fetchBaselineRef = useRef<number>(0)
  const observedFetchRef = useRef<boolean>(false)
  const idleTimerRef = useRef<number | null>(null)
  const maxTimerRef = useRef<number | null>(null)
  const minFloorTimerRef = useRef<number | null>(null)
  const intentOnlyTimerRef = useRef<number | null>(null)
  const glanceTimerRef = useRef<number | null>(null)
  const firstRenderRef = useRef(true)
  // We treat ONLY pathname as the "route" for transition purposes. Query-string
  // changes (?tab=…, ?search=…, sort-order toggles, pagination, filter
  // chips, etc.) are in-page interactions — the user is still on the same
  // surface and shouldn't see an "Opening page…" overlay every time they
  // tweak a filter. The audit observed this exact issue on /discover when
  // switching tabs (FRONTEND_AUDIT_2026_06_04.md finding #4 / #14): the
  // route transition overlay covered the page for ~3s on every tab swap
  // even though the visitor never left /discover. The fetch-watcher below
  // still ensures a real cross-page navigation waits for its destination
  // queries to drain.
  const lastRouteRef = useRef(location.pathname)
  const currentRouteRef = useRef(location.pathname)
  const routeSpanRef = useRef<((details?: Record<string, unknown>) => void) | null>(null)
  // Readiness-marker tracking for the current transition.
  const seqAtStartRef = useRef<number>(0)
  const markerActiveRef = useRef<boolean>(false)

  const clearIdleTimer = () => {
    if (idleTimerRef.current !== null) {
      window.clearTimeout(idleTimerRef.current)
      idleTimerRef.current = null
    }
  }

  const hide = () => {
    clearIdleTimer()
    if (maxTimerRef.current !== null) {
      window.clearTimeout(maxTimerRef.current)
      maxTimerRef.current = null
    }
    if (minFloorTimerRef.current !== null) {
      window.clearTimeout(minFloorTimerRef.current)
      minFloorTimerRef.current = null
    }
    if (intentOnlyTimerRef.current !== null) {
      window.clearTimeout(intentOnlyTimerRef.current)
      intentOnlyTimerRef.current = null
    }
    if (glanceTimerRef.current !== null) {
      window.clearTimeout(glanceTimerRef.current)
      glanceTimerRef.current = null
    }
    setTier('glance')
    routeArrivedAtRef.current = null
    useLoadingLifecycleStore.getState().completePlatformStep('route')
    setVisible(false)
    routeSpanRef.current?.({ result: 'route-settled', route: currentRouteRef.current })
    routeSpanRef.current = null
  }

  const scheduleHide = () => {
    const elapsed = Date.now() - startedAtRef.current
    const remainingFloor = Math.max(0, MIN_VISIBLE_MS - elapsed)
    if (remainingFloor === 0) {
      hide()
    } else {
      if (minFloorTimerRef.current !== null) {
        window.clearTimeout(minFloorTimerRef.current)
      }
      minFloorTimerRef.current = window.setTimeout(() => {
        minFloorTimerRef.current = null
        hide()
      }, remainingFloor)
    }
  }

  const startTransition = (reason: 'intent' | 'route-change') => {
    // Collapse overlapping activations: intent immediately followed by
    // route-change keeps the same transition lifecycle instead of restarting.
    if (!visible) {
      startedAtRef.current = Date.now()
      // Snapshot the current fetch count as baseline. Background polling
      // queries that were already running shouldn't keep the overlay up.
      fetchBaselineRef.current = isFetching
      observedFetchRef.current = false
      // Snapshot the readiness-marker counter so we can detect a *new* marker
      // registered by the destination during this transition.
      seqAtStartRef.current = useRouteLoadingStore.getState().registerSeq
      markerActiveRef.current = false
      setVisible(true)
      setTier('glance')
      if (glanceTimerRef.current !== null) {
        window.clearTimeout(glanceTimerRef.current)
      }
      glanceTimerRef.current = window.setTimeout(() => {
        glanceTimerRef.current = null
        setTier('standard')
      }, GLANCE_ESCALATE_MS)
      routeSpanRef.current?.({ result: 'superseded', route: currentRouteRef.current })
      routeSpanRef.current = startStartupSpan('route-transition', {
        route: currentRouteRef.current,
        reason,
      })
      if (maxTimerRef.current !== null) {
        window.clearTimeout(maxTimerRef.current)
      }
      maxTimerRef.current = window.setTimeout(() => {
        maxTimerRef.current = null
        recordStartupTelemetry('route-transition-timeout', {
          route: currentRouteRef.current,
        })
        hide()
      }, MAX_VISIBLE_MS)
    }

    if (reason === 'intent') {
      if (intentOnlyTimerRef.current !== null) {
        window.clearTimeout(intentOnlyTimerRef.current)
      }
      intentOnlyTimerRef.current = window.setTimeout(() => {
        intentOnlyTimerRef.current = null
        // Route never arrived — click didn't navigate. Drop the overlay.
        if (routeArrivedAtRef.current === null) hide()
      }, INTENT_WITHOUT_ROUTE_MS)
    }
  }

  // Pathname change: destination URL has arrived. Mark it and let the fetch
  // watcher below decide when to hide. We deliberately watch ONLY
  // location.pathname (not location.search) — see the lastRouteRef docblock.
  useEffect(() => {
    const nextRoute = location.pathname
    currentRouteRef.current = nextRoute

    if (firstRenderRef.current) {
      firstRenderRef.current = false
      lastRouteRef.current = nextRoute
      recordStartupTelemetry('initial-route-ready', { route: nextRoute })
      return
    }

    if (lastRouteRef.current === nextRoute) {
      return
    }
    lastRouteRef.current = nextRoute

    useLoadingLifecycleStore.getState().resetForNavigation('Opening page...')
    useLoadingLifecycleStore.getState().setRowStatus('route', 'active', { activate: true })

    // If we got here without a prior intent (programmatic nav, back/forward),
    // start a transition now so the user still gets feedback.
    startTransition('route-change')
    routeArrivedAtRef.current = Date.now()
    // Any previously-armed idle hide is stale now — the route just changed.
    clearIdleTimer()
    // Intent successfully navigated; cancel the intent-only safety timer.
    if (intentOnlyTimerRef.current !== null) {
      window.clearTimeout(intentOnlyTimerRef.current)
      intentOnlyTimerRef.current = null
    }
  }, [location.pathname])

  // Fetch-readiness watcher: only engages after the destination route has
  // arrived. Hides once fetches have been idle for IDLE_GRACE_MS, subject to
  // the min-visible floor.
  useEffect(() => {
    if (!visible) return
    if (routeArrivedAtRef.current === null) return
    // If a readiness marker has taken over this transition, the marker watcher
    // owns the hide decision — don't let the fetch heuristic hide early.
    if (markerActiveRef.current) return

    if (isFetching > fetchBaselineRef.current) {
      observedFetchRef.current = true
      clearIdleTimer()
      return
    }
    // Baseline can only shrink — if background pollers stop during the
    // transition, lock in the lower number so re-triggered pollers don't
    // count as new navigation fetches.
    if (isFetching < fetchBaselineRef.current) {
      fetchBaselineRef.current = isFetching
    }

    // Don't hide based on an idle read until we've either seen fetches start
    // for this transition, or waited long enough that we can conclude the
    // destination has no queries to run.
    if (idleTimerRef.current !== null) return

    const sinceArrival = Date.now() - (routeArrivedAtRef.current ?? Date.now())
    // If no fetches have been observed yet, wait until the grace window
    // elapses before accepting idle as "settled" — the destination's
    // queries may not have started yet.
    const wait = !observedFetchRef.current
      ? Math.max(IDLE_GRACE_MS, FETCH_START_GRACE_MS - sinceArrival)
      : IDLE_GRACE_MS
    idleTimerRef.current = window.setTimeout(() => {
      idleTimerRef.current = null
      scheduleHide()
    }, wait)
  }, [visible, isFetching])

  // Readiness-marker watcher: when the destination has registered a "still
  // loading" marker during this transition, hold the overlay until all markers
  // clear, then hide (subject to the min-visible floor). This is the precise,
  // readiness-based hide; routes that never register a marker keep using the
  // fetch heuristic above. See routeLoadingStore / the unification plan.
  useEffect(() => {
    if (!visible) return
    if (routeArrivedAtRef.current === null) return
    const sawMarker = routeRegisterSeq > seqAtStartRef.current
    if (!sawMarker) return
    markerActiveRef.current = true
    clearIdleTimer()
    if (routePending > 0) return // still loading — keep the overlay up
    scheduleHide()
  }, [visible, routePending, routeRegisterSeq])

  useEffect(
    () => () => {
      clearIdleTimer()
      if (maxTimerRef.current !== null) window.clearTimeout(maxTimerRef.current)
      if (minFloorTimerRef.current !== null) window.clearTimeout(minFloorTimerRef.current)
      if (intentOnlyTimerRef.current !== null) window.clearTimeout(intentOnlyTimerRef.current)
      if (glanceTimerRef.current !== null) window.clearTimeout(glanceTimerRef.current)
    },
    [],
  )

  // Navigation intent detection. Explicit opt-in only: `<a href>` same-origin
  // clicks, `data-lf-item`, or `data-navigation-intent="true"`. Heuristic
  // keyword matching on action names has been removed — call
  // `emitNavigationIntent()` from `utils/navigationLoading` for non-anchor
  // programmatic navigation.
  useEffect(() => {
    const onNavIntent = () => {
      recordStartupTelemetry('navigation-intent', { route: currentRouteRef.current })
      startTransition('intent')
    }

    const hasNavigationIntentElement = (target: HTMLElement): boolean => {
      if (target.closest('[data-lf-item]')) return true
      if (target.closest('[data-navigation-intent="true"]')) return true
      return false
    }

    const isSameOriginAnchorNav = (anchor: HTMLAnchorElement): boolean => {
      if (anchor.target && anchor.target !== '_self') return false
      if (anchor.hasAttribute('download')) return false
      const href = anchor.getAttribute('href')
      if (!href || href.startsWith('#')) return false
      try {
        const url = new URL(anchor.href, window.location.origin)
        if (url.origin !== window.location.origin) return false
        const nextRoute = `${url.pathname}${url.search}`
        if (nextRoute === currentRouteRef.current) return false
        return true
      } catch {
        return false
      }
    }

    const onDocumentClick = (event: MouseEvent) => {
      if (event.defaultPrevented) return
      if (event.button !== 0) return
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return

      const target = event.target as HTMLElement | null
      if (!target) return

      const anchor = target.closest('a[href]') as HTMLAnchorElement | null
      if (anchor) {
        if (isSameOriginAnchorNav(anchor)) onNavIntent()
        return
      }

      if (hasNavigationIntentElement(target)) {
        onNavIntent()
      }
    }

    const onDocumentKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented) return
      if (event.key !== 'Enter' && event.key !== ' ') return
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return

      const target = event.target as HTMLElement | null
      if (!target) return

      const anchor = target.closest('a[href]') as HTMLAnchorElement | null
      if (anchor) {
        if (isSameOriginAnchorNav(anchor)) onNavIntent()
        return
      }

      if (hasNavigationIntentElement(target)) {
        onNavIntent()
      }
    }

    const onCustomIntent = () => {
      onNavIntent()
    }

    document.addEventListener('click', onDocumentClick, true)
    document.addEventListener('keydown', onDocumentKeyDown, true)
    window.addEventListener('laborforge:navigation-intent', onCustomIntent as EventListener)
    return () => {
      document.removeEventListener('click', onDocumentClick, true)
      document.removeEventListener('keydown', onDocumentKeyDown, true)
      window.removeEventListener('laborforge:navigation-intent', onCustomIntent as EventListener)
    }
  }, [])

  // Single shared overlay visual (see RouteLoadingOverlay / the unification plan).
  return <RouteLoadingOverlay visible={visible} tier={tier} />
}

export default RouteTransitionIndicator
