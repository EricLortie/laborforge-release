import { useEffect, useRef, useState } from 'react'
import { coerceEffort, DEFAULT_EFFORT, type EffortLevel } from '../utils/effort'

/**
 * Per-conversation sticky effort level ("brain ladder"), persisted to
 * localStorage. Mirrors useComposerDraft: restore once per conversation key,
 * persist on change, default `mid` (which is stored as "no entry" so the
 * baseline stays clean). See docs/plans/EFFORT_TOGGLE_BRAIN_LADDER.md.
 */

const PREFIX = 'lf:composer-effort:'

function effortKey(id: number | string | null | undefined): string {
  return `${PREFIX}${id ?? 'new'}`
}

export function useStickyEffort(
  conversationId: number | string | null | undefined,
): [EffortLevel, (level: EffortLevel) => void] {
  const key = effortKey(conversationId)
  const [effort, setEffort] = useState<EffortLevel>(DEFAULT_EFFORT)
  const restoredForRef = useRef<string | null>(null)

  // Restore once per conversation key.
  useEffect(() => {
    if (restoredForRef.current === key) return
    restoredForRef.current = key
    try {
      const saved = localStorage.getItem(key)
      setEffort(saved ? coerceEffort(saved) : DEFAULT_EFFORT)
    } catch {
      setEffort(DEFAULT_EFFORT)
    }
  }, [key])

  // Persist on change (mid ⇒ clear, so the baseline leaves no trace).
  useEffect(() => {
    if (restoredForRef.current !== key) return
    try {
      if (effort === DEFAULT_EFFORT) localStorage.removeItem(key)
      else localStorage.setItem(key, effort)
    } catch {
      /* storage unavailable — best-effort */
    }
  }, [key, effort])

  return [effort, setEffort]
}

export default useStickyEffort
