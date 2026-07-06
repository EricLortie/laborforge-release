import { useCallback, useMemo } from 'react'
import { useGameTheme } from '../GameThemeProvider'
import { defaultPreset, getPreset, getPresetNames, presetRegistry } from './presets'
import type { ThemePreset } from './types'
/**
 * useGameThemePreset Hook
 *
 * A convenient hook for managing game theme presets.
 * Provides access to the current preset, available presets, and theme switching.
 *
 * Usage:
 * ```tsx
 * const { currentPreset, presets, setPreset, presetNames } = useGameThemePreset()
 *
 * // Switch to cozy theme
 * setPreset('cozy')
 *
 * // Or set directly with preset object
 * setPreset(cozyPreset)
 * ```
 */



export interface UseGameThemePresetReturn {
  /** Current active preset */
  currentPreset: ThemePreset
  /** Name of the current preset */
  currentPresetName: string
  /** All available preset names */
  presetNames: string[]
  /** All available presets with their metadata */
  presets: Array<{
    name: string
    displayName: string
    description?: string
    preset: ThemePreset
  }>
  /** Set the active preset by name or preset object */
  setPreset: (presetOrName: string | ThemePreset) => void
  /** Check if a preset name is valid */
  isValidPreset: (name: string) => boolean
  /** Get a preset by name */
  getPresetByName: (name: string) => ThemePreset | undefined
}

export function useGameThemePreset(): UseGameThemePresetReturn {
  const { preset: currentPreset, setPreset: setContextPreset } = useGameTheme()

  // Get all available preset names
  const presetNames = useMemo(() => getPresetNames(), [])

  // Build preset list with metadata
  const presets = useMemo(() => {
    return presetNames.map((name) => {
      const preset = presetRegistry[name]
      return {
        name: preset.name,
        displayName: preset.displayName,
        description: preset.description,
        preset,
      }
    })
  }, [presetNames])

  // Check if a preset name is valid
  const isValidPreset = useCallback((name: string): boolean => {
    return name in presetRegistry
  }, [])

  // Get a preset by name
  const getPresetByName = useCallback((name: string): ThemePreset | undefined => {
    return getPreset(name)
  }, [])

  // Set the active preset
  const setPreset = useCallback((presetOrName: string | ThemePreset) => {
    if (typeof presetOrName === 'string') {
      const preset = getPreset(presetOrName)
      if (preset) {
        setContextPreset(preset)
      } else {
        console.warn(`[useGameThemePreset] Unknown preset: ${presetOrName}`)
      }
    } else {
      setContextPreset(presetOrName)
    }
  }, [setContextPreset])

  return {
    currentPreset: currentPreset || defaultPreset,
    currentPresetName: currentPreset?.name || defaultPreset.name,
    presetNames,
    presets,
    setPreset,
    isValidPreset,
    getPresetByName,
  }
}

export default useGameThemePreset
