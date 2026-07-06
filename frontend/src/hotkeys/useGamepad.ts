import { useEffect, useMemo, useRef } from 'react'

import { actionRegistry } from './ActionRegistry'
import { spatialNav } from './spatialNav'
import { useHotkeyConfigQuery, effectiveBindings } from './useHotkeys'
import type { HotkeyBinding } from '../api/hotkeys'
import {
  buttonToken,
  isButtonPressed,
  stickDirection,
  tokenToDirection,
  type NavDirection,
} from './gamepad'

/**
 * Gamepad input driver. Mount once at the app root.
 *
 * Polls navigator.getGamepads() on requestAnimationFrame, edge-detects buttons,
 * and dispatches the matching `gamepad` bindings against the ActionRegistry
 * (press → run, hold → onHoldStart/End) — the SAME actions keyboard shortcuts
 * use. Unbound d-pad / left-stick drive spatial navigation, and button A
 * activates the focused element (gamepad has no native Enter). Explicit bindings
 * always take precedence over the nav defaults.
 *
 * The loop only runs while a gamepad is connected.
 */
export function useGamepad(): void {
  const { data } = useHotkeyConfigQuery()
  const bindings = useMemo<HotkeyBinding[]>(
    () => effectiveBindings(data).filter((b) => b.enabled && !!b.gamepad),
    [data],
  )
  const enabled = data?.config.enabled ?? true

  const stateRef = useRef<{ bindings: HotkeyBinding[]; enabled: boolean }>({ bindings, enabled })
  stateRef.current = { bindings, enabled }

  useEffect(() => {
    let raf = 0
    const prevButtons = new Map<number, boolean[]>()
    const prevStickDir = new Map<number, NavDirection | null>()
    const activeHolds = new Map<string, () => void>()

    const findBinding = (token: string): HotkeyBinding | undefined =>
      stateRef.current.bindings.find((b) => b.gamepad === token && actionRegistry.has(b.action))

    const onButtonDown = (token: string) => {
      const binding = findBinding(token)
      if (binding) {
        const action = actionRegistry.get(binding.action)
        if (!action) return
        const isHold = binding.trigger === 'hold' || Boolean(action.onHoldStart)
        if (isHold) {
          if (activeHolds.has(binding.action)) return
          if (action.onHoldStart) action.onHoldStart()
          else action.run()
          activeHolds.set(binding.action, action.onHoldEnd ?? (() => {}))
        } else {
          action.run()
        }
        return
      }
      // Nav defaults for unbound buttons.
      const dir = tokenToDirection(token)
      if (dir) {
        spatialNav.move(dir)
        return
      }
      if (token === 'button:a') spatialNav.activate()
    }

    const onButtonUp = (token: string) => {
      const binding = findBinding(token)
      if (binding) {
        const end = activeHolds.get(binding.action)
        if (end) {
          end()
          activeHolds.delete(binding.action)
        }
      }
    }

    const releaseAllHolds = () => {
      for (const end of activeHolds.values()) end()
      activeHolds.clear()
    }

    const poll = () => {
      if (stateRef.current.enabled) {
        const pads = navigator.getGamepads ? navigator.getGamepads() : []
        for (const pad of pads) {
          if (!pad) continue
          const prev = prevButtons.get(pad.index) ?? []
          const cur: boolean[] = []
          for (let i = 0; i < pad.buttons.length; i++) {
            const pressed = isButtonPressed(pad.buttons[i])
            cur[i] = pressed
            const token = buttonToken(i)
            if (!token) continue
            if (pressed && !prev[i]) onButtonDown(token)
            else if (!pressed && prev[i]) onButtonUp(token)
          }
          prevButtons.set(pad.index, cur)

          // Left stick -> nav (edge: only on entering a direction from neutral/other).
          const dir = stickDirection(pad.axes[0] ?? 0, pad.axes[1] ?? 0)
          const prevDir = prevStickDir.get(pad.index) ?? null
          if (dir && dir !== prevDir) spatialNav.move(dir)
          prevStickDir.set(pad.index, dir)
        }
      }
      raf = requestAnimationFrame(poll)
    }

    const start = () => {
      if (!raf) raf = requestAnimationFrame(poll)
    }
    const stop = () => {
      if (raf) {
        cancelAnimationFrame(raf)
        raf = 0
      }
      releaseAllHolds()
    }

    const anyPadConnected = (): boolean => {
      const pads = navigator.getGamepads ? navigator.getGamepads() : []
      return Array.from(pads).some(Boolean)
    }

    const onConnect = () => start()
    const onDisconnect = () => {
      if (!anyPadConnected()) stop()
    }

    window.addEventListener('gamepadconnected', onConnect)
    window.addEventListener('gamepaddisconnected', onDisconnect)
    if (anyPadConnected()) start()

    return () => {
      window.removeEventListener('gamepadconnected', onConnect)
      window.removeEventListener('gamepaddisconnected', onDisconnect)
      stop()
    }
  }, [])
}
