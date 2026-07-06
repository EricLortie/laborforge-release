import type { Theme as MuiTheme } from '@mui/material'
import type { ComponentTokens } from './tokens/components'
import type { SemanticTheme } from './tokens/semantic'
/**
 * Theme Types
 *
 * TypeScript definitions for the complete theming system.
 */



// =============================================================================
// THEME PRESET CONFIGURATION
// =============================================================================

export interface ThemePresetConfig {
  // Metadata
  id: string
  name: string
  description: string

  // Effect levels (can be adjusted per ecosystem)
  effects: {
    glowIntensity: 'none' | 'subtle' | 'medium' | 'intense'
    blurIntensity: 'none' | 'subtle' | 'medium' | 'heavy'
    particlesEnabled: boolean
    animationSpeed: 'slow' | 'normal' | 'fast'
  }

  // Background configuration
  background: {
    type: 'solid' | 'gradient' | 'pattern' | 'animated'
    config: Record<string, unknown>
  }
}

// =============================================================================
// COMPLETE GAME THEME
// =============================================================================

export interface GameTheme {
  // Mode
  mode: 'dark' | 'light'

  // Preset info
  preset: ThemePresetConfig

  // Token layers
  semantic: SemanticTheme
  components: ComponentTokens

  // MUI theme (for compatibility)
  mui: MuiTheme

  // CSS variables map
  cssVariables: Record<string, string>
}

// =============================================================================
// THEME CUSTOMIZATION (per-ecosystem overrides)
// =============================================================================

export interface ThemeCustomization {
  // Color overrides
  colors?: {
    primary?: string
    secondary?: string
    accent?: string
  }

  // Effect overrides
  effects?: {
    glowIntensity?: 'none' | 'subtle' | 'medium' | 'intense'
    blurIntensity?: 'none' | 'subtle' | 'medium' | 'heavy'
    particlesEnabled?: boolean
    animationSpeed?: 'slow' | 'normal' | 'fast'
  }

  // Typography overrides
  typography?: {
    headingFont?: string
    bodyFont?: string
  }

  // Custom CSS (escape hatch)
  customCSS?: string
}

// =============================================================================
// THEME CONTEXT VALUE
// =============================================================================

export interface GameThemeContextValue {
  // Current theme
  theme: GameTheme

  // Mode controls
  mode: 'dark' | 'light'
  setMode: (mode: 'dark' | 'light') => void
  toggleMode: () => void

  // Preset controls
  presetId: string
  setPreset: (presetId: string) => void

  // Customization controls
  customization: ThemeCustomization | null
  setCustomization: (customization: ThemeCustomization | null) => void

  // Effect controls (quick toggles)
  setGlowIntensity: (intensity: 'none' | 'subtle' | 'medium' | 'intense') => void
  setParticlesEnabled: (enabled: boolean) => void

  // Reduced motion preference
  prefersReducedMotion: boolean
}

// =============================================================================
// AVAILABLE PRESETS
// =============================================================================

export const PRESET_IDS = [
  'cyber-neon',
  'dark-fantasy',
  'sci-fi-clean',
  'retro-arcade',
  'professional',
] as const

export type PresetId = typeof PRESET_IDS[number]
