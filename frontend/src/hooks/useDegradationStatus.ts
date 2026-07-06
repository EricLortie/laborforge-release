import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
/**
 * Hook for fetching platform degradation status.
 *
 * Part of Phase 5 (UI Integration) of the self-healing system.
 * Enables the UI to display degradation banners when issues are detected.
 *
 * Usage:
 *   const { health, isLoading, hasIssues } = useDegradationStatus();
 *   if (hasIssues) {
 *     // Show degradation banner
 *   }
 */



export interface ProviderIssue {
  provider: string;
  model: string | null;
  state: "open" | "half_open";
  last_error_type: string | null;
  opened_at: string | null;
}

export interface DegradedEntity {
  id: number;
  status: "degraded" | "disabled";
  reason: string;
}

export interface DegradationHealth {
  platform: "healthy" | "degraded" | "disabled";
  degraded_ecosystems: DegradedEntity[];
  degraded_agents: DegradedEntity[];
  provider_issues: ProviderIssue[];
  has_issues: boolean;
  error?: string;
}

interface StatusResponse {
  health?: DegradationHealth;
  // ... other status fields
}

async function fetchDegradationStatus(): Promise<DegradationHealth | null> {
  try {
    const response = await api.get<StatusResponse>("/api/public/status");
    return response.data.health || null;
  } catch (error) {
    console.warn("Failed to fetch degradation status:", error);
    return null;
  }
}

export function useDegradationStatus(options?: { refetchInterval?: number }) {
  const { refetchInterval = 30000 } = options || {}; // Default: poll every 30s

  const query = useQuery({
    queryKey: ["degradationStatus"],
    queryFn: fetchDegradationStatus,
    refetchInterval,
    staleTime: 10000, // Consider data stale after 10s
    retry: 1, // Don't retry too many times for status checks
  });

  const health = query.data;

  return {
    health,
    isLoading: query.isLoading,
    isError: query.isError,
    error: query.error,

    // Convenience properties
    platformHealthy: health?.platform === "healthy",
    hasIssues: health?.has_issues ?? false,
    degradedEcosystems: health?.degraded_ecosystems ?? [],
    degradedAgents: health?.degraded_agents ?? [],
    providerIssues: health?.provider_issues ?? [],

    // Refetch function for manual refresh
    refetch: query.refetch,
  };
}

export default useDegradationStatus;
