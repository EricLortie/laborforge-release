/**
 * Design Studio Context
 *
 * Manages state for the ecosystem design studio including:
 * - Draft settings being edited
 * - Original settings for reset/comparison
 * - Active section and preview tab
 * - CSS variable computation
 * - Save/reset actions
 */

import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type {
  DesignSection,
  DesignSettings,
  DesignSettingsUpdate,
  BrandingGenerationState,
  PreviewTab,
  BrandingConfig,
  ThemeConfig,
  AgentVisualsConfig,
  AudioVisualizerConfig,
  AIGenerationConfig,
  DEFAULT_DESIGN_SETTINGS,
} from '../../types/designStudio'
import { getPreset, defaultPreset } from '../game/theme/presets'
import { presetToCSSVariables, mergePresetWithOverrides } from '../game/theme/utils'
import type { ThemePreset } from '../game/theme/types'

// =============================================================================
// CONTEXT TYPES
// =============================================================================

interface DesignStudioContextValue {
  // State
  draft: DesignSettings
  original: DesignSettings
  isDirty: boolean
  activeSection: DesignSection | null
  previewTab: PreviewTab
  generationState: BrandingGenerationState
  isSaving: boolean
  cssVariables: Record<string, string>

  // Resolved preset (for preview)
  resolvedPreset: ThemePreset

  // Section setters
  setActiveSection: (section: DesignSection | null) => void
  setPreviewTab: (tab: PreviewTab) => void

  // Draft updaters
  updateBranding: (updates: Partial<BrandingConfig>) => void
  updateTheme: (updates: Partial<ThemeConfig>) => void
  updateAgentVisuals: (updates: Partial<AgentVisualsConfig>) => void
  updateAudioVisualizer: (updates: Partial<AudioVisualizerConfig>) => void
  updateAIGeneration: (updates: Partial<AIGenerationConfig>) => void

  // Theme shortcuts
  selectPreset: (presetName: string) => void

  // Generation state
  setGenerationState: (state: BrandingGenerationState) => void

  // Actions
  save: () => Promise<void>
  reset: () => void
  resetSection: (section: DesignSection) => void
}

const DesignStudioContext = createContext<DesignStudioContextValue | null>(null)

// =============================================================================
// PROVIDER PROPS
// =============================================================================

interface DesignStudioProviderProps {
  children: React.ReactNode
  /** Initial settings from ecosystem */
  initialSettings: DesignSettings
  /** Callback when settings are saved */
  onSave: (settings: DesignSettingsUpdate) => Promise<void>
}

// =============================================================================
// HELPER: Deep merge for nested objects
// =============================================================================

function deepMerge<T extends object>(target: T, source: Partial<T>): T {
  const result = { ...target }
  for (const key of Object.keys(source) as Array<keyof T>) {
    const sourceValue = source[key]
    const targetValue = target[key]
    if (
      sourceValue !== undefined &&
      typeof sourceValue === 'object' &&
      sourceValue !== null &&
      !Array.isArray(sourceValue) &&
      typeof targetValue === 'object' &&
      targetValue !== null &&
      !Array.isArray(targetValue)
    ) {
      result[key] = deepMerge(targetValue as object, sourceValue as object) as T[keyof T]
    } else if (sourceValue !== undefined) {
      result[key] = sourceValue as T[keyof T]
    }
  }
  return result
}

// =============================================================================
// PROVIDER COMPONENT
// =============================================================================

