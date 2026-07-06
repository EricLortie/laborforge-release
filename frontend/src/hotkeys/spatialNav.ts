import type { NavDirection } from './gamepad'

/**
 * Spatial navigation — roving focus among visible, focusable elements driven by
 * arrow keys / d-pad / left stick (a directional "move") plus an "activate".
 *
 * This is the deliberately-iterative part of the input system: the candidate
 * selection and scoring are heuristics meant to be tuned over time. The MVP uses
 * a standard nearest-in-direction score (primary-axis distance + cross-axis
 * penalty) over on-screen focusables.
 *
 * Singleton, like actionRegistry — input-source drivers (keyboard, gamepad) call
 * into it so there's one focus model regardless of device.
 */

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
  '[role="button"]:not([disabled])',
  '[role="link"]',
  '[role="menuitem"]',
  '[role="option"]',
  '[data-game-component]',
].join(',')

interface Rect {
  cx: number
  cy: number
  left: number
  right: number
  top: number
  bottom: number
}

function rectOf(el: Element): Rect {
  const r = el.getBoundingClientRect()
  return {
    cx: r.left + r.width / 2,
    cy: r.top + r.height / 2,
    left: r.left,
    right: r.right,
    top: r.top,
    bottom: r.bottom,
  }
}

function isVisible(el: HTMLElement): boolean {
  if (el.offsetParent === null && getComputedStyle(el).position !== 'fixed') return false
  const r = el.getBoundingClientRect()
  if (r.width <= 1 || r.height <= 1) return false
  // On screen (allow a small margin).
  if (r.bottom < 0 || r.top > window.innerHeight) return false
  if (r.right < 0 || r.left > window.innerWidth) return false
  return true
}

class SpatialNav {
  private enabled = true

  setEnabled(on: boolean): void {
    this.enabled = on
  }

  isEnabled(): boolean {
    return this.enabled
  }

  private candidates(): HTMLElement[] {
    const els = Array.from(document.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR))
    return els.filter((el) => isVisible(el))
  }

  /**
   * Move focus one step in `dir`. Returns true if focus actually moved (callers
   * preventDefault only then, so the page can still scroll when there's nothing
   * to move to).
   */
  move(dir: NavDirection): boolean {
    if (!this.enabled) return false
    const cands = this.candidates()
    if (cands.length === 0) return false

    const active = document.activeElement as HTMLElement | null
    const from = active && cands.includes(active) ? rectOf(active) : this.viewportAnchor(dir)

    let best: HTMLElement | null = null
    let bestScore = Infinity
    for (const el of cands) {
      if (el === active) continue
      const r = rectOf(el)
      if (!this.inDirection(from, r, dir)) continue
      const score = this.score(from, r, dir)
      if (score < bestScore) {
        bestScore = score
        best = el
      }
    }
    if (best) {
      best.focus()
      best.scrollIntoView({ block: 'nearest', inline: 'nearest' })
      return true
    }
    return false
  }

  /** Activate (click) the focused element — used by gamepad A, where there's no native Enter. */
  activate(): void {
    const el = document.activeElement as HTMLElement | null
    if (el && el !== document.body) el.click()
  }

  // A virtual starting rect at the appropriate screen edge so the first move from
  // "nothing focused" picks the nearest element entering from that edge.
  private viewportAnchor(dir: NavDirection): Rect {
    const w = window.innerWidth
    const h = window.innerHeight
    const pt = {
      up: { x: w / 2, y: h },
      down: { x: w / 2, y: 0 },
      left: { x: w, y: h / 2 },
      right: { x: 0, y: h / 2 },
    }[dir]
    return { cx: pt.x, cy: pt.y, left: pt.x, right: pt.x, top: pt.y, bottom: pt.y }
  }

  private inDirection(from: Rect, to: Rect, dir: NavDirection): boolean {
    const margin = 1
    switch (dir) {
      case 'up':
        return to.cy < from.cy - margin
      case 'down':
        return to.cy > from.cy + margin
      case 'left':
        return to.cx < from.cx - margin
      case 'right':
        return to.cx > from.cx + margin
    }
  }

  // Lower is better: primary-axis travel + a penalty for cross-axis offset.
  private score(from: Rect, to: Rect, dir: NavDirection): number {
    const dx = to.cx - from.cx
    const dy = to.cy - from.cy
    const primary = dir === 'up' || dir === 'down' ? Math.abs(dy) : Math.abs(dx)
    const cross = dir === 'up' || dir === 'down' ? Math.abs(dx) : Math.abs(dy)
    return primary + cross * 2
  }
}

export const spatialNav = new SpatialNav()
