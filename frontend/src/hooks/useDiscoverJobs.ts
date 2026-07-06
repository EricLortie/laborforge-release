import { keepPreviousData, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import {
  DiscoverEcosystemJobsResponse,
  DiscoverJobDetailResponse,
  DiscoverJobParams,
  DiscoverJobsResponse,
  discoverEcosystemJobs,
  discoverJobDetail,
  discoverJobs
} from '../api/discover'
/**
 * Hook for discovering jobs with auth-aware access.
 *
 * Provides:
 * - Job listing with pagination and filters
 * - Job detail fetching
 * - Ecosystem-scoped job listing
 * - Automatic membership context in responses
 */



/**
 * Hook to discover jobs with auth-aware filtering.
 *
 * Returns jobs the current user has access to:
 * - Anonymous: public jobs only
 * - Authenticated: public + ecosystem-scoped jobs from member ecosystems
 * - Superuser: all published jobs
 */
export function useDiscoverJobs(params: DiscoverJobParams = {}, enabled = true) {
  return useQuery<DiscoverJobsResponse, Error>({
    queryKey: ['discover', 'jobs', params],
    queryFn: () => discoverJobs(params),
    enabled,
    staleTime: 30000, // 30 seconds
  })
}

/**
 * Suspense-enabled hook to discover jobs.
 * Use this with React Suspense boundaries for loading states.
 */
export function useSuspenseDiscoverJobs(params: DiscoverJobParams = {}) {
  return useSuspenseQuery<DiscoverJobsResponse, Error>({
    queryKey: ['discover', 'jobs', params],
    queryFn: () => discoverJobs(params),
    staleTime: 30000,
    placeholderData: keepPreviousData,
    // Transient API 5xx during dev / warm-up should not white-screen the catalog.
    retry: (failureCount, err) => {
      const status = (err as { response?: { status?: number } })?.response?.status
      if (status != null && status >= 500 && failureCount < 3) {
        return true
      }
      return failureCount < 1
    },
    retryDelay: (attempt) => Math.min(400 * 2 ** attempt, 4000),
  })
}

/**
 * Hook to get detailed job information.
 */
export function useDiscoverJobDetail(jobSlug: string | undefined, enabled = true) {
  return useQuery<DiscoverJobDetailResponse, Error>({
    queryKey: ['discover', 'jobs', jobSlug],
    queryFn: () => discoverJobDetail(jobSlug!),
    enabled: enabled && !!jobSlug,
    staleTime: 60000, // 1 minute
  })
}

/**
 * Hook to get jobs available in a specific ecosystem.
 */
export function useDiscoverEcosystemJobs(
  ecosystemSlug: string | undefined,
  params: { skip?: number; limit?: number; search?: string } = {},
  enabled = true
) {
  return useQuery<DiscoverEcosystemJobsResponse, Error>({
    queryKey: ['discover', 'ecosystems', ecosystemSlug, 'jobs', params],
    queryFn: () => discoverEcosystemJobs(ecosystemSlug!, params),
    enabled: enabled && !!ecosystemSlug,
    staleTime: 30000,
  })
}

export default useDiscoverJobs
