import { useQuery, type UseQueryResult } from '@tanstack/react-query'

import { sendHeartbeat } from '../api/presence'
import { useOptionalEcosystem } from '../components/EcosystemProvider'
import { useSession } from '../components/SessionManager'
import type { HumanPresence } from '../types/presence'

const HEARTBEAT_INTERVAL_MS = 60_000

export interface UseOwnPresenceOptions {
  /**
   * When true, this observer *drives* the heartbeat: it re-POSTs on an interval
   * (and on window focus) to keep the user's session "online". Mount exactly one
   * driver in the authenticated shell; read everywhere else. Reads share the same
   * React Query cache key, so they don't fire extra POSTs within the stale window.
   */
  heartbeat?: boolean
}

/**
 * The current user's own presence, sourced from POST /api/presence/heartbeat
 * (which both touches the session and returns the live state). Disabled unless
 * authenticated AND inside an ecosystem context. A 403 (not a member of the
 * current ecosystem) is left as a silent query error — callers just render no
 * dot — and `retry: false` keeps a non-member from re-poking the endpoint.
 */
export function useOwnPresence({ heartbeat = false }: UseOwnPresenceOptions = {}): UseQueryResult<HumanPresence> {
  const { isAuthenticated } = useSession()
  const ecosystemId = useOptionalEcosystem()?.id
  const enabled = isAuthenticated && Boolean(ecosystemId)

  return useQuery({
    queryKey: ['presence', 'me', ecosystemId ?? null],
    queryFn: sendHeartbeat,
    enabled,
    refetchInterval: heartbeat && enabled ? HEARTBEAT_INTERVAL_MS : false,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: heartbeat,
    staleTime: HEARTBEAT_INTERVAL_MS / 2,
    retry: false,
  })
}
