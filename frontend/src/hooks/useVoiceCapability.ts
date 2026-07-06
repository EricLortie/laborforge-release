import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
/**
 * Voice Capability Hook
 *
 * Provides access to voice capabilities for an agent or ecosystem.
 * Checks the cascading configuration (agent > ecosystem > system) to determine
 * if voice is available and what modes are supported.
 */



/** Voice mode type */
export type VoiceModeType = 'traditional' | 'realtime' | 'livekit'

/** Realtime voice provider */
export type RealtimeProvider = 'openai_realtime' | 'elevenlabs_convai'

/** Voice backend type */
export type VoiceBackendType = 'websocket' | 'livekit' | 'legacy'

/** Available voice mode with requirements */
export interface AvailableVoiceMode {
  mode: VoiceModeType
  available: boolean
  missing_requirements: string[]
  warnings: string[]
}

/** Realtime provider status */
export interface RealtimeProviderStatus {
  provider: RealtimeProvider
  available: boolean
  display_name: string
  description: string
  latency_range: string
  missing_requirements: string[]
}

/** Traditional voice settings */
export interface TraditionalVoiceSettings {
  stt_provider: string
  stt_model: string
  tts_provider: string
  tts_model: string
  tts_voice_id?: string
}

/** Realtime voice settings */
export interface RealtimeVoiceSettings {
  provider: RealtimeProvider
  voice_id?: string
  temperature?: number
  enable_tools?: boolean
  language?: string
  model?: string
  llm_provider?: string
  llm_model?: string
  tts_model?: string
}

/** Effective voice settings from cascade */
export interface EffectiveVoiceSettings {
  mode: VoiceModeType
  traditional: TraditionalVoiceSettings
  realtime: RealtimeVoiceSettings
}

/** Voice mode configuration response */
export interface VoiceModeConfigResponse {
  active_mode: VoiceModeType
  available_modes: AvailableVoiceMode[]
  available_realtime_providers: RealtimeProviderStatus[]
  effective_settings: EffectiveVoiceSettings
}

/** Voice capability status */
export interface VoiceCapability {
  /** Whether voice is available (at least one mode available) */
  enabled: boolean
  /** Currently active voice mode */
  activeMode: VoiceModeType | null
  /** Whether traditional mode is available */
  traditionalAvailable: boolean
  /** Whether realtime mode is available */
  realtimeAvailable: boolean
  /** Whether LiveKit mode is available */
  livekitAvailable: boolean
  /** Active voice backend (websocket, livekit, legacy) */
  voiceBackend: VoiceBackendType
  /** Available realtime providers */
  realtimeProviders: RealtimeProviderStatus[]
  /** Effective voice settings from cascade */
  effectiveSettings: EffectiveVoiceSettings | null
  /** Missing requirements for any mode */
  missingRequirements: string[]
  /** Warnings about configuration */
  warnings: string[]
  /** Loading state */
  isLoading: boolean
  /** Error state */
  error: Error | null
  /** Refetch function */
  refetch: () => void
}

/** Options for the voice capability hook */
export interface UseVoiceCapabilityOptions {
  /** Agent ID to check voice capability for (takes priority) */
  agentId?: number
  /** Agent slug for public endpoint (used when isPublic is true) */
  agentSlug?: string
  /** Ecosystem ID to check voice capability for */
  ecosystemId?: number
  /** Whether to skip the query (e.g., when IDs aren't available yet) */
  skip?: boolean
  /** Whether to use public endpoint (no auth required) */
  isPublic?: boolean
}

/**
 * Hook to check voice capability for an agent or ecosystem.
 *
 * Queries the voice-modes API to determine if voice is available
 * and what configuration is in effect.
 *
 * @param options - Options including agentId, ecosystemId, and skip flag
 * @returns Voice capability status and configuration
 *
 * @example
 * ```tsx
 * function ChatContainer({ agentId, ecosystemId }) {
 *   const voice = useVoiceCapability({ agentId, ecosystemId });
 *
 *   return (
 *     <>
 *       <MessageList />
 *       <ChatInput
 *         showVoice={voice.enabled}
 *         voiceMode={voice.activeMode}
 *       />
 *     </>
 *   );
 * }
 * ```
 */
