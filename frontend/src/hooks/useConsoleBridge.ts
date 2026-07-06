import { useCallback, useEffect, useState } from 'react'

/**
 * useConsoleBridge — detection + control for the LaborForge Console ↔ site
 * channel. See docs/plans/CONSOLE_SITE_CONTROL_CHANNEL.md.
 *
 * The site is loaded inside the Console's webview by navigation, so none of the
 * Console's Wails bindings reach it. Instead the Console:
 *   1. appends `?lfconsole=<token>` when it navigates here (the marker), and
 *   2. runs a loopback control server at 127.0.0.1:38017.
 *
 * `inConsole` is true ONLY when BOTH hold — the marker is present (this webview
 * was opened by the Console) AND the control server answers (a Console really is
 * running). That gates the button off on prod (no marker) and in a plain browser
 * (no marker), and guards against a stale/forged marker (no server).
 */

const CONSOLE_ORIGIN = 'http://127.0.0.1:38017'
const MARKER_PARAM = 'lfconsole'
const STORAGE_KEY = 'lf.console.token'

interface ConsoleBridge {
  /** The site is running inside a verified LaborForge Console. */
  inConsole: boolean
  /** Ask the Console to step back out of the site into its own UI. */
  returnToConsole: () => void
}

function readToken(): string | null {
  try {
    const params = new URLSearchParams(window.location.search)
    const fromUrl = params.get(MARKER_PARAM)
    if (fromUrl) {
      sessionStorage.setItem(STORAGE_KEY, fromUrl)
      // Strip the marker from the visible URL so it doesn't leak into links,
      // history, or shares — the token now lives in sessionStorage for the tab.
      params.delete(MARKER_PARAM)
      const qs = params.toString()
      window.history.replaceState(
        {},
        '',
        window.location.pathname + (qs ? `?${qs}` : '') + window.location.hash,
      )
      return fromUrl
    }
    return sessionStorage.getItem(STORAGE_KEY)
  } catch {
    // sessionStorage / URL APIs unavailable (very old webview) → no bridge.
    return null
  }
}

export function useConsoleBridge(): ConsoleBridge {
  const [inConsole, setInConsole] = useState(false)
  const [token, setToken] = useState<string | null>(null)

  useEffect(() => {
    const tok = readToken()
    if (!tok) return
    setToken(tok)

    // Verify a Console is actually reachable before showing any Console UI.
    const controller = new AbortController()
    fetch(`${CONSOLE_ORIGIN}/console/info`, { signal: controller.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((info) => {
        if (info && info.console === true) setInConsole(true)
      })
      .catch(() => {
        /* no Console reachable → leave inConsole false (no button) */
      })
    return () => controller.abort()
  }, [])

  const returnToConsole = useCallback(() => {
    if (!token) return
    // Fire-and-forget: the Console reloads its own webview on receipt, so we
    // don't expect to act on a response.
    fetch(`${CONSOLE_ORIGIN}/console/return`, {
      method: 'POST',
      headers: { 'X-Console-Token': token },
    }).catch(() => {
      /* best effort — if the Console went away there's nothing to return to */
    })
  }, [token])

  return { inConsole, returnToConsole }
}
