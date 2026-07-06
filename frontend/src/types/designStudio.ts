/**
 * Design Studio Type Definitions
 *
 * Unified types for ecosystem visual identity configuration including
 * branding, theming, agent visuals, audio, and AI generation settings.
 */

import type { ThemePreset, ThemeColors, ThemeSurfaces, ThemeEffects, ThemeTypography } from '../components/game/theme/types'

// =============================================================================
// BRANDING CONFIGURATION
// =============================================================================

export interface BrandPalette {
  primary: string
  secondary: string
  accent: string
}

export interface BrandingConfig {
  logo_url: string | null
  cover_photo_url: string | null
  brand_palette: BrandPalette
}

export interface GenerationStatus {
  execution_id: string
  status: 'pending' | 'running' | 'completed' | 'failed'
  error?: string
}

export interface BrandingGenerationState {
  logo?: GenerationStatus
  cover?: GenerationStatus
}

// =============================================================================
// THEME CONFIGURATION
// =============================================================================

export interface ThemeConfig {
  /** Selected preset name */
  preset: string
  /** Color overrides (partial) */
  colors?: Partial<{
    [K in keyof ThemeColors]: Partial<ThemeColors[K]>
  }>
  /** Surface overrides */
  surfaces?: Partial<ThemeSurfaces>
  /** Effect overrides */
  effects?: Partial<ThemeEffects>
  /** Typography overrides */
  typography?: Partial<ThemeTypography>
}

// =============================================================================
// AGENT VISUALS CONFIGURATION
// =============================================================================

export type AvatarType = 'sprite' | 'wireframe' | 'image' | 'live2d'
export type AvatarGenerationStyle = 'anime' | 'realistic' | 'pixel' | 'abstract' | 'corporate'
export type PlaceholderEffect = 'shimmer' | 'pulse' | 'glow' | 'fade' | 'static' | 'wireframe'
export type AvatarBorderStyle = 'none' | 'solid' | 'glow' | 'animated'

export interface AgentVisualsConfig {
  default_avatar: {
    type: AvatarType
    generation_style: AvatarGenerationStyle
    placeholder_effect: PlaceholderEffect
  }
  avatar_border: {
    style: AvatarBorderStyle
    color: string | 'primary' | 'secondary'
    width: number
  }
  status_indicators: {
    show_online: boolean
    show_typing: boolean
    show_activity: boolean
  }
  self_design: {
    enabled: boolean
    require_approval: boolean
  }
}

// =============================================================================
// AUDIO VISUALIZER CONFIGURATION
// =============================================================================

export type VisualizerType = 'bars' | 'waveform' | 'radial' | 'circular' | 'particles'
export type VisualizerColorMode = 'solid' | 'gradient' | 'rainbow' | 'theme'

export interface AudioVisualizerConfig {
  type: VisualizerType
  colors: {
    mode: VisualizerColorMode
    start: string
    end?: string
  }
  effects: {
    reactive_glow: boolean
    beat_pulse: boolean
    mirror_mode: boolean
  }
}

// =============================================================================
// AI GENERATION CONFIGURATION
// =============================================================================

export type AspectRatio = '1:1' | '16:9' | '4:3' | '9:16'
export type StylePreset = 'photographic' | 'artistic' | 'anime' | 'digital-art'

export interface AIGenerationConfig {
  style_guide: string
  image_defaults: {
    aspect_ratio: AspectRatio
    style_preset: StylePreset
  }
  content_moderation: {
    family_friendly: boolean
    allow_artistic_nudity: boolean
  }
}

// =============================================================================
// UNIFIED DESIGN SETTINGS
// =============================================================================

export interface DesignSettings {
  branding: BrandingConfig
  theme: ThemeConfig
  agent_visuals: AgentVisualsConfig
  audio_visualizer: AudioVisualizerConfig
  ai_generation: AIGenerationConfig
}

// =============================================================================
// DESIGN STUDIO STATE
// =============================================================================

export type DesignSection = 'branding' | 'theme' | 'agent-visuals' | 'audio-media' | 'ai-generation'
export type PreviewTab = 'page' | 'components' | 'agent' | 'audio'

export interface DesignStudioState {
  /** Current draft settings being edited */
  draft: DesignSettings
  /** Original settings (for reset/comparison) */
  original: DesignSettings
  /** Whether any changes have been made */
  isDirty: boolean
  /** Currently expanded section in sidebar */
  activeSection: DesignSection | null
  /** Currently active preview tab */
  previewTab: PreviewTab
  /** Generation status for branding assets */
  generationState: BrandingGenerationState
  /** Whether save is in progress */
  isSaving: boolean
  /** Computed CSS variables from draft theme */
  cssVariables: Record<string, string>
}

// =============================================================================
// API TYPES
// =============================================================================

export interface DesignSettingsUpdate {
  branding?: Partial<BrandingConfig>
  theme?: Partial<ThemeConfig>
  agent_visuals?: Partial<AgentVisualsConfig>
  audio_visualizer?: Partial<AudioVisualizerConfig>
  ai_generation?: Partial<AIGenerationConfig>
}

// =============================================================================
// DEFAULT VALUES
// =============================================================================

export const DEFAULT_BRAND_PALETTE: BrandPalette = {
  primary: '#7dcfff',
  secondary: '#bb9af7',
  accent: '#9ece6a',
}

export const DEFAULT_BRANDING: BrandingConfig = {
  logo_url: null,
  cover_photo_url: null,
  brand_palette: DEFAULT_BRAND_PALETTE,
}

export const DEFAULT_THEME: ThemeConfig = {
  preset: 'neon',
}

export const DEFAULT_AGENT_VISUALS: AgentVisualsConfig = {
  default_avatar: {
    type: 'image',
    generation_style: 'anime',
    placeholder_effect: 'shimmer',
  },
  avatar_border: {
    style: 'glow',
    color: 'primary',
    width: 2,
  },
  status_indicators: {
    show_online: true,
    show_typing: true,
    show_activity: true,
  },
  self_design: {
    enabled: true,
    require_approval: false,
  },
}

export const DEFAULT_AUDIO_VISUALIZER: AudioVisualizerConfig = {
  type: 'bars',
  colors: {
    mode: 'gradient',
    start: '#7dcfff',
    end: '#bb9af7',
  },
  effects: {
    reactive_glow: true,
    beat_pulse: true,
    mirror_mode: false,
  },
}

export const DEFAULT_AI_GENERATION: AIGenerationConfig = {
  style_guide: '',
  image_defaults: {
    aspect_ratio: '16:9',
    style_preset: 'digital-art',
  },
  content_moderation: {
    family_friendly: true,
    allow_artistic_nudity: false,
  },
}

export const DEFAULT_DESIGN_SETTINGS: DesignSettings = {
  branding: DEFAULT_BRANDING,
  theme: DEFAULT_THEME,
  agent_visuals: DEFAULT_AGENT_VISUALS,
  audio_visualizer: DEFAULT_AUDIO_VISUALIZER,
  ai_generation: DEFAULT_AI_GENERATION,
}
