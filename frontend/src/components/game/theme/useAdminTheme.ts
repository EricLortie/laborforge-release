import { useQuery } from '@tanstack/react-query'
import { useMemo } from 'react'
import { api } from '../../../api'
import { defaultPreset, getPreset } from './presets'
import type { ThemePreset } from './types'
import {
  darkenColor,
  hexToRgba,
  lightenColor,
  mergePresetWithOverrides,
  normalizePresetAccessibility,
} from './utils'
/**
 * Admin Theme Hook
 *
 * Fetches the admin ecosystem's theme configuration to use as the
 * site-wide default. This enables the admin ecosystem to control
 * the platform's default look and feel.
 *
 * Theme cascading hierarchy:
 * 1. Component/Agent-specific overrides (highest)
 * 2. Ecosystem theme config
 * 3. Admin ecosystem theme config (site default)
 * 4. Hardcoded default preset (neon)
 */

interface AdminEcosystemThemeConfig {
  preset?: string
  colors?: {
    primary?: { base?: string; dim?: string; glow?: string; light?: string }
    secondary?: { base?: string; dim?: string; glow?: string; light?: string }
    success?: { base?: string; dim?: string; glow?: string; light?: string }
    danger?: { base?: string; dim?: string; glow?: string; light?: string }
    warning?: { base?: string; dim?: string; glow?: string; light?: string }
    info?: { base?: string; dim?: string; glow?: string; light?: string }
  }
  effects?: {
    glowIntensity?: 'none' | 'low' | 'medium' | 'high'
    borderStyle?: 'sharp' | 'rounded' | 'pill'
    animationSpeed?: 'slow' | 'normal' | 'fast'
    enableBackdropBlur?: boolean
    enableAnimatedBorders?: boolean
    enableScanlines?: boolean
  }
}

interface AdminEcosystemResponse {
  id: number
  slug: string
  name: string
  settings?: {
    theme?: AdminEcosystemThemeConfig
  }
  brand_palette?: {
    primary?: string | null
    secondary?: string | null
  } | null
}

export interface UseAdminThemeReturn {
  /** The resolved admin theme preset */
  adminPreset: ThemePreset
  /** Whether the admin theme is still loading */
  isLoading: boolean
  /** Whether admin theme was successfully loaded */
  hasAdminTheme: boolean
  /** Raw theme config from admin ecosystem */
  themeConfig: AdminEcosystemThemeConfig | null
}

/**
 * Resolve admin ecosystem theme to a ThemePreset
 */
function resolveAdminTheme(
  themeConfig: AdminEcosystemThemeConfig | null | undefined,
  brandPalette: { primary?: string | null; secondary?: string | null } | null | undefined
): ThemePreset {
  // Start with the selected preset or default
  const basePreset = themeConfig?.preset
    ? getPreset(themeConfig.preset) || defaultPreset
    : defaultPreset

  // Build overrides
  const overrides: any = {}

  // Apply brand palette colors (legacy support)
  if (brandPalette?.primary) {
    overrides.colors = overrides.colors || {}
    overrides.colors.primary = {
      base: brandPalette.primary,
      dim: adjustBrightness(brandPalette.primary, -20),
      light: adjustBrightness(brandPalette.primary, 15),
      glow: hexToRgba(brandPalette.primary, 0.4),
    }
  }
  if (brandPalette?.secondary) {
    overrides.colors = overrides.colors || {}
    overrides.colors.secondary = {
      base: brandPalette.secondary,
      dim: adjustBrightness(brandPalette.secondary, -20),
      light: adjustBrightness(brandPalette.secondary, 15),
      glow: hexToRgba(brandPalette.secondary, 0.4),
    }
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

  return normalizePresetAccessibility(mergePresetWithOverrides(basePreset, overrides))
}

function adjustBrightness(hex: string, percent: number): string {
  return percent >= 0 ? lightenColor(hex, Math.abs(percent) / 100) : darkenColor(hex, Math.abs(percent) / 100)
}

/**
 * Hook to fetch and resolve admin ecosystem's theme.
 * Use this at the app root level to get the site-wide default theme.
 */
export function useAdminTheme(): UseAdminThemeReturn {
  // Fetch admin ecosystem's public data
  const { data: adminEcosystem, isLoading } = useQuery<AdminEcosystemResponse>({
    queryKey: ['admin-ecosystem-theme'],
    queryFn: async () => {
      const resp = await api.get('/api/public/ecosystems/admin')
      return resp.data
    },
    staleTime: 5 * 60 * 1000, // 5 minutes - admin theme doesn't change often
    retry: 1,
  })

  const themeConfig = useMemo(() => {
    return (adminEcosystem?.settings?.theme as AdminEcosystemThemeConfig) || null
  }, [adminEcosystem?.settings?.theme])

  const brandPalette = useMemo(() => {
    return adminEcosystem?.brand_palette || null
  }, [adminEcosystem?.brand_palette])

  const adminPreset = useMemo(() => {
    return resolveAdminTheme(themeConfig, brandPalette)
  }, [themeConfig, brandPalette])

  const hasAdminTheme = useMemo(() => {
    return !!(themeConfig || brandPalette)
  }, [themeConfig, brandPalette])

  return {
    adminPreset,
    isLoading,
    hasAdminTheme,
    themeConfig,
  }
}

export default useAdminTheme
