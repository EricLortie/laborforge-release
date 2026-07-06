/**
 * Design Studio Page
 *
 * Full-screen editor for ecosystem visual identity including:
 * - Branding (logo, cover, palette)
 * - Theme (presets, colors, effects)
 * - Agent Visuals (avatars, placeholders)
 * - Audio & Media (visualizer)
 * - AI Generation (style guide)
 */

import React, { useCallback, useMemo } from 'react'
import { Alert, Box, styled } from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import {
  DesignStudioProvider,
  DesignStudioSidebar,
  DesignStudioPreview,
  DesignStudioActionBar,
} from '../components/design-studio'
import { useEcosystem } from '../components/EcosystemProvider'
import { LoadingIndicator } from '../components/loading'
import type { DesignSettings, DesignSettingsUpdate } from '../types/designStudio'
import {
  DEFAULT_DESIGN_SETTINGS,
  DEFAULT_BRANDING,
  DEFAULT_THEME,
  DEFAULT_AGENT_VISUALS,
  DEFAULT_AUDIO_VISUALIZER,
  DEFAULT_AI_GENERATION,
} from '../types/designStudio'

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const PageContainer = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  height: '100vh',
  overflow: 'hidden',
  background: 'var(--game-surface-dark)',
})

const ContentContainer = styled(Box)({
  flex: 1,
  display: 'flex',
  overflow: 'hidden',
})

const LoadingContainer = styled(Box)({
  display: 'flex',
  justifyContent: 'center',
  alignItems: 'center',
  height: '100vh',
  background: 'var(--game-surface-dark)',
})

const ErrorContainer = styled(Box)({
  display: 'flex',
  justifyContent: 'center',
  alignItems: 'center',
  height: '100vh',
  padding: 24,
  background: 'var(--game-surface-dark)',
})

// =============================================================================
// HELPER: Extract design settings from ecosystem
// =============================================================================

function extractDesignSettings(ecosystem: Record<string, unknown> | null): DesignSettings {
  if (!ecosystem) {
    return DEFAULT_DESIGN_SETTINGS
  }

  const settings = (ecosystem.settings as Record<string, unknown>) || {}
  const brandPalette = (settings.brand_palette as Partial<typeof DEFAULT_BRANDING.brand_palette>) || {}
  const agentVisuals = (settings.agent_visuals as Partial<typeof DEFAULT_AGENT_VISUALS>) || {}
  const audioVisualizer = (settings.audio_visualizer as Partial<typeof DEFAULT_AUDIO_VISUALIZER>) || {}
  const aiGeneration = (settings.ai_generation as Partial<Record<string, unknown>>) || {}
  const themeSettings = (settings.theme as Partial<typeof DEFAULT_THEME>) || {}

  return {
    branding: {
      logo_url: (ecosystem.logo_url as string) || null,
      cover_photo_url: (ecosystem.cover_photo_url as string) || null,
      brand_palette: {
        primary: brandPalette.primary || DEFAULT_BRANDING.brand_palette.primary,
        secondary: brandPalette.secondary || DEFAULT_BRANDING.brand_palette.secondary,
        accent: brandPalette.accent || DEFAULT_BRANDING.brand_palette.accent,
      },
    },
    theme: {
      preset: themeSettings.preset || DEFAULT_THEME.preset,
      colors: themeSettings.colors,
      surfaces: themeSettings.surfaces,
      effects: themeSettings.effects,
      typography: themeSettings.typography,
    },
    agent_visuals: {
      default_avatar: {
        type: agentVisuals.default_avatar?.type || DEFAULT_AGENT_VISUALS.default_avatar.type,
        generation_style: agentVisuals.default_avatar?.generation_style || DEFAULT_AGENT_VISUALS.default_avatar.generation_style,
        placeholder_effect: agentVisuals.default_avatar?.placeholder_effect || DEFAULT_AGENT_VISUALS.default_avatar.placeholder_effect,
      },
      avatar_border: {
        style: agentVisuals.avatar_border?.style || DEFAULT_AGENT_VISUALS.avatar_border.style,
        color: agentVisuals.avatar_border?.color || DEFAULT_AGENT_VISUALS.avatar_border.color,
        width: agentVisuals.avatar_border?.width ?? DEFAULT_AGENT_VISUALS.avatar_border.width,
      },
      status_indicators: {
        show_online: agentVisuals.status_indicators?.show_online ?? DEFAULT_AGENT_VISUALS.status_indicators.show_online,
        show_typing: agentVisuals.status_indicators?.show_typing ?? DEFAULT_AGENT_VISUALS.status_indicators.show_typing,
        show_activity: agentVisuals.status_indicators?.show_activity ?? DEFAULT_AGENT_VISUALS.status_indicators.show_activity,
      },
      self_design: {
        enabled: agentVisuals.self_design?.enabled ?? DEFAULT_AGENT_VISUALS.self_design.enabled,
        require_approval: agentVisuals.self_design?.require_approval ?? DEFAULT_AGENT_VISUALS.self_design.require_approval,
      },
    },
    audio_visualizer: {
      type: audioVisualizer.type || DEFAULT_AUDIO_VISUALIZER.type,
      colors: {
        mode: audioVisualizer.colors?.mode || DEFAULT_AUDIO_VISUALIZER.colors.mode,
        start: audioVisualizer.colors?.start || DEFAULT_AUDIO_VISUALIZER.colors.start,
        end: audioVisualizer.colors?.end || DEFAULT_AUDIO_VISUALIZER.colors.end,
      },
      effects: {
        reactive_glow: audioVisualizer.effects?.reactive_glow ?? DEFAULT_AUDIO_VISUALIZER.effects.reactive_glow,
        beat_pulse: audioVisualizer.effects?.beat_pulse ?? DEFAULT_AUDIO_VISUALIZER.effects.beat_pulse,
        mirror_mode: audioVisualizer.effects?.mirror_mode ?? DEFAULT_AUDIO_VISUALIZER.effects.mirror_mode,
      },
    },
    ai_generation: {
      style_guide: (settings.style_guide as string) || DEFAULT_AI_GENERATION.style_guide,
      image_defaults: {
        aspect_ratio: (aiGeneration.image_defaults as Record<string, unknown>)?.aspect_ratio as typeof DEFAULT_AI_GENERATION.image_defaults.aspect_ratio || DEFAULT_AI_GENERATION.image_defaults.aspect_ratio,
        style_preset: (aiGeneration.image_defaults as Record<string, unknown>)?.style_preset as typeof DEFAULT_AI_GENERATION.image_defaults.style_preset || DEFAULT_AI_GENERATION.image_defaults.style_preset,
      },
      content_moderation: {
        family_friendly: (aiGeneration.content_moderation as Record<string, unknown>)?.family_friendly as boolean ?? DEFAULT_AI_GENERATION.content_moderation.family_friendly,
        allow_artistic_nudity: (aiGeneration.content_moderation as Record<string, unknown>)?.allow_artistic_nudity as boolean ?? DEFAULT_AI_GENERATION.content_moderation.allow_artistic_nudity,
      },
    },
  }
}

