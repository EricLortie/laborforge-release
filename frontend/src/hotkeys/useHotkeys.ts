import { useEffect, useMemo, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'

import { getHotkeysConfig, type HotkeyBinding, type HotkeyConfigResponse } from '../api/hotkeys'
import { useOptionalEcosystem } from '../components/EcosystemProvider'
import { useSession } from '../components/SessionManager'
import { actionRegistry } from './ActionRegistry'
import { eventMatchesCombo, eventKey, mainKeyOfCombo } from './keys'

/**
 * React Query for the cascaded hotkey config + the caller's personal overrides.
 * Shared by the global dispatcher and the Keyboard Shortcuts settings tab.
 */
export function useHotkeyConfigQuery() {
  const eco = useOptionalEcosystem()
  const { isAuthenticated } = useSession()
  return useQuery<HotkeyConfigResponse>({
    queryKey: ['hotkeys-config', eco?.id],
    queryFn: getHotkeysConfig,
    enabled: Boolean(isAuthenticated && eco?.id),
    staleTime: 5 * 60 * 1000,
  })
}

/**
 * Merge the cascaded ecosystem bindings (layers 1-3) with the user's personal
 * overrides (layer 4) by `action` id. The user layer wins per-action; actions
 * the user hasn't touched stay inherited.
 */
export function effectiveBindings(resp: HotkeyConfigResponse | undefined): HotkeyBinding[] {
  if (!resp) return []
  const byAction = new Map<string, HotkeyBinding>()
  for (const b of resp.config.bindings) byAction.set(b.action, b)
  for (const b of resp.user_overrides) byAction.set(b.action, b)
  return Array.from(byAction.values())
}

function isEditableTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el || !el.tagName) return false
  const tag = el.tagName.toLowerCase()
  if (tag === 'input' || tag === 'textarea' || tag === 'select') return true
  if (el.isContentEditable) return true
  return false
}

/**
 * Mount ONCE at the app root. Installs a single window-level keydown listener
 * that dispatches registered actions according to the resolved bindings.
 *
 * - Activation gate: an action fires only while it is registered in the
 *   ActionRegistry (page-scoped actions register/unregister with their component).
 * - Conflict resolution: page-scoped bindings beat global ones for the same combo.
 * - Focus-aware: bindings are ignored while typing in an editable field unless the
 *   action opts in via `allowInInput` (e.g. the global search palette).
 */
export function useHotkeys(): void {
  const { data } = useHotkeyConfigQuery()
  const bindings = useMemo(() => effectiveBindings(data), [data])
  const enabled = data?.config.enabled ?? true

  // Keep the latest state in a ref so the listener is attached only once.
  const stateRef = useRef<{ bindings: HotkeyBinding[]; enabled: boolean }>({ bindings, enabled })
  stateRef.current = { bindings, enabled }

  useEffect(() => {
    // action id -> { end?, key } for bindings currently held down (push-to-talk).
    const activeHolds = new Map<string, { end?: () => void; key: string }>()

    const onKeyDown = (event: KeyboardEvent) => {
      const { bindings: binds, enabled: isEnabled } = stateRef.current
      if (!isEnabled) return

      // Keyboard dispatcher only consumes `keys` bindings (gamepad is Phase 2).
      const candidates = binds
        .filter(
          (b) => b.enabled && !!b.keys && eventMatchesCombo(event, b.keys) && actionRegistry.has(b.action),
        )
        // page-scoped (more specific) before global
        .sort((a, b) => (a.scope === 'global' ? 1 : 0) - (b.scope === 'global' ? 1 : 0))

      const editable = isEditableTarget(event.target)
      for (const binding of candidates) {
        const action = actionRegistry.get(binding.action)
        if (!action) continue
        if (editable && !action.allowInInput) continue

        const isHold = binding.trigger === 'hold' || Boolean(action.onHoldStart)
        if (isHold) {
          // Ignore key-repeat while already held.
          if (activeHolds.has(binding.action)) {
            event.preventDefault()
            return
          }
          event.preventDefault()
          if (action.onHoldStart) action.onHoldStart()
          else action.run()
          activeHolds.set(binding.action, { end: action.onHoldEnd, key: mainKeyOfCombo(binding.keys as string) })
          return
        }

        event.preventDefault()
        action.run()
        return
      }
    }

    const onKeyUp = (event: KeyboardEvent) => {
      if (activeHolds.size === 0) return
      const released = eventKey(event)
      for (const [actionId, held] of activeHolds) {
        // End on release of the main key (modifier releases don't end the hold).
        if (released === held.key) {
          held.end?.()
          activeHolds.delete(actionId)
        }
      }
    }

    // Safety: if focus leaves the window mid-hold, release everything.
    const onBlur = () => {
      for (const [, held] of activeHolds) held.end?.()
      activeHolds.clear()
    }

    window.addEventListener('keydown', onKeyDown)
    window.addEventListener('keyup', onKeyUp)
    window.addEventListener('blur', onBlur)
    return () => {
      window.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('keyup', onKeyUp)
      window.removeEventListener('blur', onBlur)
    }
  }, [])
}
