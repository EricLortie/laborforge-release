import { useCallback, useMemo, useState } from 'react'


export interface UsePaginationOptions {
  initialPage?: number
  initialPageSize?: number
  pageSizeOptions?: number[]
}

export interface UsePaginationReturn {
  page: number
  pageSize: number
  setPage: (page: number) => void
  setPageSize: (size: number) => void
  pageSizeOptions: number[]
  resetPagination: () => void
}

const DEFAULT_PAGE_SIZE_OPTIONS = [10, 25, 50, 100]

/**
 * Hook for managing pagination state.
 *
 * @example
 * ```tsx
 * const { page, pageSize, setPage, setPageSize, pageSizeOptions } = usePagination({
 *   initialPage: 1,
 *   initialPageSize: 50,
 * })
 *
 * // Fetch data with pagination
 * const { data } = useQuery({
 *   queryKey: ['items', page, pageSize],
 *   queryFn: () => api.get('/items', { params: { page, page_size: pageSize } })
 * })
 *
 * // Render pagination controls
 * <PaginationControls
 *   page={page}
 *   pageSize={pageSize}
 *   totalItems={data?.meta.total_items ?? 0}
 *   totalPages={data?.meta.total_pages ?? 0}
 *   onPageChange={setPage}
 *   onPageSizeChange={setPageSize}
 *   pageSizeOptions={pageSizeOptions}
 * />
 * ```
 */
export function usePagination(options?: UsePaginationOptions): UsePaginationReturn {
  const {
    initialPage = 1,
    initialPageSize = 50,
    pageSizeOptions = DEFAULT_PAGE_SIZE_OPTIONS,
  } = options ?? {}

  const [page, setPageState] = useState(initialPage)
  const [pageSize, setPageSizeState] = useState(initialPageSize)

  // Reset to page 1 when page size changes (common UX pattern)
  const setPageSize = useCallback((newSize: number) => {
    setPageSizeState(newSize)
    setPageState(1)
  }, [])

  const setPage = useCallback((newPage: number) => {
    setPageState(newPage)
  }, [])

  const resetPagination = useCallback(() => {
    setPageState(initialPage)
    setPageSizeState(initialPageSize)
  }, [initialPage, initialPageSize])

  return useMemo(
    () => ({
      page,
      pageSize,
      setPage,
      setPageSize,
      pageSizeOptions,
      resetPagination,
    }),
    [page, pageSize, setPage, setPageSize, pageSizeOptions, resetPagination]
  )
}

export default usePagination
