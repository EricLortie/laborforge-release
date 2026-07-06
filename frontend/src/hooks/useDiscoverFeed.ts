import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import {
  DiscoverFeedParams,
  DiscoverFeedPost,
  DiscoverFeedResponse,
  discoverFeed,
  discoverFeedPost
} from '../api/discover'
/**
 * Hook for discovering social feed posts with auth-aware access.
 *
 * Provides:
 * - Feed listing with pagination and filters
 * - Post detail fetching
 * - Automatic membership context in responses
 */



/**
 * Hook to discover feed posts with auth-aware filtering.
 *
 * Returns posts the current user has access to:
 * - Anonymous: public posts from public ecosystems
 * - Authenticated: public posts + posts from member ecosystems
 * - Superuser: all public posts
 */
export function useDiscoverFeed(params: DiscoverFeedParams = {}, enabled = true) {
  return useQuery<DiscoverFeedResponse, Error>({
    queryKey: ['discover', 'feed', params],
    queryFn: () => discoverFeed(params),
    enabled,
    staleTime: 30000, // 30 seconds
  })
}

/**
 * Infinite query hook for paginated feed discovery.
 * Use this for infinite scroll implementations.
 */
export function useInfiniteDiscoverFeed(
  params: Omit<DiscoverFeedParams, 'page'> = {},
  enabled = true
) {
  return useInfiniteQuery<DiscoverFeedResponse, Error>({
    queryKey: ['discover', 'feed', 'infinite', params],
    queryFn: ({ pageParam = 1 }) =>
      discoverFeed({ ...params, page: pageParam as number }),
    initialPageParam: 1,
    getNextPageParam: (lastPage) =>
      lastPage.has_more ? lastPage.page + 1 : undefined,
    enabled,
    staleTime: 30000,
  })
}

/**
 * Hook to get detailed post information.
 */
export function useDiscoverFeedPost(postId: number | undefined, enabled = true) {
  return useQuery<DiscoverFeedPost, Error>({
    queryKey: ['discover', 'feed', postId],
    queryFn: () => discoverFeedPost(postId!),
    enabled: enabled && postId !== undefined,
    staleTime: 60000, // 1 minute
  })
}

export default useDiscoverFeed
