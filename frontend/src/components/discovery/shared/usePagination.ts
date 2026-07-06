import { useCallback, useMemo, useState } from 'react'

import { useDiscoverUrlState } from '../../discover/useDiscoverUrlState'
import { pageToSkip } from './paginationCore'

/**
 * Reusable pagination hook — the React layer over {@link ./paginationCore}.
 *
 * One storage-agnostic core ({@link usePaginationCore}) owns the page→skip
 * derivation; two thin wrappers inject *where the page integer lives*:
 *  - {@link useUrlPagination}   — URL-synced (discover pages), via {@link useDiscoverUrlState}
 *  - {@link useLocalPagination} — component state (content tabs, modals)
 *
 * The hook is intentionally **page-state only**: it produces `skip`/`limit` from
 * the page *without* needing `total`, so it can be called before the data query
 * (which needs `skip`) without a use-before-declaration cycle on the response.
 * The consumer derives `totalPages` from the response with the pure
 * `totalPagesOf` / `paginationFrom` helpers and passes it to
 * `GamePaginationControls`.
 *
 * Filter/sort/search changes should call `reset()` (→ page 0). That, plus
 * `GamePaginationControls`' `hideOnSinglePage`, covers the "results shrank"
 * case; `clampPage` is exported from the kernel for surfaces that want an
 * explicit clamp.
 */

export interface PaginationStorage {
  /** Current 0-indexed page. */
  page: number
  /** Persist a new 0-indexed page (URL param or component state). */
  setPage: (page: number) => void
}

export interface UsePaginationResult {
  /** 0-indexed page. */
  page: number
  /** Offset for the API request (`page * pageSize`). */
  skip: number
  /** Page size for the API request. */
  limit: number
  /** Set the page (floored at 0). */
  setPage: (page: number) => void
  /** Jump to the first page — call from filter/sort/search changes. */
  reset: () => void
  /** Alias of `setPage`, for `GamePaginationControls.onPageChange`. */
  onPageChange: (page: number) => void
}

export function usePaginationCore({
  pageSize,
  storage,
}: {
  pageSize: number
  storage: PaginationStorage
}): UsePaginationResult {
  const page = Math.max(0, storage.page)
  const write = storage.setPage
  const setPage = useCallback((next: number) => write(Math.max(0, next)), [write])
  const reset = useCallback(() => write(0), [write])
  return { page, skip: pageToSkip(page, pageSize), limit: pageSize, setPage, reset, onPageChange: setPage }
}

/** URL-synced pagination (discover pages). Page lives in a `?page=` param. */
export function useUrlPagination(opts: { pageSize: number; pageKey?: string }): UsePaginationResult {
  const { page, setPage } = useDiscoverUrlState({ pageKey: opts.pageKey })
  const storage = useMemo<PaginationStorage>(() => ({ page, setPage }), [page, setPage])
  return usePaginationCore({ pageSize: opts.pageSize, storage })
}

/** Local-state pagination (content tabs, modals). Page lives in component state. */
export function useLocalPagination(opts: { pageSize: number; initialPage?: number }): UsePaginationResult {
  const [page, setPage] = useState(opts.initialPage ?? 0)
  const storage = useMemo<PaginationStorage>(() => ({ page, setPage }), [page])
  return usePaginationCore({ pageSize: opts.pageSize, storage })
}