export function DesignStudioProvider({
  children,
  initialSettings,
  onSave,
}: DesignStudioProviderProps) {
  // Core state
  const [draft, setDraft] = useState<DesignSettings>(initialSettings)
  const [original] = useState<DesignSettings>(initialSettings)
  const [activeSection, setActiveSection] = useState<DesignSection | null>('branding')
  const [previewTab, setPreviewTab] = useState<PreviewTab>('page')
  const [generationState, setGenerationState] = useState<BrandingGenerationState>({})
  const [isSaving, setIsSaving] = useState(false)

  // Compute isDirty
  const isDirty = useMemo(() => {
    return JSON.stringify(draft) !== JSON.stringify(original)
  }, [draft, original])

  // Resolve theme preset with overrides
  const resolvedPreset = useMemo((): ThemePreset => {
    const basePreset = getPreset(draft.theme.preset) || defaultPreset

    if (draft.theme.colors || draft.theme.surfaces || draft.theme.effects || draft.theme.typography) {
      return mergePresetWithOverrides(basePreset, {
        colors: draft.theme.colors,
        surfaces: draft.theme.surfaces,
        effects: draft.theme.effects,
        typography: draft.theme.typography,
      })
    }

    return basePreset
  }, [draft.theme])

  // Compute CSS variables from resolved preset
  const cssVariables = useMemo(() => {
    return presetToCSSVariables(resolvedPreset) as unknown as Record<string, string>
  }, [resolvedPreset])

  // Section updaters
  const updateBranding = useCallback((updates: Partial<BrandingConfig>) => {
    setDraft((prev) => ({
      ...prev,
      branding: deepMerge(prev.branding, updates),
    }))
  }, [])

  const updateTheme = useCallback((updates: Partial<ThemeConfig>) => {
    setDraft((prev) => ({
      ...prev,
      theme: deepMerge(prev.theme, updates),
    }))
  }, [])

  const updateAgentVisuals = useCallback((updates: Partial<AgentVisualsConfig>) => {
    setDraft((prev) => ({
      ...prev,
      agent_visuals: deepMerge(prev.agent_visuals, updates),
    }))
  }, [])

  const updateAudioVisualizer = useCallback((updates: Partial<AudioVisualizerConfig>) => {
    setDraft((prev) => ({
      ...prev,
      audio_visualizer: deepMerge(prev.audio_visualizer, updates),
    }))
  }, [])

  const updateAIGeneration = useCallback((updates: Partial<AIGenerationConfig>) => {
    setDraft((prev) => ({
      ...prev,
      ai_generation: deepMerge(prev.ai_generation, updates),
    }))
  }, [])

  // Theme preset selector
  const selectPreset = useCallback((presetName: string) => {
    setDraft((prev) => ({
      ...prev,
      theme: {
        ...prev.theme,
        preset: presetName,
        // Clear overrides when switching presets
        colors: undefined,
        surfaces: undefined,
        effects: undefined,
        typography: undefined,
      },
    }))
  }, [])

  // Save action
  const save = useCallback(async () => {
    setIsSaving(true)
    try {
      // Only send changed sections
      const updates: DesignSettingsUpdate = {}

      if (JSON.stringify(draft.branding) !== JSON.stringify(original.branding)) {
        updates.branding = draft.branding
      }
      if (JSON.stringify(draft.theme) !== JSON.stringify(original.theme)) {
        updates.theme = draft.theme
      }
      if (JSON.stringify(draft.agent_visuals) !== JSON.stringify(original.agent_visuals)) {
        updates.agent_visuals = draft.agent_visuals
      }
      if (JSON.stringify(draft.audio_visualizer) !== JSON.stringify(original.audio_visualizer)) {
        updates.audio_visualizer = draft.audio_visualizer
      }
      if (JSON.stringify(draft.ai_generation) !== JSON.stringify(original.ai_generation)) {
        updates.ai_generation = draft.ai_generation
      }

      await onSave(updates)
    } finally {
      setIsSaving(false)
    }
  }, [draft, original, onSave])

  // Reset all
  const reset = useCallback(() => {
    setDraft(original)
  }, [original])

  // Reset specific section
  const resetSection = useCallback((section: DesignSection) => {
    setDraft((prev) => {
      switch (section) {
        case 'branding':
          return { ...prev, branding: original.branding }
        case 'theme':
          return { ...prev, theme: original.theme }
        case 'agent-visuals':
          return { ...prev, agent_visuals: original.agent_visuals }
        case 'audio-media':
          return { ...prev, audio_visualizer: original.audio_visualizer }
        case 'ai-generation':
          return { ...prev, ai_generation: original.ai_generation }
        default:
          return prev
      }
    })
  }, [original])

  const value: DesignStudioContextValue = {
    // State
    draft,
    original,
    isDirty,
    activeSection,
    previewTab,
    generationState,
    isSaving,
    cssVariables,
    resolvedPreset,

    // Setters
    setActiveSection,
    setPreviewTab,

    // Updaters
    updateBranding,
    updateTheme,
    updateAgentVisuals,
    updateAudioVisualizer,
    updateAIGeneration,
    selectPreset,
    setGenerationState,

    // Actions
    save,
    reset,
    resetSection,
  }

  return (
    <DesignStudioContext.Provider value={value}>
      {children}
    </DesignStudioContext.Provider>
  )
}

// =============================================================================
// HOOK
// =============================================================================

export function useDesignStudio(): DesignStudioContextValue {
  const context = useContext(DesignStudioContext)
  if (!context) {
    throw new Error('useDesignStudio must be used within a DesignStudioProvider')
  }
  return context
}

export default DesignStudioContext
