
/**
 * Game Theme System
 *
 * Centralized theme management for game-styled components.
 *
 * Usage:
 * ```tsx
 * import { neonPreset, applyPresetToDocument } from './theme'
 *
 * // Apply a preset
 * applyPresetToDocument(neonPreset)
 *
 * // Or use with GameThemeProvider
 * <GameThemeProvider preset={neonPreset}>
 *   <App />
 * </GameThemeProvider>
 * ```
 */

// Types
export type {
  ThemePreset,
  ThemeOverrides,
  ThemeColors,
  ThemeColorSet,
  ThemeSurfaces,
  ThemeBorders,
  ThemeText,
  ThemeTypography,
  ThemeEffects,
  ThemeButtonVariants,
  ButtonVariantColors,
  ThemeCSSVariables,
  GlowIntensity,
  BorderStyle,
  AnimationSpeed,
} from './types'

// Presets
export {
  // Individual presets
  neonPreset,
  cozyPreset,
  midnightPreset,
  forestPreset,
  sunsetPreset,
  oceanPreset,
  rosePreset,
  terminalPreset,
  minimalPreset,
  auroraPreset,
  // Default
  defaultPreset,
  // Registry and utilities
  presetRegistry,
  presetCategories,
  getPreset,
  getPresetNames,
  getAllPresets,
  getPresetsByCategory,
} from './presets'

// Hooks
export { useGameThemePreset } from './useGameThemePreset'
export type { UseGameThemePresetReturn } from './useGameThemePreset'

// Ecosystem Theme
export {
  useEcosystemTheme,
  useApplyEcosystemTheme,
  resolveEcosystemTheme,
} from './ecosystemTheme'
export type {
  EcosystemThemeConfig,
  UseEcosystemThemeReturn,
} from './ecosystemTheme'

// Admin Theme (site-wide default)
export { useAdminTheme } from './useAdminTheme'
export type { UseAdminThemeReturn } from './useAdminTheme'

// Utilities
export {
  presetToCSSVariables,
  applyPresetToDocument,
  clearPresetFromDocument,
  mergePresetWithOverrides,
  hexToRgba,
  darkenColor,
  lightenColor,
  generateColorSet,
  getContrastRatio,
  getReadableTextColor,
  ensureTextContrast,
  normalizePresetAccessibility,
  getButtonVariantColors,
} from './utils'
