import { useEffect, useMemo } from 'react'
import { useOptionalEcosystem } from '../../EcosystemProvider'
import { useGameTheme } from '../GameThemeProvider'
import { applyPresetToDocument, defaultPreset, getPreset, mergePresetWithOverrides } from './index'
import type { ThemeColorSet, ThemeColors, ThemeEffects, ThemeOverrides, ThemePreset } from './types'
import { useAdminTheme } from './useAdminTheme'
import { darkenColor, hexToRgba, lightenColor, normalizePresetAccessibility } from './utils'
/**
 * Ecosystem Theme Configuration
 *
 * Allows ecosystems to customize the game theme with their own
 * preset selection and color overrides.
 *
 * Theme resolution order:
 * 1. Ecosystem-specific overrides (highest priority)
 * 2. Ecosystem-selected preset
 * 3. Platform default preset (neon)
 */



// =============================================================================
// TYPES
// =============================================================================

/**
 * Ecosystem theme configuration stored in ecosystem.settings.theme
 */
export interface EcosystemThemeConfig {
  /** Preset name to use (e.g., 'neon', 'cozy') */
  preset?: string
  /** Color overrides - extends/replaces preset colors */
  colors?: {
    primary?: Partial<ThemeColorSet>
    secondary?: Partial<ThemeColorSet>
    success?: Partial<ThemeColorSet>
    danger?: Partial<ThemeColorSet>
    warning?: Partial<ThemeColorSet>
    info?: Partial<ThemeColorSet>
  }
  /** Effect overrides */
  effects?: Partial<ThemeEffects>
}

/**
 * Brand palette from ecosystem (legacy format)
 */
interface LegacyBrandPalette {
  primary?: string | null
  secondary?: string | null
}

/**
 * Return type for useEcosystemTheme hook
 */
export interface UseEcosystemThemeReturn {
  /** The resolved preset (with overrides applied) */
  resolvedPreset: ThemePreset
  /** The base preset name */
  basePresetName: string
  /** Whether ecosystem has custom theme config */
  hasEcosystemTheme: boolean
  /** Whether theme is inherited from parent ecosystem */
  isInherited: boolean
  /** Source ecosystem slug if inherited */
  inheritedFrom?: string
  /** Raw ecosystem theme config */
  themeConfig: EcosystemThemeConfig | null
}

// =============================================================================
// UTILITIES
// =============================================================================

/**
 * Convert legacy brand palette to theme color overrides
 */
function brandPaletteToColorOverrides(
  brandPalette: LegacyBrandPalette | null | undefined
): ThemeOverrides['colors'] | undefined {
  if (!brandPalette) return undefined

  const overrides: ThemeOverrides['colors'] = {}

  if (brandPalette.primary) {
    overrides.primary = {
      base: brandPalette.primary,
      // Generate derived colors from base
      dim: adjustBrightness(brandPalette.primary, -20),
      light: adjustBrightness(brandPalette.primary, 15),
      glow: hexToRgba(brandPalette.primary, 0.4),
    }
  }

  if (brandPalette.secondary) {
    overrides.secondary = {
      base: brandPalette.secondary,
      dim: adjustBrightness(brandPalette.secondary, -20),
      light: adjustBrightness(brandPalette.secondary, 15),
      glow: hexToRgba(brandPalette.secondary, 0.4),
    }
  }

  return Object.keys(overrides).length > 0 ? overrides : undefined
}

function adjustBrightness(hex: string, percent: number): string {
  return percent >= 0 ? lightenColor(hex, Math.abs(percent) / 100) : darkenColor(hex, Math.abs(percent) / 100)
}

/**
 * Resolve ecosystem theme to a final preset
 *
 * @param themeConfig - Ecosystem's theme configuration
 * @param brandPalette - Legacy brand palette from ecosystem
 * @param fallbackPreset - Optional fallback preset (e.g., admin theme). Defaults to hardcoded default.
 */
