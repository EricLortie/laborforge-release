import { keepPreviousData, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import {
  DiscoverEcosystemSkillsResponse,
  DiscoverSkillDetailResponse,
  DiscoverSkillParams,
  DiscoverSkillsResponse,
  discoverEcosystemSkills,
  discoverSkillDetail,
  discoverSkills
} from '../api/discover'
/**
 * Hook for discovering skills with auth-aware access.
 *
 * Provides:
 * - Skill listing with pagination and filters
 * - Skill detail fetching
 * - Ecosystem-scoped skill listing
 * - Automatic membership context in responses
 */



/**
 * Hook to discover skills with auth-aware filtering.
 *
 * Returns skills the current user has access to:
 * - Anonymous: public/system skills only
 * - Authenticated: public/system + ecosystem-scoped skills from member ecosystems
 * - Superuser: all published skills
 */
export function useDiscoverSkills(params: DiscoverSkillParams = {}, enabled = true) {
  return useQuery<DiscoverSkillsResponse, Error>({
    queryKey: ['discover', 'skills', params],
    queryFn: () => discoverSkills(params),
    enabled,
    staleTime: 30000, // 30 seconds
  })
}

/**
 * Suspense-enabled hook to discover skills.
 * Use this with React Suspense boundaries for loading states.
 */
export function useSuspenseDiscoverSkills(params: DiscoverSkillParams = {}) {
  return useSuspenseQuery<DiscoverSkillsResponse, Error>({
    queryKey: ['discover', 'skills', params],
    queryFn: () => discoverSkills(params),
    staleTime: 30000,
    placeholderData: keepPreviousData,
  })
}

/**
 * Hook to get detailed skill information.
 */
export function useDiscoverSkillDetail(skillSlug: string | undefined, enabled = true) {
  return useQuery<DiscoverSkillDetailResponse, Error>({
    queryKey: ['discover', 'skills', skillSlug],
    queryFn: () => discoverSkillDetail(skillSlug!),
    enabled: enabled && !!skillSlug,
    staleTime: 60000, // 1 minute
  })
}

/**
 * Hook to get skills available in a specific ecosystem.
 */
export function useDiscoverEcosystemSkills(
  ecosystemSlug: string | undefined,
  params: { skip?: number; limit?: number; search?: string; category?: string } = {},
  enabled = true
) {
  return useQuery<DiscoverEcosystemSkillsResponse, Error>({
    queryKey: ['discover', 'ecosystems', ecosystemSlug, 'skills', params],
    queryFn: () => discoverEcosystemSkills(ecosystemSlug!, params),
    enabled: enabled && !!ecosystemSlug,
    staleTime: 30000,
  })
}

export default useDiscoverSkills
