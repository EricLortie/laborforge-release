
/**
 * Theme System Index
 *
 * Exports the complete theming system including tokens, types, and generators.
 */

// Token layers
export * from './tokens'

// Types
export * from './types'

// Theme generator
export {
  generateTheme,
  generateCSSVariables,
  generateMuiTheme,
  injectCSSVariables,
  generateCSSString,
  themePresets,
  PRESETS,
  cyberNeonPreset,
  professionalPreset,
  type ThemePresetId,
  type GenerateThemeOptions,
} from './generator'

// Note: GameThemeProvider is exported from 'components/game' (the active implementation)
// This module focuses on theme generation and tokens only
