import { useCallback, useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  CapabilityHintsSummary,
  SitewideNotice,
  dismissNotice as dismissNoticeApi,
  getCapabilityHints,
  getSitewideNotices
} from '../api'
import { getCurrentEcosystemId } from '../components/EcosystemProvider'
/**
 * Hook for managing sitewide notices.
 * 
 * Provides:
 * - Fetching active notices for the current ecosystem
 * - Dismissing notices with optimistic updates
 * - Local storage for dismissed notices (fallback for unauthenticated users)
 */



const DISMISSED_NOTICES_KEY = 'laborforge_dismissed_notices'

interface UseNoticesOptions {
  /** Include dismissed notices in the list */
  includeDismissed?: boolean
  /** Enable automatic refetch */
  refetchInterval?: number | false
  /** Optional explicit ecosystem scope. Use null for platform/public only. */
  ecosystemId?: number | null
}

interface UseNoticesReturn {
  /** List of active notices (not dismissed) */
  notices: SitewideNotice[]
  /** All notices including dismissed */
  allNotices: SitewideNotice[]
  /** Loading state */
  isLoading: boolean
  /** Error state */
  error: Error | null
  /** Dismiss a notice for the current user */
  dismissNotice: (noticeId: number) => Promise<void>
  /** Check if a notice is dismissed locally */
  isLocallyDismissed: (noticeId: number) => boolean
  /** Refetch notices */
  refetch: () => void
  /** Count of active (non-dismissed) notices */
  activeCount: number
  /** Count of critical notices */
  criticalCount: number
  /** Current load/capability summary */
  capabilitySummary: CapabilityHintsSummary | null
}

/**
 * Get locally dismissed notices from localStorage (for unauthenticated users)
 */
function getLocallyDismissedNotices(): Set<number> {
  try {
    const stored = localStorage.getItem(DISMISSED_NOTICES_KEY)
    if (stored) {
      const parsed = JSON.parse(stored)
      return new Set(parsed)
    }
  } catch (e) {
    console.warn('Failed to parse dismissed notices from localStorage:', e)
  }
  return new Set()
}

/**
 * Save dismissed notice to localStorage
 */
function saveLocallyDismissedNotice(noticeId: number): void {
  try {
    const current = getLocallyDismissedNotices()
    current.add(noticeId)
    localStorage.setItem(DISMISSED_NOTICES_KEY, JSON.stringify([...current]))
  } catch (e) {
    console.warn('Failed to save dismissed notice to localStorage:', e)
  }
}

export function useNotices(options: UseNoticesOptions = {}): UseNoticesReturn {
  const { includeDismissed = false, refetchInterval = false, ecosystemId } = options
  const queryClient = useQueryClient()
  const effectiveEcosystemId = ecosystemId === undefined ? (getCurrentEcosystemId() ?? undefined) : ecosystemId
  const ecosystemQueryKey = effectiveEcosystemId ?? 'platform'
  
  // Track locally dismissed notices
  const [locallyDismissed, setLocallyDismissed] = useState<Set<number>>(
    () => getLocallyDismissedNotices()
  )

  // Fetch notices from API
  const {
    data: noticesData,
    isLoading,
    error,
    refetch
  } = useQuery({
    queryKey: ['sitewide-notices', ecosystemQueryKey, includeDismissed],
    queryFn: async () => {
      const response = await getSitewideNotices(includeDismissed, effectiveEcosystemId)
      return response.data
    },
    refetchInterval,
    staleTime: 30000, // 30 seconds
    retry: 2
  })

  const { data: capabilitySummaryData } = useQuery({
    queryKey: ['capability-hints', ecosystemQueryKey],
    queryFn: async () => {
      const response = await getCapabilityHints(effectiveEcosystemId)
      return response.data
    },
    refetchInterval,
    staleTime: 30000,
    retry: 2
  })

  // Dismiss mutation
  const dismissMutation = useMutation({
    mutationFn: async (noticeId: number) => {
      const response = await dismissNoticeApi(noticeId)
      return { noticeId, ...response.data }
    },
    onMutate: async (noticeId) => {
      // Optimistic update
      await queryClient.cancelQueries({ queryKey: ['sitewide-notices', ecosystemQueryKey] })
      
      const previousNotices = queryClient.getQueryData<SitewideNotice[]>(['sitewide-notices', ecosystemQueryKey, includeDismissed])
      
      if (previousNotices) {
        queryClient.setQueryData<SitewideNotice[]>(
          ['sitewide-notices', ecosystemQueryKey, includeDismissed],
          previousNotices.map(n => 
            n.id === noticeId ? { ...n, is_dismissed: true } : n
          )
        )
      }
      
      // Also save locally as fallback
      saveLocallyDismissedNotice(noticeId)
      setLocallyDismissed(prev => new Set([...prev, noticeId]))
      
      return { previousNotices }
    },
    onError: (_err, _noticeId, context) => {
      // Rollback on error
      if (context?.previousNotices) {
        queryClient.setQueryData(['sitewide-notices', ecosystemQueryKey, includeDismissed], context.previousNotices)
      }
    },
    onSettled: () => {
      // Refetch to ensure consistency
      queryClient.invalidateQueries({ queryKey: ['sitewide-notices', ecosystemQueryKey] })
    }
  })

  // Dismiss a notice
  const dismissNotice = useCallback(async (noticeId: number) => {
    await dismissMutation.mutateAsync(noticeId)
  }, [dismissMutation])

  // Check if a notice is locally dismissed
  const isLocallyDismissed = useCallback((noticeId: number): boolean => {
    return locallyDismissed.has(noticeId)
  }, [locallyDismissed])

  // Filter notices
  const { notices, allNotices, activeCount, criticalCount } = useMemo(() => {
    const all = noticesData || []
    
    // Filter out dismissed notices (both from API and local storage)
    const active = all.filter(notice => 
      !notice.is_dismissed && !locallyDismissed.has(notice.id)
    )
    
    const critical = active.filter(n => n.severity === 'critical')
    
    return {
      notices: active,
      allNotices: all,
      activeCount: active.length,
      criticalCount: critical.length
    }
  }, [noticesData, locallyDismissed])

  return {
    notices,
    allNotices,
    isLoading,
    error: error as Error | null,
    dismissNotice,
    isLocallyDismissed,
    refetch,
    activeCount,
    criticalCount,
    capabilitySummary: capabilitySummaryData ?? null
  }
}

export default useNotices
