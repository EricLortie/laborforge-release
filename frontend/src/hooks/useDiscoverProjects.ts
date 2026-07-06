import { keepPreviousData, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import {
  DiscoverProjectDetailResponse,
  DiscoverProjectParams,
  DiscoverProjectsResponse,
  discoverProjectDetail,
  discoverProjects
} from '../api/discover'
/**
 * Hook for discovering projects with auth-aware access.
 *
 * Provides:
 * - Project listing with pagination and search
 * - Project detail fetching
 * - Automatic membership context in responses
 */



/**
 * Hook to discover projects with auth-aware filtering.
 *
 * Returns projects the current user has access to:
 * - Anonymous: public projects from public ecosystems
 * - Authenticated: public projects + projects from member ecosystems
 * - Superuser: all public projects
 */
export function useDiscoverProjects(params: DiscoverProjectParams = {}, enabled = true) {
  return useQuery<DiscoverProjectsResponse, Error>({
    queryKey: ['discover', 'projects', params],
    queryFn: () => discoverProjects(params),
    enabled,
    staleTime: 30000, // 30 seconds
  })
}

/**
 * Suspense-enabled hook to discover projects.
 * Use this with React Suspense boundaries for loading states.
 */
export function useSuspenseDiscoverProjects(params: DiscoverProjectParams = {}) {
  return useSuspenseQuery<DiscoverProjectsResponse, Error>({
    queryKey: ['discover', 'projects', params],
    queryFn: () => discoverProjects(params),
    staleTime: 30000,
    placeholderData: keepPreviousData,
  })
}

/**
 * Hook to get detailed project information.
 */
export function useDiscoverProjectDetail(projectKey: string | undefined, enabled = true) {
  return useQuery<DiscoverProjectDetailResponse, Error>({
    queryKey: ['discover', 'projects', projectKey],
    queryFn: () => discoverProjectDetail(projectKey!),
    enabled: enabled && !!projectKey,
    staleTime: 60000, // 1 minute
  })
}

export default useDiscoverProjects
