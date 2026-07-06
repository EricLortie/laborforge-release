import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
/**
 * Video Capability Hook
 * 
 * Provides access to video generation capabilities for the current ecosystem.
 * Detects if video providers (MCP or traditional) are configured and available.
 */



interface VideoProvider {
  provider_id: string;
  provider_name: string;
  provider_type: 'mcp' | 'traditional';
  implementation_type: string;
  capability: string;
  configured: boolean;
  capabilities: Record<string, any>;
  display_name: string;
  description: string;
  ui_integration?: Record<string, any>;
  cost_tracking?: Record<string, any>;
  mcp_server_instance_id?: number;
  module_path?: string;
}

interface VideoCapabilityData {
  capability: string;
  providers: VideoProvider[];
  selected: string | null;
}

interface VideoCapability {
  /** Whether video capability is enabled (at least one provider configured) */
  enabled: boolean;
  /** Currently selected provider ID */
  provider: string | null;
  /** Display name of selected provider */
  providerName: string | null;
  /** Type of selected provider (mcp or traditional) */
  providerType: 'mcp' | 'traditional' | null;
  /** Capabilities of selected provider */
  capabilities: Record<string, any>;
  /** All available providers (configured and unconfigured) */
  providers: VideoProvider[];
  /** Loading state */
  isLoading: boolean;
  /** Error state */
  error: Error | null;
}

/**
 * Hook to access video generation capabilities
 * 
 * @returns Video capability status and provider information
 * 
 * @example
 * ```tsx
 * function ChatInput() {
 *   const { enabled, provider, capabilities } = useVideoCapability();
 *   
 *   return (
 *     <>
 *       <TextField {...} />
 *       {enabled && <VideoButton provider={provider} />}
 *     </>
 *   );
 * }
 * ```
 */
export function useVideoCapability(): VideoCapability {
  const { data: videoData, isLoading, error } = useQuery<VideoCapabilityData>({
    queryKey: ['capability', 'video-generation'],
    queryFn: async () => {
      const response = await api.get('/api/capabilities/video-generation/providers');
      return response.data;
    },
    // Refetch when window regains focus to catch configuration changes
    refetchOnWindowFocus: true,
    // Keep data fresh for 5 minutes
    staleTime: 5 * 60 * 1000,
  });
  
  // Return loading state
  if (isLoading || !videoData) {
    return {
      enabled: false,
      provider: null,
      providerName: null,
      providerType: null,
      capabilities: {},
      providers: [],
      isLoading,
      error: error as Error | null,
    };
  }
  
  // Filter to only show configured providers (have API keys)
  const configuredProviders = (videoData.providers || []).filter(p => p.configured === true);
  
  // Find configured provider (either selected or first configured)
  const selectedProvider = videoData.selected 
    ? configuredProviders.find(p => p.provider_id === videoData.selected)
    : configuredProviders[0];
  
  // Sort providers alphabetically by display_name
  const sortedProviders = configuredProviders.sort((a, b) => {
    const nameA = (a.display_name || a.provider_name || '').toLowerCase();
    const nameB = (b.display_name || b.provider_name || '').toLowerCase();
    return nameA.localeCompare(nameB);
  });
  
  return {
    enabled: !!selectedProvider,
    provider: selectedProvider?.provider_id || null,
    providerName: selectedProvider?.display_name || null,
    providerType: selectedProvider?.provider_type || null,
    capabilities: selectedProvider?.capabilities || {},
    providers: sortedProviders,
    isLoading,
    error: error as Error | null,
  };
}


/**
 * Generic capability hook (extensible for audio, images, etc.)
 * 
 * @param capability - The capability type (e.g., 'video-generation', 'audio-synthesis')
 * @returns Capability status and provider information
 * 
 * @example
 * ```tsx
 * function MediaFeatures() {
 *   const video = useCapability('video-generation');
 *   const audio = useCapability('audio-synthesis');
 *   
 *   return (
 *     <>
 *       {video.enabled && <VideoFeatures />}
 *       {audio.enabled && <AudioFeatures />}
 *     </>
 *   );
 * }
 * ```
 */
export function useCapability(capability: string) {
  const { data, isLoading, error } = useQuery({
    queryKey: ['capability', capability],
    queryFn: async () => {
      const response = await api.get(`/api/capabilities/${capability}/providers`);
      return response.data;
    },
    refetchOnWindowFocus: true,
    staleTime: 5 * 60 * 1000,
  });
  
  if (isLoading || !data) {
    return {
      enabled: false,
      provider: null,
      providerType: null,
      providers: [],
      isLoading,
      error: error as Error | null,
    };
  }
  
  // Filter to only show configured providers (have API keys)
  const configuredProviders = (data.providers || []).filter((p: any) => p.configured === true);
  
  // Sort providers alphabetically by display_name
  const sortedProviders = configuredProviders.sort((a: any, b: any) => {
    const nameA = (a.display_name || a.provider_name || '').toLowerCase();
    const nameB = (b.display_name || b.provider_name || '').toLowerCase();
    return nameA.localeCompare(nameB);
  });
  
  // Find configured provider
  const selectedProvider = data.selected
    ? sortedProviders.find((p: any) => p.provider_id === data.selected)
    : sortedProviders[0];
  
  return {
    enabled: !!selectedProvider,
    provider: selectedProvider?.provider_id || null,
    providerType: selectedProvider?.provider_type || null,
    capabilities: selectedProvider?.capabilities || {},
    providers: sortedProviders,
    isLoading,
    error,
  };
}


/**
 * Hook to check if a specific capability is available (without full details)
 * Useful for conditional rendering without loading full provider data
 * 
 * @param capability - The capability type
 * @returns Boolean indicating if capability is enabled
 */
export function useHasCapability(capability: string): boolean {
  const { enabled } = useCapability(capability);
  return enabled;
}

