import { useEffect } from 'react'

import { spatialNav } from './spatialNav'
import type { NavDirection } from './gamepad'

const ARROW_DIRECTIONS: Record<string, NavDirection> = {
  ArrowUp: 'up',
  ArrowDown: 'down',
  ArrowLeft: 'left',
  ArrowRight: 'right',
}

// Widgets that consume arrows themselves — spatial nav must not hijack them.
const ARROW_CONSUMING = '[role="listbox"],[role="menu"],[role="menubar"],[role="grid"],[role="tablist"],[role="tree"],[role="slider"],[role="spinbutton"],[data-arrow-nav]'

function isEditableTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el || !el.tagName) return false
  const tag = el.tagName.toLowerCase()
  if (tag === 'input' || tag === 'textarea' || tag === 'select') return true
  if (el.isContentEditable) return true
  return false
}

/**
 * Arrow-key spatial navigation. Mount once at the app root.
 *
 * Conservative by design so it doesn't fight the page: it only acts when focus
 * is NOT in an editable field or an arrow-consuming widget, and it only
 * preventDefaults when it actually moves focus (otherwise the page scrolls as
 * usual). Activation stays native (Enter/click); the gamepad driver synthesizes
 * activation via spatialNav.activate(). Heuristics here are expected to be tuned.
 */
export function useSpatialNav(): void {
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const dir = ARROW_DIRECTIONS[event.key]
      if (!dir) return
      if (event.metaKey || event.ctrlKey || event.altKey) return
      const target = event.target as HTMLElement | null
      if (isEditableTarget(target)) return
      if (target && target.closest(ARROW_CONSUMING)) return

      if (spatialNav.move(dir)) {
        event.preventDefault()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])
}
