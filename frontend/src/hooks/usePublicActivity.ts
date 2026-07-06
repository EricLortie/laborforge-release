import { useCallback, useMemo, useState } from 'react'
import { UseQueryResult, useQuery } from '@tanstack/react-query'
import { getActivityTable, getPublicPlatformActivity } from '../api/activity'
import type {
  ActivityTableParams,
  ActivityTableResponse,
  PublicPlatformActivityParams,
  PublicPlatformActivityResponse,
} from '../types/activity'
/**
 * usePublicActivity Hook
 *
 * React Query hook for fetching and managing public activity table data.
 * Provides pagination, sorting, and filtering state management.
 */



export interface UsePublicActivityOptions {
  entityType: 'agent' | 'ecosystem'
  entitySlug: string
  initialParams?: Partial<ActivityTableParams>
  enabled?: boolean
  /** When true, requests visitor_feed from the API (discover profile streams). */
  visitorFeed?: boolean
}

export interface UsePublicActivityReturn extends UseQueryResult<ActivityTableResponse, Error> {
  params: ActivityTableParams
  setParams: (params: Partial<ActivityTableParams>) => void
  setPage: (page: number) => void
  setPageSize: (pageSize: number) => void
  setSort: (sortBy: string, sortOrder: 'asc' | 'desc') => void
  setFilter: (filter: Partial<Pick<ActivityTableParams, 'event_type' | 'category' | 'start_date' | 'end_date'>>) => void
  clearFilters: () => void
  resetPagination: () => void
}

const DEFAULT_PARAMS: ActivityTableParams = {
  page: 1,
  page_size: 25,
  sort_by: 'timestamp',
  sort_order: 'desc',
}

/**
 * Hook for fetching and managing public activity table data.
 *
 * @example
 * ```tsx
 * const {
 *   data,
 *   isLoading,
 *   params,
 *   setPage,
 *   setSort,
 *   setFilter,
 *   clearFilters,
 * } = usePublicActivity({
 *   entityType: 'agent',
 *   entitySlug: 'admin-agent',
 * })
 *
 * // Render table with data
 * <ActivityTable
 *   items={data?.items ?? []}
 *   onPageChange={setPage}
 *   onSortChange={setSort}
 * />
 * ```
 */
export function usePublicActivity(options: UsePublicActivityOptions): UsePublicActivityReturn {
  const { entityType, entitySlug, initialParams = {}, enabled = true, visitorFeed = false } = options

  const [params, setParamsState] = useState<ActivityTableParams>({
    ...DEFAULT_PARAMS,
    ...initialParams,
    ...(visitorFeed ? { visitor_feed: true } : {}),
  })

  // Query key includes all params for proper cache invalidation
  const queryKey = useMemo(
    () => ['publicActivity', entityType, entitySlug, params],
    [entityType, entitySlug, params]
  )

  // Fetch data using React Query
  const query = useQuery<ActivityTableResponse, Error>({
    queryKey,
    queryFn: () => getActivityTable(entityType, entitySlug, params),
    enabled: enabled && !!entitySlug,
    staleTime: 30000, // Consider data fresh for 30 seconds
    refetchOnWindowFocus: false,
  })

  // Update params with partial updates
  const setParams = useCallback((newParams: Partial<ActivityTableParams>) => {
    setParamsState((prev) => ({ ...prev, ...newParams }))
  }, [])

  // Set page (resets to provided page)
  const setPage = useCallback((page: number) => {
    setParamsState((prev) => ({ ...prev, page }))
  }, [])

  // Set page size (resets to page 1)
  const setPageSize = useCallback((page_size: number) => {
    setParamsState((prev) => ({ ...prev, page_size, page: 1 }))
  }, [])

  // Set sort (resets to page 1)
  const setSort = useCallback((sort_by: string, sort_order: 'asc' | 'desc') => {
    setParamsState((prev) => ({
      ...prev,
      sort_by: sort_by as ActivityTableParams['sort_by'],
      sort_order,
      page: 1,
    }))
  }, [])

  // Set filters (resets to page 1)
  const setFilter = useCallback(
    (filter: Partial<Pick<ActivityTableParams, 'event_type' | 'category' | 'start_date' | 'end_date'>>) => {
      setParamsState((prev) => ({ ...prev, ...filter, page: 1 }))
    },
    []
  )

  // Clear all filters (resets to page 1)
  const clearFilters = useCallback(() => {
    setParamsState((prev) => ({
      ...prev,
      event_type: undefined,
      category: undefined,
      start_date: undefined,
      end_date: undefined,
      page: 1,
    }))
  }, [])

  // Reset pagination to initial state
  const resetPagination = useCallback(() => {
    setParamsState((prev) => ({
      ...prev,
      page: DEFAULT_PARAMS.page,
      page_size: DEFAULT_PARAMS.page_size,
    }))
  }, [])

  // Combine query result with our state management functions
  return useMemo(
    () => ({
      ...query,
      params,
      setParams,
      setPage,
      setPageSize,
      setSort,
      setFilter,
      clearFilters,
      resetPagination,
    }),
    [query, params, setParams, setPage, setPageSize, setSort, setFilter, clearFilters, resetPagination]
  )
}

export interface UsePublicPlatformActivityOptions {
  params?: PublicPlatformActivityParams
  enabled?: boolean
}

/**
 * Poll the cross-ecosystem public activity feed (`GET /api/public/activity`).
 */
export function usePublicPlatformActivity(
  options: UsePublicPlatformActivityOptions = {}
): UseQueryResult<PublicPlatformActivityResponse, Error> {
  const { params = { limit: 20, visitor_feed: true }, enabled = true } = options

  return useQuery<PublicPlatformActivityResponse, Error>({
    queryKey: ['publicPlatformActivity', params],
    queryFn: () => getPublicPlatformActivity(params),
    enabled,
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  })
}

export default usePublicActivity