export function resolveEcosystemTheme(
  themeConfig: EcosystemThemeConfig | null | undefined,
  brandPalette: LegacyBrandPalette | null | undefined,
  fallbackPreset?: ThemePreset
): ThemePreset {
  // Use the provided fallback (e.g., admin theme) or the hardcoded default
  const baseDefault = fallbackPreset || defaultPreset

  // Start with the selected preset or fallback to default
  const basePreset = themeConfig?.preset
    ? getPreset(themeConfig.preset) || baseDefault
    : baseDefault

  // Build overrides from theme config and brand palette
  const overrides: ThemeOverrides = {}

  // Apply brand palette colors (legacy support)
  const brandColorOverrides = brandPaletteToColorOverrides(brandPalette)
  if (brandColorOverrides) {
    overrides.colors = brandColorOverrides
  }

  // Apply explicit theme config colors (takes precedence)
  if (themeConfig?.colors) {
    overrides.colors = {
      ...overrides.colors,
      ...themeConfig.colors,
    }
  }

  // Apply effect overrides
  if (themeConfig?.effects) {
    overrides.effects = themeConfig.effects
  }

  // Merge and return
  return normalizePresetAccessibility(mergePresetWithOverrides(basePreset, overrides))
}

// =============================================================================
// HOOK
// =============================================================================

/**
 * Hook to get and apply ecosystem-specific theme
 *
 * Usage:
 * ```tsx
 * function EcosystemPage() {
 *   const { resolvedPreset, hasEcosystemTheme } = useEcosystemTheme()
 *
 *   return (
 *     <GameThemeProvider preset={resolvedPreset}>
 *       <Content />
 *     </GameThemeProvider>
 *   )
 * }
 * ```
 */
export function useEcosystemTheme(): UseEcosystemThemeReturn {
  const ecosystem = useOptionalEcosystem()
  const { setPreset } = useGameTheme()
  const { adminPreset } = useAdminTheme()

  // Extract theme config from ecosystem settings
  const themeConfig = useMemo<EcosystemThemeConfig | null>(() => {
    if (!ecosystem?.settings?.theme) return null
    return ecosystem.settings.theme as EcosystemThemeConfig
  }, [ecosystem?.settings?.theme])

  // Extract legacy brand palette
  const brandPalette = useMemo<LegacyBrandPalette | null>(() => {
    // Check both locations for brand palette
    const palette = ecosystem?.brand_palette || ecosystem?.settings?.brand_palette
    if (!palette) return null
    return palette as LegacyBrandPalette
  }, [ecosystem?.brand_palette, ecosystem?.settings?.brand_palette])

  // Resolve the final preset with admin theme as fallback
  // Cascades: Ecosystem theme → Admin theme → Hardcoded default
  const resolvedPreset = useMemo(() => {
    return resolveEcosystemTheme(themeConfig, brandPalette, adminPreset)
  }, [themeConfig, brandPalette, adminPreset])

  // Determine base preset name
  const basePresetName = useMemo(() => {
    if (themeConfig?.preset) {
      const preset = getPreset(themeConfig.preset)
      return preset?.name || defaultPreset.name
    }
    return defaultPreset.name
  }, [themeConfig?.preset])

  // Check if ecosystem has custom theming
  const hasEcosystemTheme = useMemo(() => {
    return !!(themeConfig || brandPalette)
  }, [themeConfig, brandPalette])

  // Check inheritance
  const isInherited = ecosystem?.brand_palette_inherited ?? false
  const inheritedFrom = ecosystem?.brand_palette_source ?? undefined

  // Apply the resolved preset when it changes
  useEffect(() => {
    if (hasEcosystemTheme) {
      setPreset(resolvedPreset)
      applyPresetToDocument(resolvedPreset)
    }
  }, [resolvedPreset, hasEcosystemTheme, setPreset])

  return {
    resolvedPreset,
    basePresetName,
    hasEcosystemTheme,
    isInherited,
    inheritedFrom,
    themeConfig,
  }
}

/**
 * Hook to apply ecosystem theme automatically
 *
 * Use this in layout components that should automatically apply
 * the ecosystem's theme when rendered.
 *
 * Usage:
 * ```tsx
 * function EcosystemLayout() {
 *   useApplyEcosystemTheme()
 *   return <Outlet />
 * }
 * ```
 */
export function useApplyEcosystemTheme(): void {
  const { resolvedPreset, hasEcosystemTheme } = useEcosystemTheme()

  useEffect(() => {
    if (hasEcosystemTheme) {
      applyPresetToDocument(resolvedPreset)
    }

    // Cleanup: restore default preset when unmounting
    return () => {
      applyPresetToDocument(defaultPreset)
    }
  }, [resolvedPreset, hasEcosystemTheme])
}

export default useEcosystemTheme
