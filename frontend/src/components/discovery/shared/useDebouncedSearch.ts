import { useEffect, useRef, useState } from 'react'

/**
 * Decouples the search *input* from the *committed* search term (URL + fetch).
 *
 * The input stays fully responsive via local state, while the expensive commit
 * (URL write → data refetch) is debounced until the user pauses typing. This
 * both quiets the per-keystroke refetch storm and removes the input lag that a
 * directly-URL-bound field exhibits under fast input.
 *
 * External changes to the committed value (reset filters, back/forward
 * navigation) are adopted back into the input so it never goes stale.
 *
 * @param committed the current committed value (e.g. the `q` URL param)
 * @param commit    writes a new value to the URL — and thus triggers a refetch
 * @param delayMs   debounce delay before committing; defaults to 300ms
 * @returns `[inputValue, setInputValue]` — bind these to the search field
 */
export function useDebouncedSearch(
  committed: string,
  commit: (value: string) => void,
  delayMs = 300,
): [string, (value: string) => void] {
  const [local, setLocal] = useState(committed)

  // Keep the latest commit fn in a ref so the debounce effect doesn't reset its
  // timer when an unstable `commit` identity changes on every parent render.
  const commitRef = useRef(commit)
  useEffect(() => {
    commitRef.current = commit
  })

  // Adopt external committed changes (reset, navigation) into the input.
  useEffect(() => {
    setLocal(committed)
  }, [committed])

  // Debounce committing the local value. Re-runs (and reschedules) only when the
  // local/committed values or the delay change — classic trailing debounce.
  useEffect(() => {
    if (local === committed) return
    const handle = setTimeout(() => commitRef.current(local), delayMs)
    return () => clearTimeout(handle)
  }, [local, committed, delayMs])

  return [local, setLocal]
}
