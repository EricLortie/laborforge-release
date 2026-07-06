/**
 * Canonical paginated-list response shape for offset-based endpoints
 * (`skip`/`limit` → `{ total, skip, limit, results }`). This is the de-facto
 * backend standard across the discover/public APIs, so domain response types
 * should **alias or extend** this rather than re-declaring the four fields:
 *
 * @example
 *   export type DiscoverEcosystemsResponse = PaginatedResult<DiscoverEcosystem>
 *   export type DiscoverEcosystemContentResponse =
 *     PaginatedResult<DiscoverContentItem> & { ecosystem_slug: string }
 */
export interface PaginatedResult<T> {
  total: number
  skip: number
  limit: number
  results: T[]
}
