import { useCallback, useMemo, useState } from 'react'
import { UseQueryResult, keepPreviousData, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import {
  DiscoverEcosystem,
  DiscoverEcosystemAgentsResponse,
  DiscoverEcosystemContentResponse,
  DiscoverEcosystemDetailResponse,
  DiscoverEcosystemParams,
  DiscoverEcosystemsResponse,
  discoverEcosystemAgents,
  discoverEcosystemContent,
  discoverEcosystemDetail,
  discoverEcosystems
} from '../api/discover'
import { useSession } from '../components/SessionManager'
/**
 * useDiscoverEcosystems Hook
 *
 * React Query hook for auth-aware ecosystem discovery.
 * Uses the /api/discover/* endpoints that return content based on
 * the user's actual permissions, with membership indicators.
 *
 * Features:
 * - Automatic auth detection (uses discover API when authenticated)
 * - Membership context in responses (viewer_membership, is_member)
 * - Pagination, sorting, and filtering
 * - Seamless fallback to public API for anonymous users
 */



// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface UseDiscoverEcosystemsOptions {
  /** Initial pagination skip */
  initialSkip?: number
  /** Items per page */
  pageSize?: number
  /** Initial sort order */
  initialSortBy?: 'recent' | 'popular' | 'alphabetical' | 'featured'
  /** Initial category filter */
  initialCategory?: string
  /** Initial search query */
  initialSearch?: string
  /** Initial member_only filter */
  initialMemberOnly?: boolean
  /** Enable/disable the query */
  enabled?: boolean
}