// =============================================================================
// COMPONENT
// =============================================================================

export default function DesignStudioPage() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { slug } = useParams<{ slug: string }>()
  const { id: ecosystemId, loading: ecosystemLoading, error: ecosystemError } = useEcosystem()

  // Fetch ecosystem data - use slug-based endpoint
  const { data: ecosystemData, isLoading: dataLoading, error: dataError } = useQuery({
    queryKey: ['ecosystem', slug, 'design-settings'],
    queryFn: async () => {
      const response = await api.get(`/api/ecosystems/${slug}`)
      return response.data
    },
    enabled: !!slug && !ecosystemLoading,
  })

  // Save mutation - uses admin endpoint for ecosystem updates
  const saveMutation = useMutation({
    mutationFn: async (updates: DesignSettingsUpdate) => {
      // Build the settings update payload
      const settingsPayload: Record<string, unknown> = {}

      if (updates.theme) {
        settingsPayload.theme = updates.theme
      }
      if (updates.agent_visuals) {
        settingsPayload.agent_visuals = updates.agent_visuals
      }
      if (updates.audio_visualizer) {
        settingsPayload.audio_visualizer = updates.audio_visualizer
      }
      if (updates.ai_generation) {
        settingsPayload.style_guide = updates.ai_generation.style_guide
        settingsPayload.ai_generation = {
          image_defaults: updates.ai_generation.image_defaults,
          content_moderation: updates.ai_generation.content_moderation,
        }
      }
      if (updates.branding?.brand_palette) {
        settingsPayload.brand_palette = updates.branding.brand_palette
      }

      // Update ecosystem settings via admin endpoint (uses ecosystem ID)
      const response = await api.put(`/api/admin/ecosystems/${ecosystemId}`, {
        settings: settingsPayload,
        // Logo and cover are handled separately via their own endpoints
      })

      return response.data
    },
    onSuccess: () => {
      // Invalidate ecosystem queries to refresh data
      queryClient.invalidateQueries({ queryKey: ['ecosystem'] })
      queryClient.invalidateQueries({ queryKey: ['ecosystems'] })
    },
  })

  // Handle save
  const handleSave = useCallback(async (updates: DesignSettingsUpdate) => {
    await saveMutation.mutateAsync(updates)
  }, [saveMutation])

  // Handle back navigation
  const handleBack = useCallback(() => {
    navigate(`/ecosystem/${slug}/settings/ecosystem`)
  }, [navigate, slug])

  // Extract initial settings
  const initialSettings = useMemo(() => {
    return extractDesignSettings(ecosystemData?.data || ecosystemData)
  }, [ecosystemData])

  // Loading state
  if (ecosystemLoading || dataLoading) {
    return (
      <LoadingContainer>
        <LoadingIndicator variant="page" message="Loading design settings..." />
      </LoadingContainer>
    )
  }

  // Error state
  if (ecosystemError || dataError) {
    const errorMessage =
      (typeof ecosystemError === 'string' ? ecosystemError : (ecosystemError as Error | null)?.message) ||
      (typeof dataError === 'string' ? dataError : (dataError as Error)?.message) ||
      'Failed to load design settings'

    return (
      <ErrorContainer>
        <Alert severity="error" sx={{ maxWidth: 500 }}>
          {errorMessage}
        </Alert>
      </ErrorContainer>
    )
  }

  return (
    <DesignStudioProvider initialSettings={initialSettings} onSave={handleSave}>
      <PageContainer>
        <DesignStudioActionBar onBack={handleBack} />
        <ContentContainer>
          <DesignStudioSidebar />
          <DesignStudioPreview />
        </ContentContainer>
      </PageContainer>
    </DesignStudioProvider>
  )
}
