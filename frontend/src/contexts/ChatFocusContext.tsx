import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { useLocation } from 'react-router-dom'

/**
 * ChatFocusContext
 *
 * Single source of truth for the chat surface's "focus level" so chrome that
 * lives outside the chat tree (the global MobileBottomNav, the app Sidebar) can
 * react to the chat becoming the center of attention.
 *
 * Two distinct expressions, one piece of state:
 *  - `composing`  — mobile, transient. Driven by the composer gaining focus.
 *                   The bottom nav slides away and the page chrome collapses so
 *                   the keyboard + conversation own the viewport. Auto-clears on
 *                   blur.
 *  - `immersive`  — desktop, sticky. An explicit "podcast / zen" toggle. The
 *                   sidebar collapses, secondary panels clear, the message
 *                   column centers. Persists until the user exits (toggle/Esc).
 *
 * `immersive` outranks `composing`: once the user has opted into the immersive
 * layout, a stray composer focus/blur must not yank chrome around underneath
 * them.
 *
 * The provider lives high in the authenticated tree (next to
 * SidebarOffsetProvider). Outside it, `useChatFocus()` returns inert defaults so
 * surfaces that reuse the chat components (sidebar chat, public chat) are
 * unaffected.
 */

export type ChatFocusLevel = 'idle' | 'composing' | 'immersive'

interface ChatFocusContextValue {
  focusLevel: ChatFocusLevel
  /** Mobile composer-focus reflow is active. */
  isComposing: boolean
  /** Desktop podcast/zen layout is active. */
  isImmersive: boolean
  /**
   * Mobile: report composer focus. No-op while immersive (immersive wins) so a
   * focus event under the zen layout doesn't churn chrome.
   */
  setComposing: (composing: boolean) => void
  enterImmersive: () => void
  exitImmersive: () => void
  toggleImmersive: () => void
}

const noop = () => {}

const ChatFocusContext = createContext<ChatFocusContextValue>({
  focusLevel: 'idle',
  isComposing: false,
  isImmersive: false,
  setComposing: noop,
  enterImmersive: noop,
  exitImmersive: noop,
  toggleImmersive: noop,
})

export const useChatFocus = () => useContext(ChatFocusContext)

export const ChatFocusProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [focusLevel, setFocusLevel] = useState<ChatFocusLevel>('idle')
  const location = useLocation()

  // Navigating away from the current page always returns chrome to its resting
  // state — immersive should never "stick" onto an unrelated route, and a
  // composing reflow left mid-transition would otherwise leak.
  useEffect(() => {
    setFocusLevel('idle')
  }, [location.pathname])

  const setComposing = useCallback((composing: boolean) => {
    setFocusLevel((prev) => {
      if (prev === 'immersive') return prev // immersive outranks transient focus
      if (composing) return 'composing'
      return prev === 'composing' ? 'idle' : prev
    })
  }, [])

  const enterImmersive = useCallback(() => setFocusLevel('immersive'), [])
  const exitImmersive = useCallback(() => {
    setFocusLevel((prev) => (prev === 'immersive' ? 'idle' : prev))
  }, [])
  const toggleImmersive = useCallback(() => {
    setFocusLevel((prev) => (prev === 'immersive' ? 'idle' : 'immersive'))
  }, [])

  const value = useMemo<ChatFocusContextValue>(
    () => ({
      focusLevel,
      isComposing: focusLevel === 'composing',
      isImmersive: focusLevel === 'immersive',
      setComposing,
      enterImmersive,
      exitImmersive,
      toggleImmersive,
    }),
    [focusLevel, setComposing, enterImmersive, exitImmersive, toggleImmersive],
  )

  return <ChatFocusContext.Provider value={value}>{children}</ChatFocusContext.Provider>
}
