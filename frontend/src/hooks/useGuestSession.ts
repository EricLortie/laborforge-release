import { useCallback, useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api'
import { useSession } from '../components/SessionManager'
/**
 * useGuestSession Hook
 * 
 * Provides guest session management for the frontend:
 * - Fetches guest status from backend
 * - Provides display name ("Guest" or "Guest #XXXX")
 * - Tracks guest conversations for account linking
 * - Shows data transfer prompts on login
 */



export interface GuestInfo {
  display_name: string;
  session_id_short: string | null;
  trust_level: 'new' | 'returning' | 'verified' | 'suspicious' | 'blocked';
  conversation_count: number;
  has_data: boolean;
  created_at: string | null;
}

export interface GuestStatus {
  is_guest: boolean;
  user?: {
    id: number;
    username: string;
    display_name: string;
    email: string;
  };
  guest?: GuestInfo;
}

export interface UseGuestSessionReturn {
  // Status
  isGuest: boolean;
  isLoading: boolean;
  
  // Display
  displayName: string;
  shortId: string | null;
  
  // Guest data
  guestInfo: GuestInfo | null;
  conversationCount: number;
  hasData: boolean;
  
  // Actions
  trackConversation: (conversationId: number) => Promise<void>;
  refreshStatus: () => void;
}

export function useGuestSession(): UseGuestSessionReturn {
  const { isAuthenticated, user } = useSession();
  const queryClient = useQueryClient();
  
  // Fetch guest status from backend
  const { data: status, isLoading, refetch } = useQuery<GuestStatus>({
    queryKey: ['guest-status'],
    queryFn: async () => {
      try {
        const response = await api.get('/api/public/guest/status');
        return response.data;
      } catch (e: any) {
        // Backward-compat: some deployments may not ship the guest session endpoints yet.
        // Fall back to a minimal local "guest" view instead of spamming the console with 404s.
        const statusCode = e?.response?.status;
        if (statusCode === 404) {
          return {
            is_guest: true,
            guest: {
              display_name: 'Guest',
              session_id_short: null,
              trust_level: 'new',
              conversation_count: 0,
              has_data: false,
              created_at: null,
            },
          } satisfies GuestStatus;
        }
        throw e;
      }
    },
    staleTime: 60000, // Cache for 1 minute
    retry: 0,
    // Only fetch if not authenticated (we know authenticated users aren't guests)
    enabled: !isAuthenticated,
  });
  
  // Track conversation mutation
  const trackMutation = useMutation({
    mutationFn: async (conversationId: number) => {
      const response = await api.post('/api/public/guest/track-conversation', null, {
        params: { conversation_id: conversationId }
      });
      return response.data;
    },
    onSuccess: () => {
      // Refresh guest status to update conversation count
      queryClient.invalidateQueries({ queryKey: ['guest-status'] });
    }
  });
  
  const trackConversation = useCallback(async (conversationId: number) => {
    if (!isAuthenticated) {
      await trackMutation.mutateAsync(conversationId);
    }
  }, [isAuthenticated, trackMutation]);
  
  const refreshStatus = useCallback(() => {
    refetch();
  }, [refetch]);
  
  // Determine values based on status
  const isGuest = status?.is_guest ?? !isAuthenticated;
  const guestInfo = status?.guest ?? null;
  
  // Get display name
  let displayName = 'Guest';
  if (isAuthenticated && user) {
    displayName = user.first_name || user.username || 'User';
  } else if (status?.user) {
    displayName = status.user.display_name || status.user.username;
  } else if (guestInfo) {
    displayName = guestInfo.display_name;
  }
  
  return {
    isGuest,
    isLoading,
    displayName,
    shortId: guestInfo?.session_id_short ?? null,
    guestInfo,
    conversationCount: guestInfo?.conversation_count ?? 0,
    hasData: guestInfo?.has_data ?? false,
    trackConversation,
    refreshStatus,
  };
}

/**
 * Simple utility to get guest display name without the full hook
 */
export function getGuestDisplayName(sessionIdShort?: string | null): string {
  if (sessionIdShort) {
    return `Guest #${sessionIdShort.toUpperCase()}`;
  }
  return 'Guest';
}

/**
 * Check if a user should be displayed as "Guest"
 */
export function isGuestUser(user: { id?: number; username?: string } | null | undefined): boolean {
  return !user || !user.id;
}

export default useGuestSession;
