import { useCallback, useRef } from 'react'

/**
 * useCoalescedFetcher — collapse rapid duplicate fetch calls into at most
 * two requests: one immediate, plus a single trailing one if any callers
 * fired while the first was in flight.
 *
 * Designed for badge / counter refetches that get triggered by multiple
 * independent signals (initial mount, WebSocket events, button-click
 * post-mutations) — the platform notification + conversations contexts
 * are the canonical examples. Without coalescing, a burst of N triggers
 * within a few hundred ms produces N near-identical HTTP calls; this
 * hook caps that at 2 (leading + optional trailing) while still
 * guaranteeing the latest state wins.
 *
 * Usage:
 *
 *   const refresh = useCoalescedFetcher(async () => {
 *     const resp = await api.get('/api/notifications/unread-count', { params })
 *     setUnreadCount(resp.data?.count || 0)
 *   })
 *
 *   useEffect(() => { refresh() }, [ecosystemId, refresh])
 *
 * Refs:
 * - docs/reports/FRONTEND_AUDIT_2026_06_04.md finding #12
 */
export function useCoalescedFetcher(
  fetcher: () => Promise<void>,
): () => Promise<void> {
  const inFlightRef = useRef(false)
  const trailingRef = useRef(false)
  // Capture latest fetcher so updates between calls take effect on the next
  // round without recreating the returned callable (which is intentionally
  // stable so it can sit in dependency arrays without invalidating consumers).
  const fetcherRef = useRef(fetcher)
  fetcherRef.current = fetcher

  return useCallback(async () => {
    if (inFlightRef.current) {
      trailingRef.current = true
      return
    }
    inFlightRef.current = true
    try {
      do {
        trailingRef.current = false
        await fetcherRef.current()
      } while (trailingRef.current)
    } finally {
      inFlightRef.current = false
    }
  }, [])
}
