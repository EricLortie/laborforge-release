import type { ThemePreset } from '../types'
import { auroraPreset } from './aurora'
import { cozyPreset } from './cozy'
import { forestPreset } from './forest'
import { forgePreset } from './forge'
import { midnightPreset } from './midnight'
import { minimalPreset } from './minimal'
import { neonPreset } from './neon'
import { oceanPreset } from './ocean'
import { rosePreset } from './rose'
import { sunsetPreset } from './sunset'
import { terminalPreset } from './terminal'
/**
 * Theme Presets Index
 *
 * Export all available theme presets and the default preset.
 *
 * Available presets by category:
 *
 * Platform/Signature:
 *   - forge: Calmer cinematic LaborForge signature theme (default)
 *
 * Cyberpunk/Tech:
 *   - neon: Bright cyan cyberpunk aesthetic
 *   - terminal: Classic green-on-black hacker vibes
 *
 * Elegant/Professional:
 *   - midnight: Deep purple elegance
 *   - minimal: Clean grayscale, no frills
 *
 * Warm/Inviting:
 *   - cozy: Amber warmth, comfortable
 *   - sunset: Energetic orange/coral
 *
 * Nature-Inspired:
 *   - forest: Calming greens, organic
 *   - ocean: Deep blue serenity
 *
 * Creative/Expressive:
 *   - rose: Soft pink elegance
 *   - aurora: Ethereal northern lights
 */

// Individual exports
export { neonPreset } from './neon'
export { cozyPreset } from './cozy'
export { midnightPreset } from './midnight'
export { forestPreset } from './forest'
export { forgePreset } from './forge'
export { sunsetPreset } from './sunset'
export { oceanPreset } from './ocean'
export { rosePreset } from './rose'
export { terminalPreset } from './terminal'
export { minimalPreset } from './minimal'
export { auroraPreset } from './aurora'

// Re-export default
export { forgePreset as defaultPreset } from './forge'

// Preset registry for dynamic loading
export const presetRegistry: Record<string, ThemePreset> = {
  // Platform signature
  forge: forgePreset,

  // Cyberpunk/Tech
  neon: neonPreset,
  terminal: terminalPreset,

  // Elegant/Professional
  midnight: midnightPreset,
  minimal: minimalPreset,

  // Warm/Inviting
  cozy: cozyPreset,
  sunset: sunsetPreset,

  // Nature-Inspired
  forest: forestPreset,
  ocean: oceanPreset,

  // Creative/Expressive
  rose: rosePreset,
  aurora: auroraPreset,
}

/**
 * Get a preset by name
 */
export function getPreset(name: string): ThemePreset | undefined {
  return presetRegistry[name]
}

/**
 * Get all available preset names
 */
export function getPresetNames(): string[] {
  return Object.keys(presetRegistry)
}

/**
 * Get all presets as an array with metadata
 */
export function getAllPresets(): Array<{
  name: string
  displayName: string
  description?: string
  preset: ThemePreset
}> {
  return Object.entries(presetRegistry).map(([name, preset]) => ({
    name,
    displayName: preset.displayName,
    description: preset.description,
    preset,
  }))
}

/**
 * Preset categories for organization in UI
 */
export const presetCategories = {
  'Platform/Signature': ['forge'],
  'Cyberpunk/Tech': ['neon', 'terminal'],
  'Elegant/Professional': ['midnight', 'minimal'],
  'Warm/Inviting': ['cozy', 'sunset'],
  'Nature-Inspired': ['forest', 'ocean'],
  'Creative/Expressive': ['rose', 'aurora'],
} as const

/**
 * Get presets organized by category
 */
export function getPresetsByCategory(): Record<string, ThemePreset[]> {
  return Object.fromEntries(
    Object.entries(presetCategories).map(([category, names]) => [
      category,
      names.map((name) => presetRegistry[name]),
    ])
  )
}
