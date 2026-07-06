import { useQuery } from '@tanstack/react-query'
import {
  DiscoverContentCategoriesResponse,
  DiscoverContentDetailResponse,
  DiscoverContentParams,
  DiscoverContentResponse,
  discoverContent,
  discoverContentCategories,
  discoverContentDetail
} from '../api/discover'
/**
 * Hook for discovering content with auth-aware access.
 *
 * Provides:
 * - Content listing with pagination and filters
 * - Content categories fetching
 * - Automatic membership context in responses
 */



/**
 * Hook to discover content with auth-aware filtering.
 *
 * Returns content the current user has access to:
 * - Anonymous: public content only
 * - Authenticated: public + content from member ecosystems
 * - Superuser: all content
 */
export function useDiscoverContent(params: DiscoverContentParams = {}, enabled = true) {
  return useQuery<DiscoverContentResponse, Error>({
    queryKey: ['discover', 'content', params],
    queryFn: () => discoverContent(params),
    enabled,
    staleTime: 30000, // 30 seconds
  })
}

/**
 * Hook to get detailed content information.
 */
export function useDiscoverContentDetail(contentId: number | undefined, enabled = true) {
  return useQuery<DiscoverContentDetailResponse, Error>({
    queryKey: ['discover', 'content', contentId],
    queryFn: () => discoverContentDetail(contentId!),
    enabled: enabled && contentId !== undefined,
    staleTime: 60000, // 1 minute
  })
}

/**
 * Hook to get content categories for filtering.
 */
export function useDiscoverContentCategories(enabled = true) {
  return useQuery<DiscoverContentCategoriesResponse, Error>({
    queryKey: ['discover', 'content', 'categories'],
    queryFn: () => discoverContentCategories(),
    enabled,
    staleTime: 300000, // 5 minutes - categories change infrequently
  })
}

export default useDiscoverContent
