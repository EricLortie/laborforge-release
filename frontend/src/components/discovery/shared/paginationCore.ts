/**
 * Pure pagination math — the kernel shared by every pagination surface
 * (URL-synced or local). No React. Mirrors the `dateRangePresets.ts` kernel:
 * deterministic and unit-tested, so the page↔skip translation lives in exactly
 * one place instead of being re-derived inline per hook/page (it has already
 * drifted across `useDiscoverEcosystems`, `DiscoverPage`, etc.).
 *
 * Pages are **0-indexed**, matching `GamePaginationControls` and
 * `useDiscoverUrlState`. Endpoints are offset-based (`skip`/`limit`).
 */

/** Offset (`skip`) for a 0-indexed page. */
export function pageToSkip(page: number, pageSize: number): number {
  if (pageSize <= 0) return 0
  return Math.max(0, page) * pageSize
}

/** 0-indexed page containing a given offset. */
export function skipToPage(skip: number, pageSize: number): number {
  if (pageSize <= 0) return 0
  return Math.floor(Math.max(0, skip) / pageSize)
}

/** Total pages for a result count; 0 when there are no items. */
export function totalPagesOf(total: number, pageSize: number): number {
  if (pageSize <= 0 || total <= 0) return 0
  return Math.ceil(total / pageSize)
}

/** Clamp a page into `[0, totalPages - 1]`; 0 when there are no pages. */
export function clampPage(page: number, totalPages: number): number {
  if (totalPages <= 0) return 0
  return Math.min(Math.max(0, page), totalPages - 1)
}

/**
 * Derive `{ total, totalPages }` from a list response (or `undefined` while
 * loading). Replaces the inline `Math.ceil(total / pageSize)` scattered across
 * pages.
 */
export function paginationFrom(
  res: { total?: number } | undefined,
  pageSize: number,
): { total: number; totalPages: number } {
  const total = res?.total ?? 0
  return { total, totalPages: totalPagesOf(total, pageSize) }
}
