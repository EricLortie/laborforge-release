import { useQuery } from '@tanstack/react-query'
import { checkNeedsSetup, getSetupStatus } from '../api/setup'
import type { NeedsSetupResponse, PlatformSetupStatus } from '../types/setup'
/**
 * Hook for checking platform setup status.
 *
 * Used by LandingPage to determine if setup wizard should be shown.
 */



interface UseSetupStatusOptions {
  /** Use full status check instead of lightweight check */
  full?: boolean
  /** Enable/disable the query */
  enabled?: boolean
}

interface UseSetupStatusReturn {
  /** Whether the platform needs setup */
  needsSetup: boolean
  /** Current platform state */
  state: string | null
  /** Full status details (only if full=true) */
  status: PlatformSetupStatus | null
  /** Loading state */
  isLoading: boolean
  /** Error state */
  error: Error | null
  /** Refetch status */
  refetch: () => void
}

/**
 * Check if the platform needs setup.
 *
 * @param options.full - If true, fetches full status with all checks
 * @param options.enabled - If false, disables the query
 */
export function useSetupStatus(options: UseSetupStatusOptions = {}): UseSetupStatusReturn {
  const { full = false, enabled = true } = options

  // Lightweight check
  const needsSetupQuery = useQuery({
    queryKey: ['setup', 'needs-setup'],
    queryFn: checkNeedsSetup,
    enabled: enabled && !full,
    staleTime: 30000, // 30 seconds
    retry: 1,
  })

  // Full status check
  const fullStatusQuery = useQuery({
    queryKey: ['setup', 'status'],
    queryFn: getSetupStatus,
    enabled: enabled && full,
    staleTime: 30000,
    retry: 1,
  })

  const activeQuery = full ? fullStatusQuery : needsSetupQuery

  return {
    needsSetup: full
      ? (fullStatusQuery.data?.needs_setup ?? false)
      : (needsSetupQuery.data?.needs_setup ?? false),
    state: full
      ? (fullStatusQuery.data?.state ?? null)
      : (needsSetupQuery.data?.state ?? null),
    status: full ? (fullStatusQuery.data ?? null) : null,
    isLoading: activeQuery.isLoading,
    error: activeQuery.error as Error | null,
    refetch: () => activeQuery.refetch(),
  }
}

export default useSetupStatus
