import { useQuery } from '@tanstack/react-query'
import {
  DiscoverCollectionDetail,
  DiscoverCollectionsParams,
  DiscoverCollectionsResponse,
  discoverEcosystemCollectionDetail,
  discoverEcosystemCollections,
} from '../api/discover'

/**
 * Hooks for content collections (Studio layer) — editorial groupings of Content
 * items into issues, series, anthologies, or curated sets. Served under
 * /api/public/ecosystems/{slug}/collections.
 */

/**
 * List published collections for an ecosystem.
 */
export function useDiscoverEcosystemCollections(
  ecosystemSlug: string | undefined,
  params: DiscoverCollectionsParams = {},
  enabled = true,
) {
  return useQuery<DiscoverCollectionsResponse, Error>({
    queryKey: ['discover', 'collections', ecosystemSlug, params],
    queryFn: () => discoverEcosystemCollections(ecosystemSlug!, params),
    enabled: enabled && Boolean(ecosystemSlug),
    staleTime: 60000, // 1 minute
  })
}

/**
 * Get a single collection detail with its items.
 */
export function useDiscoverEcosystemCollectionDetail(
  ecosystemSlug: string | undefined,
  collectionSlug: string | undefined,
  params: { skip?: number; limit?: number } = {},
  enabled = true,
) {
  return useQuery<DiscoverCollectionDetail, Error>({
    queryKey: ['discover', 'collection', ecosystemSlug, collectionSlug, params],
    queryFn: () => discoverEcosystemCollectionDetail(ecosystemSlug!, collectionSlug!, params),
    enabled: enabled && Boolean(ecosystemSlug) && Boolean(collectionSlug),
    staleTime: 60000, // 1 minute
  })
}

export default useDiscoverEcosystemCollections
