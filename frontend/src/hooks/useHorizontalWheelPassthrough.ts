import { useEffect, type RefObject } from 'react'

/**
 * useHorizontalWheelPassthrough — let vertical mouse-wheel scroll past a
 * horizontal-overflow container instead of being eaten by it.
 *
 * Why this exists: on Windows (and some Linux configurations), when the
 * pointer is over an element with `overflow-x: auto/scroll` and the user
 * spins the vertical mouse wheel, the browser auto-converts the delta into
 * a horizontal scroll on that element. The page does NOT scroll vertically.
 * Visitors land on a landing page full of horizontal carousels and get
 * stranded — they can't scroll past the first carousel because the wheel
 * keeps moving the carousel sideways instead of the page down. The audit
 * caught this directly across six carousels on /
 * (FRONTEND_AUDIT_2026_06_04.md finding #5).
 *
 * Behaviour:
 *
 *   - Wheel with |deltaY| > |deltaX|  → manual `window.scrollBy(deltaY)`,
 *                                       preventDefault on the wheel event.
 *                                       Page scrolls; carousel doesn't move.
 *   - Wheel with |deltaX| > |deltaY|  → no-op (browser handles natural
 *                                       horizontal trackpad swipes / shift-
 *                                       wheel as expected).
 *   - Wheel with both zero            → no-op.
 *
 * On macOS the browser already scrolls the page on vertical wheel over an
 * overflow-x element, so our preventDefault + scrollBy is functionally a
 * no-op (we cancel the page scroll the browser would have done, then do it
 * ourselves). Same scroll amount, same direction, no double-scroll. Safari /
 * Chrome / Firefox all behave identically here.
 *
 * Attach with `{ passive: false }` so preventDefault is honoured by all
 * browsers.
 */
export function useHorizontalWheelPassthrough(ref: RefObject<HTMLElement>): void {
  useEffect(() => {
    const el = ref.current
    if (!el) return

    const onWheel = (event: WheelEvent) => {
      const absX = Math.abs(event.deltaX)
      const absY = Math.abs(event.deltaY)
      if (absY <= absX || event.deltaY === 0) {
        // Predominantly horizontal — let the browser handle the carousel scroll.
        return
      }
      // Vertical wheel: don't let the carousel eat it. Cancel the default
      // (which on Windows would be horizontal-scroll-the-carousel) and apply
      // the delta to the page instead.
      event.preventDefault()
      window.scrollBy({ top: event.deltaY, behavior: 'auto' })
    }

    el.addEventListener('wheel', onWheel, { passive: false })
    return () => {
      el.removeEventListener('wheel', onWheel)
    }
  }, [ref])
}