export interface UseDiscoverEcosystemsReturn extends UseQueryResult<DiscoverEcosystemsResponse, Error> {
  params: DiscoverEcosystemParams
  setSearch: (search: string) => void
  setCategory: (category: string) => void
  setSortBy: (sortBy: 'recent' | 'popular' | 'alphabetical' | 'featured') => void
  setPage: (page: number) => void
  setMemberOnly: (memberOnly: boolean) => void
  toggleMemberOnly: () => void
  resetFilters: () => void
  /** Current page (0-indexed) */
  page: number
  /** Total pages */
  totalPages: number
  /** Whether user is authenticated (membership info available) */
  isAuthenticated: boolean
  /** Whether member_only filter is active */
  memberOnly: boolean
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

/**
 * Hook for auth-aware ecosystem discovery.
 *
 * @example
 * ```tsx
 * const {
 *   data,
 *   isLoading,
 *   setSearch,
 *   setSortBy,
 *   page,
 *   setPage,
 *   totalPages,
 *   isAuthenticated,
 * } = useDiscoverEcosystems({ pageSize: 12 })
 *
 * // Access ecosystems with membership context
 * data?.results.map(ecosystem => (
 *   <EcosystemCard
 *     key={ecosystem.id}
 *     ecosystem={ecosystem}
 *     isMember={ecosystem.is_member}
 *     membershipRole={ecosystem.viewer_membership}
 *   />
 * ))
 * ```
 */
export function useDiscoverEcosystems(
  options: UseDiscoverEcosystemsOptions = {}
): UseDiscoverEcosystemsReturn {
  const {
    initialSkip = 0,
    pageSize = 20,
    initialSortBy = 'featured',
    initialCategory = '',
    initialSearch = '',
    initialMemberOnly = false,
    enabled = true,
  } = options

  const { isAuthenticated } = useSession()

  // Local state for filters
  const [params, setParams] = useState<DiscoverEcosystemParams>({
    skip: initialSkip,
    limit: pageSize,
    sort_by: initialSortBy,
    category: initialCategory,
    search: initialSearch,
    member_only: initialMemberOnly,
  })

  // Compute current page from skip
  const page = Math.floor((params.skip || 0) / pageSize)

  // Query key includes auth state for proper cache separation
  const queryKey = useMemo(
    () => ['discover', 'ecosystems', params, isAuthenticated],
    [params, isAuthenticated]
  )

  // Fetch ecosystems
  const query = useQuery<DiscoverEcosystemsResponse, Error>({
    queryKey,
    queryFn: () => discoverEcosystems(params),
    enabled,
    staleTime: 30000, // Consider fresh for 30s
    placeholderData: keepPreviousData,
  })

  // Compute total pages
  const totalPages = useMemo(() => {
    if (!query.data) return 0
    return Math.ceil(query.data.total / pageSize)
  }, [query.data, pageSize])

  // Filter setters
  const setSearch = useCallback((search: string) => {
    setParams((prev) => ({ ...prev, search, skip: 0 }))
  }, [])

  const setCategory = useCallback((category: string) => {
    setParams((prev) => ({ ...prev, category, skip: 0 }))
  }, [])

  const setSortBy = useCallback(
    (sort_by: 'recent' | 'popular' | 'alphabetical' | 'featured') => {
      setParams((prev) => ({ ...prev, sort_by, skip: 0 }))
    },
    []
  )

  const setPage = useCallback(
    (newPage: number) => {
      setParams((prev) => ({ ...prev, skip: newPage * pageSize }))
    },
    [pageSize]
  )

  const setMemberOnly = useCallback((member_only: boolean) => {
    setParams((prev) => ({ ...prev, member_only, skip: 0 }))
  }, [])

  const toggleMemberOnly = useCallback(() => {
    setParams((prev) => ({ ...prev, member_only: !prev.member_only, skip: 0 }))
  }, [])

  const resetFilters = useCallback(() => {
    setParams({
      skip: 0,
      limit: pageSize,
      sort_by: initialSortBy,
      category: '',
      search: '',
      member_only: false,
    })
  }, [pageSize, initialSortBy])

  // Computed member_only state
  const memberOnly = params.member_only || false

  return useMemo(
    () => ({
      ...query,
      params,
      setSearch,
      setCategory,
      setSortBy,
      setPage,
      setMemberOnly,
      toggleMemberOnly,
      resetFilters,
      page,
      totalPages,
      isAuthenticated,
      memberOnly,
    }),
    [
      query,
      params,
      setSearch,
      setCategory,
      setSortBy,
      setPage,
      setMemberOnly,
      toggleMemberOnly,
      resetFilters,
      page,
      totalPages,
      isAuthenticated,
      memberOnly,
    ]
  )
}

// ---------------------------------------------------------------------------
// Detail Hooks
// ---------------------------------------------------------------------------

export interface UseDiscoverEcosystemDetailOptions {
  ecosystemSlug: string
  enabled?: boolean
}

/**
 * Hook for fetching ecosystem detail with membership context.
 */
export function useDiscoverEcosystemDetail(
  options: UseDiscoverEcosystemDetailOptions
): UseQueryResult<DiscoverEcosystemDetailResponse, Error> {
  const { ecosystemSlug, enabled = true } = options
  const { isAuthenticated } = useSession()

  return useQuery({
    queryKey: ['discover', 'ecosystem', ecosystemSlug, isAuthenticated],
    queryFn: () => discoverEcosystemDetail(ecosystemSlug),
    enabled: enabled && !!ecosystemSlug,
    staleTime: 30000,
  })
}

/**
 * Hook for fetching ecosystem agents with membership context.
 */
export function useDiscoverEcosystemAgents(options: {
  ecosystemSlug: string
  skip?: number
  limit?: number
  search?: string
  enabled?: boolean
}): UseQueryResult<DiscoverEcosystemAgentsResponse, Error> {
  const { ecosystemSlug, skip = 0, limit = 20, search, enabled = true } = options
  const { isAuthenticated } = useSession()

  return useQuery({
    queryKey: ['discover', 'ecosystem', ecosystemSlug, 'agents', { skip, limit, search }, isAuthenticated],
    queryFn: () => discoverEcosystemAgents(ecosystemSlug, { skip, limit, search }),
    enabled: enabled && !!ecosystemSlug,
    staleTime: 30000,
    placeholderData: keepPreviousData,
  })
}

/**
 * Hook for fetching ecosystem content with membership context.
 */
export function useDiscoverEcosystemContent(options: {
  ecosystemSlug: string
  skip?: number
  limit?: number
  content_type?: string
  search?: string
  enabled?: boolean
}): UseQueryResult<DiscoverEcosystemContentResponse, Error> {
  const { ecosystemSlug, skip = 0, limit = 20, content_type, search, enabled = true } = options
  const { isAuthenticated } = useSession()

  return useQuery({
    queryKey: [
      'discover',
      'ecosystem',
      ecosystemSlug,
      'content',
      { skip, limit, content_type, search },
      isAuthenticated,
    ],
    queryFn: () => discoverEcosystemContent(ecosystemSlug, { skip, limit, content_type, search }),
    enabled: enabled && !!ecosystemSlug,
    staleTime: 30000,
    placeholderData: keepPreviousData,
  })
}

export default useDiscoverEcosystems