export function useVoiceCapability({
  agentId,
  agentSlug,
  ecosystemId,
  skip = false,
  isPublic = false,
}: UseVoiceCapabilityOptions): VoiceCapability {
  // Determine the API endpoint based on what IDs we have
  // For public agents, use the public endpoint with slug
  const endpoint = isPublic && agentSlug
    ? `/api/voice-modes/public/agent/${agentSlug}`
    : agentId
      ? `/api/voice-modes/agent/${agentId}`
      : ecosystemId
        ? `/api/voice-modes/ecosystem/${ecosystemId}`
        : null

  const {
    data,
    isLoading,
    error,
    refetch,
  } = useQuery<VoiceModeConfigResponse>({
    queryKey: ['voice-capability', agentId, agentSlug, ecosystemId, isPublic],
    queryFn: async () => {
      if (!endpoint) {
        throw new Error('No agent or ecosystem ID provided')
      }
      const response = await api.get(endpoint)
      return response.data
    },
    enabled: !skip && !!endpoint,
    staleTime: 5 * 60 * 1000, // Cache for 5 minutes
    refetchOnWindowFocus: false, // Don't refetch on focus to avoid interrupting voice
    retry: 1, // Only retry once on failure
  })

  // Return disabled state if loading, error, or no data
  if (isLoading || error || !data || skip) {
    return {
      enabled: false,
      activeMode: null,
      traditionalAvailable: false,
      realtimeAvailable: false,
      livekitAvailable: false,
      voiceBackend: 'websocket' as VoiceBackendType,
      realtimeProviders: [],
      effectiveSettings: null,
      missingRequirements: [],
      warnings: [],
      isLoading,
      error: error as Error | null,
      refetch,
    }
  }

  // Extract availability from available_modes
  const traditionalMode = data.available_modes?.find(m => m.mode === 'traditional')
  const realtimeMode = data.available_modes?.find(m => m.mode === 'realtime')
  const livekitMode = data.available_modes?.find(m => m.mode === 'livekit')

  const traditionalAvailable = traditionalMode?.available ?? false
  const realtimeAvailable = realtimeMode?.available ?? false
  const livekitAvailable = livekitMode?.available ?? false

  // Determine voice backend from response or default to websocket
  const voiceBackend: VoiceBackendType = (data as any).voice_backend || 'websocket'

  // Collect all missing requirements and warnings
  const missingRequirements = [
    ...(traditionalMode?.missing_requirements || []),
    ...(realtimeMode?.missing_requirements || []),
    ...(livekitMode?.missing_requirements || []),
  ]

  const warnings = [
    ...(traditionalMode?.warnings || []),
    ...(realtimeMode?.warnings || []),
    ...(livekitMode?.warnings || []),
  ]

  // Voice is enabled if at least one mode is available
  const enabled = traditionalAvailable || realtimeAvailable || livekitAvailable

  return {
    enabled,
    activeMode: enabled ? data.active_mode : null,
    traditionalAvailable,
    realtimeAvailable,
    livekitAvailable,
    voiceBackend,
    realtimeProviders: data.available_realtime_providers || [],
    effectiveSettings: data.effective_settings || null,
    missingRequirements,
    warnings,
    isLoading,
    error: null,
    refetch,
  }
}

/**
 * Simple hook to check if voice is available (without full details).
 * Useful for conditional rendering without loading full configuration.
 *
 * @param agentId - Agent ID to check
 * @param ecosystemId - Ecosystem ID fallback
 * @returns Boolean indicating if voice is enabled
 */
export function useHasVoiceCapability(agentId?: number, ecosystemId?: number): boolean {
  const { enabled } = useVoiceCapability({ agentId, ecosystemId })
  return enabled
}

export default useVoiceCapability
