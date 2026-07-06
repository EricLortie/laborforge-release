import { useEffect, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { globalSearch, type SearchEnvelope } from '../api/search'

/**
 * Debounced React Query hook backing the global search palette.
 *
 * The raw `query` is debounced (180ms, matching the slash-command autocomplete)
 * before hitting the API; `keepPreviousData` avoids result flicker while the
 * next request is in flight. Disabled until at least one character is typed.
 */
export function useGlobalSearch(query: string, scope: 'workspace' | 'discover' = 'workspace') {
  const [debounced, setDebounced] = useState(query)

  useEffect(() => {
    const timer = setTimeout(() => setDebounced(query), 180)
    return () => clearTimeout(timer)
  }, [query])

  const term = debounced.trim()

  return useQuery<SearchEnvelope>({
    queryKey: ['global-search', term, scope],
    queryFn: () => globalSearch({ q: term, scope }),
    enabled: term.length >= 1,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  })
}
