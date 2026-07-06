import { useEffect, useRef } from 'react'

/**
 * Per-conversation composer draft persistence.
 *
 * Chat composers lose the in-progress message on refresh / navigate-away /
 * conversation-switch because the draft lives in ephemeral component state.
 * This hook mirrors the draft to localStorage (debounced), keyed by
 * conversation, and restores it on mount — matching the "your draft is still
 * here" behavior users expect from ChatGPT/Claude/Slack.
 *
 * Restore is one-shot per conversation key and only fires when the composer is
 * empty, so it never clobbers text the user is actively typing. The draft is
 * cleared automatically when the value goes empty (i.e. on send).
 */

const PREFIX = 'lf:composer-draft:'
/** Don't persist absurdly large drafts (avoids evicting other localStorage). */
const MAX_DRAFT_CHARS = 100_000
const DEBOUNCE_MS = 400

function draftKey(id: number | string | null | undefined): string {
  return `${PREFIX}${id ?? 'new'}`
}

/** Remove a stored draft (e.g. after a successful send that changes surface). */
export function clearComposerDraft(id: number | string | null | undefined): void {
  try {
    localStorage.removeItem(draftKey(id))
  } catch {
    /* storage unavailable — nothing to clear */
  }
}

export function useComposerDraft(
  conversationId: number | string | null | undefined,
  value: string,
  setValue: (v: string) => void,
): void {
  const key = draftKey(conversationId)
  const restoredForRef = useRef<string | null>(null)

  // Restore once per key, and only into an empty composer.
  useEffect(() => {
    if (restoredForRef.current === key) return
    restoredForRef.current = key
    if (value) return // user already has text for this surface — don't overwrite
    try {
      const saved = localStorage.getItem(key)
      if (saved) setValue(saved)
    } catch {
      /* storage unavailable */
    }
    // Intentionally keyed only on `key`: restore is a per-conversation one-shot,
    // not a reaction to every keystroke.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  // Persist (debounced). Empty value clears the stored draft (covers send).
  useEffect(() => {
    const handle = setTimeout(() => {
      try {
        if (value && value.length <= MAX_DRAFT_CHARS) {
          localStorage.setItem(key, value)
        } else {
          localStorage.removeItem(key)
        }
      } catch {
        /* storage unavailable / quota — best-effort */
      }
    }, DEBOUNCE_MS)
    return () => clearTimeout(handle)
  }, [key, value])
}

export default useComposerDraft
