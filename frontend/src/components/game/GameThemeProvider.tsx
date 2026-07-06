import React, { createContext, useContext, useMemo } from 'react'
import { GlobalGameStyles, GlobalGameStylesProps } from './GlobalGameStyles'
import {
  applyPresetToDocument,
  defaultPreset,
  generateColorSet,
  mergePresetWithOverrides,
  normalizePresetAccessibility,
} from './theme'
import type { ThemeOverrides, ThemePreset } from './theme'
/**
 * GameThemeProvider Component
 *
 * Provides game UI theming and global styles for the application.
 * Can be used alongside MUI's ThemeProvider to layer game styling
 * on top of the existing theme system.
 *
 * Features:
 * - Injects global game CSS variables and keyframes via presets
 * - Provides game theme context for component-level theming
 * - Supports ecosystem brand palette integration
 * - Supports theme preset switching
 * - Agent accessibility data attributes for programmatic control
 */



// =============================================================================
// TYPES
// =============================================================================

// Legacy interface for backward compatibility
export interface GameThemeColors {
  primary: string
  primaryDim: string
  primaryGlow: string
  secondary: string
  secondaryDim: string
  secondaryGlow: string
  success: string
  danger: string
  warning: string
}

export interface GameThemeConfig {
  /** Current theme preset */
  preset: ThemePreset
  /** Legacy: Primary accent color for glow effects */
  colors: GameThemeColors
  /** Enable animated borders */
  enableAnimatedBorders: boolean
  /** Enable glow effects */
  enableGlowEffects: boolean
  /** Enable backdrop blur (glassmorphism) */
  enableBackdropBlur: boolean
  /** Enable reduced motion for accessibility */
  reducedMotion: boolean
  /** Enable scanlines retro effect */
  enableScanlines: boolean
}

export interface GameThemeContextValue {
  config: GameThemeConfig
  preset: ThemePreset
  updateConfig: (updates: Partial<GameThemeConfig>) => void
  setPreset: (preset: ThemePreset) => void
  applyOverrides: (overrides: ThemeOverrides) => void
}

// =============================================================================
// DEFAULTS
// =============================================================================

// Extract legacy colors from default preset for backward compatibility
const defaultGameThemeColors: GameThemeColors = {
  primary: defaultPreset.colors.primary.base,
  primaryDim: defaultPreset.colors.primary.dim,
  primaryGlow: defaultPreset.colors.primary.glow,
  secondary: defaultPreset.colors.secondary.base,
  secondaryDim: defaultPreset.colors.secondary.dim,
  secondaryGlow: defaultPreset.colors.secondary.glow,
  success: defaultPreset.colors.success.base,
  danger: defaultPreset.colors.danger.base,
  warning: defaultPreset.colors.warning.base,
}

const defaultGameThemeConfig: GameThemeConfig = {
  preset: defaultPreset,
  colors: defaultGameThemeColors,
  enableAnimatedBorders: defaultPreset.effects.enableAnimatedBorders,
  enableGlowEffects: defaultPreset.effects.glowIntensity !== 'none',
  enableBackdropBlur: defaultPreset.effects.enableBackdropBlur,
  reducedMotion: false,
  enableScanlines: defaultPreset.effects.enableScanlines,
}

// =============================================================================
// CONTEXT
// =============================================================================

const GameThemeContext = createContext<GameThemeContextValue | null>(null)

export function useGameTheme(): GameThemeContextValue {
  const context = useContext(GameThemeContext)
  if (!context) {
    // Return default config if not in provider (graceful fallback)
    return {
      config: defaultGameThemeConfig,
      preset: defaultPreset,
      updateConfig: () => {
        console.warn('useGameTheme: No GameThemeProvider found, updates ignored')
      },
      setPreset: () => {
        console.warn('useGameTheme: No GameThemeProvider found, preset change ignored')
      },
      applyOverrides: () => {
        console.warn('useGameTheme: No GameThemeProvider found, overrides ignored')
      },
    }
  }
  return context
}

// =============================================================================
// HELPER: Convert brand palette to game colors
// =============================================================================

export interface BrandPalette {
  primary?: string | null
  secondary?: string | null
  accent?: string | null
  background?: string | null
}

function hexToRgba(hex: string, alpha: number): string {
  const result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex)
  if (!result) return `rgba(0, 240, 255, ${alpha})`
  const r = parseInt(result[1], 16)
  const g = parseInt(result[2], 16)
  const b = parseInt(result[3], 16)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

function darkenColor(hex: string, factor: number = 0.3): string {
  const result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex)
  if (!result) return hex
  const r = Math.round(parseInt(result[1], 16) * (1 - factor))
  const g = Math.round(parseInt(result[2], 16) * (1 - factor))
  const b = Math.round(parseInt(result[3], 16) * (1 - factor))
  return `#${r.toString(16).padStart(2, '0')}${g.toString(16).padStart(2, '0')}${b.toString(16).padStart(2, '0')}`
}

