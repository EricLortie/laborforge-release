import { useCallback, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

/**
 * useDiscoverFilters
 *
 * Centralized filter state management for discovery pages.
 * Handles tab state (URL-synced), search, filters, and pagination.
 *
 * Features:
 * - Tab state persisted in URL search params
 * - Automatic page reset on filter/search changes
 * - Type-safe filter configuration
 * - Memoized callbacks for performance
 *
 * @example
 * ```tsx
 * const {
 *   activeTab,
 *   setActiveTab,
 *   searchQuery,
 *   setSearchQuery,
 *   filters,
 *   setFilter,
 *   page,
 *   setPage,
 *   resetFilters,
 *   pageSize,
 * } = useDiscoverFilters({
 *   defaultTab: 'featured',
 *   defaultPageSize: 12,
 *   filterKeys: ['category'],
 * })
 * ```
 */

// =============================================================================
// TYPES
// =============================================================================

export interface UseDiscoverFiltersOptions<TTab extends string = string> {
  /** Default tab when none is in URL */
  defaultTab: TTab
  /** Default page size for pagination */
  defaultPageSize?: number
  /** Filter keys to track (e.g., ['category', 'type']) */
  filterKeys?: string[]
  /** URL param name for tab (default: 'tab') */
  tabParam?: string
}

export interface UseDiscoverFiltersResult<TTab extends string = string> {
  /** Current active tab */
  activeTab: TTab
  /** Set active tab (updates URL and resets page) */
  setActiveTab: (tab: TTab) => void
  /** Current search query */
  searchQuery: string
  /** Set search query (resets page) */
  setSearchQuery: (query: string) => void
  /** Current filter values */
  filters: Record<string, string>
  /** Set a specific filter value (resets page) */
  setFilter: (key: string, value: string) => void
  /** Current page (0-indexed) */
  page: number
  /** Set page */
  setPage: (page: number | ((prev: number) => number)) => void
  /** Page size */
  pageSize: number
  /** Reset all filters and search (keeps tab) */
  resetFilters: () => void
  /** Check if any filters are active */
  hasActiveFilters: boolean
  /** Get query params for API call */
  getQueryParams: () => {
    skip: number
    limit: number
    search?: string
  } & Record<string, string | undefined>
}

// =============================================================================
// HOOK
// =============================================================================

export function useDiscoverFilters<TTab extends string = string>({
  defaultTab,
  defaultPageSize = 12,
  filterKeys = [],
  tabParam = 'tab',
}: UseDiscoverFiltersOptions<TTab>): UseDiscoverFiltersResult<TTab> {
  const [searchParams, setSearchParams] = useSearchParams()

  // Tab state from URL
  const activeTab = (searchParams.get(tabParam) as TTab) || defaultTab

  // Local state
  const [searchQuery, setSearchQueryState] = useState('')
  const [page, setPageState] = useState(0)
  const [filters, setFilters] = useState<Record<string, string>>(() => {
    // Initialize filters from filterKeys
    const initial: Record<string, string> = {}
    for (const key of filterKeys) {
      initial[key] = ''
    }
    return initial
  })

  // Tab change handler (updates URL and resets page)
  const setActiveTab = useCallback(
    (tab: TTab) => {
      setSearchParams({ [tabParam]: tab })
      setPageState(0)
    },
    [setSearchParams, tabParam]
  )

  // Search change handler (resets page)
  const setSearchQuery = useCallback((query: string) => {
    setSearchQueryState(query)
    setPageState(0)
  }, [])

  // Filter change handler (resets page)
  const setFilter = useCallback((key: string, value: string) => {
    setFilters((prev) => ({ ...prev, [key]: value }))
    setPageState(0)
  }, [])

  // Page setter (supports functional updates)
  const setPage = useCallback(
    (pageOrUpdater: number | ((prev: number) => number)) => {
      setPageState(pageOrUpdater)
    },
    []
  )

  // Reset all filters (keeps tab)
  const resetFilters = useCallback(() => {
    setSearchQueryState('')
    setFilters((prev) => {
      const reset: Record<string, string> = {}
      for (const key of Object.keys(prev)) {
        reset[key] = ''
      }
      return reset
    })
    setPageState(0)
  }, [])

  // Check if any filters are active
  const hasActiveFilters = useMemo(() => {
    if (searchQuery.trim()) return true
    for (const value of Object.values(filters)) {
      if (value.trim()) return true
    }
    return false
  }, [searchQuery, filters])

  // Generate query params for API call
  const getQueryParams = useCallback(() => {
    const params: Record<string, string | number | undefined> = {
      skip: page * defaultPageSize,
      limit: defaultPageSize,
    }

    if (searchQuery.trim()) {
      params.search = searchQuery.trim()
    }

    // Add filter values
    for (const [key, value] of Object.entries(filters)) {
      if (value.trim()) {
        params[key] = value.trim()
      }
    }

    return params as {
      skip: number
      limit: number
      search?: string
    } & Record<string, string | undefined>
  }, [page, defaultPageSize, searchQuery, filters])

  return {
    activeTab,
    setActiveTab,
    searchQuery,
    setSearchQuery,
    filters,
    setFilter,
    page,
    setPage,
    pageSize: defaultPageSize,
    resetFilters,
    hasActiveFilters,
    getQueryParams,
  }
}

export default useDiscoverFilters
