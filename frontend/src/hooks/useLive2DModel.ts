import { useEffect, useMemo, useState } from 'react'
import { getAgentAvatar, type AvatarConfig } from '../services/avatarApi'
import { ModelRegistry } from '../services/live2dModelRegistry'
import type { AgentAvatarPreferences, Live2DConfig, Live2DModelMetadata, ModelSelectionResult } from '../types/live2d'
/**
 * useLive2DModel Hook
 *
 * Automatically selects and configures a Live2D model for an agent.
 * Uses the model registry's auto-matching based on agent persona/characteristics.
 *
 * AGENTIAL CONTROL:
 * - Analyzes agent persona, description, and jobs
 * - Extracts personality traits and style preferences
 * - Selects the best matching model from the registry
 * - Falls back to sensible defaults
 */



export interface AgentData {
  id: number
  name?: string
  persona?: string
  description?: string
  jobs?: string[]
  slug?: string
}

export interface UseLive2DModelOptions {
  /** Ecosystem ID for API calls */
  ecosystemId?: number
  /** Skip API call and use local inference only */
  skipApiLookup?: boolean
  /** Override preferences (merged with inferred) */
  preferenceOverrides?: Partial<AgentAvatarPreferences>
}

export interface UseLive2DModelResult {
  /** Selected model metadata */
  model: Live2DModelMetadata | null
  /** Full avatar config (from API or generated) */
  avatarConfig: AvatarConfig | null
  /** Live2D-specific config */
  live2dConfig: Live2DConfig | null
  /** Selection details */
  selection: ModelSelectionResult | null
  /** Loading state */
  isLoading: boolean
  /** Error if any */
  error: Error | null
  /** Refresh the selection */
  refresh: () => void
}

/**
 * Hook to automatically select a Live2D model for an agent.
 */
export function useLive2DModel(
  agent: AgentData | null,
  options: UseLive2DModelOptions = {}
): UseLive2DModelResult {
  const { ecosystemId, skipApiLookup = false, preferenceOverrides } = options

  const [apiConfig, setApiConfig] = useState<AvatarConfig | null>(null)
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<Error | null>(null)
  const [refreshKey, setRefreshKey] = useState(0)

  // Load existing avatar config from API
  useEffect(() => {
    if (!agent?.id || !ecosystemId || skipApiLookup) {
      setApiConfig(null)
      return
    }

    let mounted = true
    setIsLoading(true)
    setError(null)

    const loadConfig = async () => {
      try {
        const avatar = await getAgentAvatar(agent.id, ecosystemId)
        if (mounted) {
          setApiConfig(avatar?.avatar_config || null)
        }
      } catch (err) {
        if (mounted) {
          // Not an error - agent just doesn't have avatar config
          setApiConfig(null)
        }
      } finally {
        if (mounted) {
          setIsLoading(false)
        }
      }
    }

    loadConfig()

    return () => {
      mounted = false
    }
  }, [agent?.id, ecosystemId, skipApiLookup, refreshKey])

  // Infer preferences from agent data
  const inferredPreferences = useMemo((): AgentAvatarPreferences | null => {
    if (!agent) return null

    return ModelRegistry.inferPreferences({
      name: agent.name,
      persona: agent.persona,
      description: agent.description,
      jobs: agent.jobs,
    })
  }, [agent])

  // Merge preferences: API config > overrides > inferred
  const finalPreferences = useMemo((): AgentAvatarPreferences | null => {
    // Start with API config preferences
    const apiPrefs = apiConfig?.avatarPreferences || apiConfig?.live2d?.preferences

    // If API has specific model ID, use that
    if (apiConfig?.live2d?.modelId || apiConfig?.live2d?.customModelUrl) {
      return {
        specificModelId: apiConfig.live2d.modelId,
        ...apiPrefs,
        ...preferenceOverrides,
      }
    }

    // Merge preferences
    const merged: AgentAvatarPreferences = {
      ...inferredPreferences,
      ...apiPrefs,
      ...preferenceOverrides,
    }

    // Combine arrays instead of replacing
    if (inferredPreferences?.preferredTraits && apiPrefs?.preferredTraits) {
      merged.preferredTraits = [
        ...new Set([
          ...inferredPreferences.preferredTraits,
          ...apiPrefs.preferredTraits,
        ]),
      ]
    }

    if (inferredPreferences?.preferredStyles && apiPrefs?.preferredStyles) {
      merged.preferredStyles = [
        ...new Set([
          ...inferredPreferences.preferredStyles,
          ...apiPrefs.preferredStyles,
        ]),
      ]
    }

    return merged
  }, [apiConfig, inferredPreferences, preferenceOverrides])

  // Select model based on preferences
  const selection = useMemo((): ModelSelectionResult | null => {
    if (!agent) return null

    return ModelRegistry.select(finalPreferences || undefined)
  }, [agent, finalPreferences])

  // Build Live2D config
  const live2dConfig = useMemo((): Live2DConfig | null => {
    if (!selection) return null

    // Start with API config if available
    const baseConfig = apiConfig?.live2d || {}

    return {
      modelId: selection.model.id,
      preferences: finalPreferences || undefined,
      // Defaults that can be overridden by API config
      scale: 0.3,
      position: { x: 0.5, y: 0.6 },
      lipSyncSensitivity: 1.0,
      lipSyncSmoothing: 0.5,
      idleMotion: { enabled: true },
      backgroundColor: '#1a1a2e',
      // Merge with API config
      ...baseConfig,
    }
  }, [selection, apiConfig, finalPreferences])

  // Build full avatar config
  const avatarConfig = useMemo((): AvatarConfig | null => {
    if (!live2dConfig) return null

    return {
      avatar_type: 'live2d',
      live2d: live2dConfig,
      avatarPreferences: finalPreferences || undefined,
      // Preserve other config from API
      ...apiConfig,
    }
  }, [live2dConfig, finalPreferences, apiConfig])

  const refresh = () => setRefreshKey((k) => k + 1)

  return {
    model: selection?.model || null,
    avatarConfig,
    live2dConfig,
    selection,
    isLoading,
    error,
    refresh,
  }
}

/**
 * Hook to get all available Live2D models.
 * Useful for model picker UI.
 */
export function useLive2DModelList(filters?: {
  hasLipSync?: boolean
  style?: string
}): Live2DModelMetadata[] {
  return useMemo(() => {
    let models = ModelRegistry.getAll()

    if (filters?.hasLipSync) {
      models = models.filter((m) => m.capabilities.lipSync)
    }

    if (filters?.style) {
      models = models.filter((m) => m.style === filters.style)
    }

    return models
  }, [filters?.hasLipSync, filters?.style])
}

export default useLive2DModel
