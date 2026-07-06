import { keepPreviousData, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import {
  DiscoverWorkflowDetailResponse,
  DiscoverWorkflowParams,
  DiscoverWorkflowsResponse,
  discoverWorkflowDetail,
  discoverWorkflows
} from '../api/discover'
/**
 * Hook for discovering workflows with auth-aware access.
 *
 * Provides:
 * - Workflow listing with pagination and filters
 * - Workflow detail fetching
 * - Automatic membership context in responses
 */



/**
 * Hook to discover workflows with auth-aware filtering.
 *
 * Returns workflows the current user has access to:
 * - Anonymous: public workflows only
 * - Authenticated: public + workflows from member ecosystems
 * - Superuser: all active workflows
 */
export function useDiscoverWorkflows(params: DiscoverWorkflowParams = {}, enabled = true) {
  return useQuery<DiscoverWorkflowsResponse, Error>({
    queryKey: ['discover', 'workflows', params],
    queryFn: () => discoverWorkflows(params),
    enabled,
    staleTime: 30000, // 30 seconds
  })
}

/**
 * Suspense-enabled hook to discover workflows.
 * Use this with React Suspense boundaries for loading states.
 */
export function useSuspenseDiscoverWorkflows(params: DiscoverWorkflowParams = {}) {
  return useSuspenseQuery<DiscoverWorkflowsResponse, Error>({
    queryKey: ['discover', 'workflows', params],
    queryFn: () => discoverWorkflows(params),
    staleTime: 30000,
    placeholderData: keepPreviousData,
  })
}

/**
 * Hook to get detailed workflow information.
 */
export function useDiscoverWorkflowDetail(workflowSlug: string | undefined, enabled = true) {
  return useQuery<DiscoverWorkflowDetailResponse, Error>({
    queryKey: ['discover', 'workflows', workflowSlug],
    queryFn: () => discoverWorkflowDetail(workflowSlug!),
    enabled: enabled && !!workflowSlug,
    staleTime: 60000, // 1 minute
  })
}

export default useDiscoverWorkflows
