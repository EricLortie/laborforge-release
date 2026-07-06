import { useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'

export interface DiscoverUrlStateOptions {
  pageKey?: string
  searchKey?: string
}

export function useDiscoverUrlState(options: DiscoverUrlStateOptions = {}) {
  const [searchParams, setSearchParams] = useSearchParams()
  const pageKey = options.pageKey ?? 'page'
  const searchKey = options.searchKey ?? 'q'

  const getString = useCallback(
    (key: string, fallback = '') => searchParams.get(key) ?? fallback,
    [searchParams],
  )

  const getNumber = useCallback(
    (key: string, fallback = 0) => {
      const rawValue = searchParams.get(key)
      if (!rawValue) return fallback
      const parsed = Number(rawValue)
      return Number.isFinite(parsed) && parsed >= 0 ? parsed : fallback
    },
    [searchParams],
  )

  const setValues = useCallback(
    (updates: Record<string, string | number | undefined | null>) => {
      const nextParams = new URLSearchParams(searchParams)
      Object.entries(updates).forEach(([key, value]) => {
        if (value === undefined || value === null || value === '') {
          nextParams.delete(key)
          return
        }
        nextParams.set(key, String(value))
      })
      const currentQuery = searchParams.toString()
      const nextQuery = nextParams.toString()
      if (currentQuery === nextQuery) return
      // No emitNavigationIntent here: tab switches, search updates, category
      // chips, pagination — all of these are search-param-only changes inside
      // /discover. The user never leaves the page, so the global "Opening
      // page…" route-transition overlay is the wrong feedback surface. With
      // RouteTransitionIndicator now ignoring search-only nav (see
      // FRONTEND_AUDIT_2026_06_04.md finding #4), firing the intent here
      // just produced a ~1.5s flash of the overlay because no pathname
      // change ever arrived to anchor it — the safety timer eventually
      // hid it. The page's own React Query placeholderData / table-fade
      // states are the right feedback for in-page filter changes.
      setSearchParams(nextParams, { replace: true })
    },
    [searchParams, setSearchParams],
  )

  const setPage = useCallback(
    (nextPage: number) => setValues({ [pageKey]: nextPage > 0 ? nextPage : undefined }),
    [pageKey, setValues],
  )

  const setSearch = useCallback(
    (nextSearch: string) => setValues({ [searchKey]: nextSearch || undefined, [pageKey]: undefined }),
    [pageKey, searchKey, setValues],
  )

  return {
    searchParams,
    getString,
    getNumber,
    setValues,
    page: getNumber(pageKey, 0),
    search: getString(searchKey, ''),
    setPage,
    setSearch,
  }
}