export function brandPaletteToGameColors(brandPalette?: BrandPalette | null): GameThemeColors {
  if (!brandPalette?.primary) {
    return defaultGameThemeColors
  }

  const primary = brandPalette.primary
  const secondary = brandPalette.secondary || brandPalette.accent || '#ff00ff'

  return {
    primary,
    primaryDim: darkenColor(primary),
    primaryGlow: hexToRgba(primary, 0.4),
    secondary,
    secondaryDim: darkenColor(secondary),
    secondaryGlow: hexToRgba(secondary, 0.4),
    success: '#00ff88',
    danger: '#ff3366',
    warning: '#ffaa00',
  }
}

// =============================================================================
// PROVIDER
// =============================================================================

export interface GameThemeProviderProps extends Omit<GlobalGameStylesProps, 'enableScanlines'> {
  children: React.ReactNode
  /** Initial configuration */
  config?: Partial<GameThemeConfig>
  /** Brand palette from ecosystem (will be converted to game colors) */
  brandPalette?: BrandPalette | null
  /** Initial theme preset */
  preset?: ThemePreset
}

export function GameThemeProvider({
  children,
  config: initialConfig,
  brandPalette,
  preset: initialPreset,
  enableGameMode = true,
}: GameThemeProviderProps) {
  // Track the current preset
  const [currentPreset, setCurrentPreset] = React.useState<ThemePreset>(
    normalizePresetAccessibility(initialPreset || defaultPreset)
  )

  // Merge config with brand palette colors
  const [config, setConfig] = React.useState<GameThemeConfig>(() => {
    const colors = brandPalette
      ? brandPaletteToGameColors(brandPalette)
      : initialConfig?.colors || defaultGameThemeColors

    return {
      ...defaultGameThemeConfig,
      ...initialConfig,
      preset: initialPreset || defaultPreset,
      colors,
    }
  })

  // Update colors when brand palette changes
  React.useEffect(() => {
    if (brandPalette) {
      setConfig((prev) => ({
        ...prev,
        colors: brandPaletteToGameColors(brandPalette),
      }))
    }
  }, [brandPalette])

  // Check for reduced motion preference
  React.useEffect(() => {
    const mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    const handleChange = (e: MediaQueryListEvent) => {
      setConfig((prev) => ({ ...prev, reducedMotion: e.matches }))
    }

    setConfig((prev) => ({ ...prev, reducedMotion: mediaQuery.matches }))
    mediaQuery.addEventListener('change', handleChange)

    return () => mediaQuery.removeEventListener('change', handleChange)
  }, [])

  const updateConfig = React.useCallback((updates: Partial<GameThemeConfig>) => {
    setConfig((prev) => ({ ...prev, ...updates }))
  }, [])

  // Set a new preset and update config
  const setPreset = React.useCallback((preset: ThemePreset) => {
    const normalizedPreset = normalizePresetAccessibility(preset)
    setCurrentPreset(normalizedPreset)
    setConfig((prev) => ({
      ...prev,
      preset: normalizedPreset,
      // Update legacy colors from new preset
      colors: {
        primary: normalizedPreset.colors.primary.base,
        primaryDim: normalizedPreset.colors.primary.dim,
        primaryGlow: normalizedPreset.colors.primary.glow,
        secondary: normalizedPreset.colors.secondary.base,
        secondaryDim: normalizedPreset.colors.secondary.dim,
        secondaryGlow: normalizedPreset.colors.secondary.glow,
        success: normalizedPreset.colors.success.base,
        danger: normalizedPreset.colors.danger.base,
        warning: normalizedPreset.colors.warning.base,
      },
    }))
  }, [])

  // Apply overrides to the current preset
  const applyOverrides = React.useCallback((overrides: ThemeOverrides) => {
    const mergedPreset = mergePresetWithOverrides(currentPreset, overrides)
    setPreset(mergedPreset)
  }, [currentPreset, setPreset])

  // Apply preset CSS variables to document when preset changes
  React.useEffect(() => {
    applyPresetToDocument(currentPreset)
  }, [currentPreset])

  const contextValue = useMemo(
    () => ({
      config,
      preset: currentPreset,
      updateConfig,
      setPreset,
      applyOverrides,
    }),
    [config, currentPreset, updateConfig, setPreset, applyOverrides]
  )

  // Legacy CSS variable injection for brand palette overrides
  // This runs after applyPresetToDocument to allow brand overrides
  React.useEffect(() => {
    if (brandPalette) {
      const root = document.documentElement
      const { colors } = config

      root.style.setProperty('--game-primary', colors.primary)
      root.style.setProperty('--game-primary-dim', colors.primaryDim)
      root.style.setProperty('--game-primary-glow', colors.primaryGlow)
      root.style.setProperty('--game-secondary', colors.secondary)
      root.style.setProperty('--game-secondary-dim', colors.secondaryDim)
      root.style.setProperty('--game-secondary-glow', colors.secondaryGlow)
      root.style.setProperty('--game-success', colors.success)
      root.style.setProperty('--game-danger', colors.danger)
      root.style.setProperty('--game-warning', colors.warning)
    }
  }, [brandPalette, config.colors])

  return (
    <GameThemeContext.Provider value={contextValue}>
      <GlobalGameStyles
        enableGameMode={enableGameMode}
        enableScanlines={config.enableScanlines}
        preset={currentPreset}
      />
      {children}
    </GameThemeContext.Provider>
  )
}

export default GameThemeProvider
