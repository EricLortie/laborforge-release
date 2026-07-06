import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
/**
 * Agent Vision Capability Hook
 *
 * Provides access to vision capabilities for an agent.
 * Checks if the agent has vision tools available (image-analyst job, MCP tools).
 * Used to conditionally enable image/file upload in chat interfaces.
 */



/** Vision capability response from the API */
export interface VisionCapabilityResponse {
  has_vision: boolean
  vision_tools: string[]
  supported_formats: string[]
  has_image_analyst_job?: boolean
  model_supports_vision?: boolean
  mcp_tools_available?: boolean
}

/** Vision capability status */
export interface VisionCapability {
  /** Whether vision is available */
  hasVision: boolean
  /** List of available vision tools */
  visionTools: string[]
  /** Supported image MIME types */
  supportedFormats: string[]
  /** Whether the agent has the image-analyst job installed */
  hasImageAnalystJob: boolean
  /** Whether the agent's model supports vision */
  modelSupportsVision: boolean
  /** Whether MCP vision tools are available */
  mcpToolsAvailable: boolean
  /** Loading state */
  isLoading: boolean
  /** Error state */
  error: Error | null
  /** Refetch function */
  refetch: () => void
}

/** Options for the vision capability hook */
export interface UseAgentVisionCapabilityOptions {
  /** Agent ID to check vision capability for (takes priority) */
  agentId?: number
  /** Agent slug for public endpoint (used when isPublic is true) */
  agentSlug?: string
  /** Whether to skip the query (e.g., when IDs aren't available yet) */
  skip?: boolean
  /** Whether to use public endpoint (no auth required) */
  isPublic?: boolean
}

/**
 * Hook to check vision capability for an agent.
 *
 * Queries the vision-capability API to determine if the agent can analyze images.
 *
 * @param options - Options including agentId, agentSlug, and skip flag
 * @returns Vision capability status and configuration
 *
 * @example
 * ```tsx
 * function ChatContainer({ agentId }) {
 *   const vision = useAgentVisionCapability({ agentId });
 *
 *   return (
 *     <>
 *       <MessageList />
 *       <ChatInput
 *         showAttachButton={vision.hasVision}
 *         supportedFormats={vision.supportedFormats}
 *       />
 *     </>
 *   );
 * }
 * ```
 */
export function useAgentVisionCapability({
  agentId,
  agentSlug,
  skip = false,
  isPublic = false,
}: UseAgentVisionCapabilityOptions): VisionCapability {
  // Determine the API endpoint based on what IDs we have
  // For public agents, use the public endpoint with slug
  const endpoint = isPublic && agentSlug
    ? `/api/public/agents/${agentSlug}/vision-capability`
    : agentId
      ? `/api/agents/${agentId}/vision-capability`
      : null

  const {
    data,
    isLoading,
    error,
    refetch,
  } = useQuery<VisionCapabilityResponse>({
    queryKey: ['vision-capability', agentId, agentSlug, isPublic],
    queryFn: async () => {
      if (!endpoint) {
        throw new Error('No agent ID or slug provided')
      }
      const response = await api.get(endpoint)
      return response.data
    },
    enabled: !skip && !!endpoint,
    staleTime: 5 * 60 * 1000, // Cache for 5 minutes
    refetchOnWindowFocus: false, // Don't refetch on focus
    retry: 1, // Only retry once on failure
  })

  // Return disabled state if loading, error, or no data
  if (isLoading || error || !data || skip) {
    return {
      hasVision: false,
      visionTools: [],
      supportedFormats: [],
      hasImageAnalystJob: false,
      modelSupportsVision: false,
      mcpToolsAvailable: false,
      isLoading,
      error: error as Error | null,
      refetch,
    }
  }

  return {
    hasVision: data.has_vision,
    visionTools: data.vision_tools || [],
    supportedFormats: data.supported_formats || [],
    hasImageAnalystJob: data.has_image_analyst_job ?? false,
    modelSupportsVision: data.model_supports_vision ?? false,
    mcpToolsAvailable: data.mcp_tools_available ?? false,
    isLoading,
    error: null,
    refetch,
  }
}

/**
 * Simple hook to check if vision is available (without full details).
 * Useful for conditional rendering without loading full configuration.
 *
 * @param agentId - Agent ID to check
 * @param agentSlug - Agent slug (for public endpoint)
 * @param isPublic - Whether to use public endpoint
 * @returns Boolean indicating if vision is enabled
 */
export function useHasVisionCapability(
  agentId?: number,
  agentSlug?: string,
  isPublic?: boolean
): boolean {
  const { hasVision } = useAgentVisionCapability({ agentId, agentSlug, isPublic })
  return hasVision
}

export default useAgentVisionCapability
