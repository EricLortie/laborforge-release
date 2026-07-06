import type { ButtonVariantColors, ThemeColorSet, ThemeCSSVariables, ThemeEffects, ThemeOverrides, ThemePreset } from './types'
/**
 * Theme Utilities
 *
 * Helper functions for working with theme presets, including:
 * - Converting presets to CSS variables
 * - Merging presets with overrides
 * - Color manipulation utilities
 */



// =============================================================================
// CSS VARIABLE GENERATION
// =============================================================================

/**
 * Convert a theme preset to a map of CSS custom properties
 */
export function presetToCSSVariables(preset: ThemePreset): ThemeCSSVariables {
  const { colors, surfaces, borders, text, typography, spacing, effects } = preset

  // Compute transition speeds based on animation speed setting
  const transitionMultiplier = {
    slow: 1.5,
    normal: 1,
    fast: 0.7,
  }[effects.animationSpeed]

  const fastMs = Math.round(150 * transitionMultiplier)
  const normalMs = Math.round(250 * transitionMultiplier)
  const slowMs = Math.round(400 * transitionMultiplier)

  // Compute border radius based on border style
  const radiusValues = {
    sharp: { sm: '4px', md: '6px', lg: '8px' },
    rounded: { sm: '8px', md: '12px', lg: '16px' },
    pill: { sm: '9999px', md: '9999px', lg: '9999px' },
  }[effects.borderStyle]

  // Compute glow intensity multiplier
  const glowMultiplier = {
    none: 0,
    low: 0.5,
    medium: 1,
    high: 1.5,
  }[effects.glowIntensity]

  // Compute blur values based on enableBackdropBlur
  const blurValues = effects.enableBackdropBlur
    ? { subtle: '8px', medium: '12px', strong: '20px' }
    : { subtle: '0px', medium: '0px', strong: '0px' }

  return {
    // Primary colors
    '--game-primary': colors.primary.base,
    '--game-primary-dim': colors.primary.dim,
    '--game-primary-glow': colors.primary.glow,
    '--game-primary-light': colors.primary.light || colors.primary.base,

    // Secondary colors
    '--game-secondary': colors.secondary.base,
    '--game-secondary-dim': colors.secondary.dim,
    '--game-secondary-glow': colors.secondary.glow,

    // Success colors
    '--game-success': colors.success.base,
    '--game-success-dim': colors.success.dim,
    '--game-success-glow': colors.success.glow,

    // Danger colors
    '--game-danger': colors.danger.base,
    '--game-danger-dim': colors.danger.dim,
    '--game-danger-glow': colors.danger.glow,
    '--game-error': colors.danger.base, // alias
    '--game-error-glow': colors.danger.glow,

    // Warning colors
    '--game-warning': colors.warning.base,
    '--game-warning-dim': colors.warning.dim,
    '--game-warning-glow': colors.warning.glow,

    // Info colors
    '--game-info': colors.info.base,
    '--game-info-dim': colors.info.dim,
    '--game-info-glow': colors.info.glow,

    // Lifecycle severity tokens (Phase 6.6) — fall back to the closest existing
    // tone when a preset doesn't define a dedicated set, so existing presets
    // keep working without edits.
    '--game-degraded': (colors.degraded?.base) || colors.warning.base,
    '--game-degraded-dim': (colors.degraded?.dim) || colors.warning.dim,
    '--game-degraded-glow': (colors.degraded?.glow) || colors.warning.glow,
    '--game-disabled': (colors.disabled?.base) || text.muted,
    '--game-disabled-dim': (colors.disabled?.dim) || text.muted,
    '--game-disabled-glow': (colors.disabled?.glow) || 'rgba(148, 163, 184, 0.24)',
    '--game-unknown': (colors.unknown?.base) || colors.info.base,
    '--game-unknown-dim': (colors.unknown?.dim) || colors.info.dim,
    '--game-unknown-glow': (colors.unknown?.glow) || colors.info.glow,

    '--game-semantic-role': colors.info.light || colors.info.base,
    '--game-semantic-status': colors.success.light || colors.success.base,
    '--game-semantic-category': colors.secondary.light || colors.secondary.base,

    // Surfaces
    '--game-surface-dark': surfaces.dark,
    '--game-surface-medium': surfaces.medium,
    '--game-surface-light': surfaces.light,
    '--game-surface-transparent': surfaces.transparent,

    // Borders
    '--game-border-subtle': borders.subtle,
    '--game-border-medium': borders.medium,
    '--game-border-bright': borders.bright,

    // Text
    '--game-text-primary': text.primary,
    '--game-text-secondary': text.secondary,
    '--game-text-muted': text.muted,
    '--game-text-accent': text.accent,

    // Typography
    '--game-font-display': typography.display,
    '--game-font-heading': typography.heading,
    '--game-font-body': typography.body,

    // Transitions
    '--game-transition-fast': `${fastMs}ms`,
    '--game-transition-normal': `${normalMs}ms`,
    '--game-transition-slow': `${slowMs}ms`,

    // Border radius
    '--game-radius-sm': radiusValues.sm,
    '--game-radius-md': radiusValues.md,
    '--game-radius-lg': radiusValues.lg,

    // Blur (respects enableBackdropBlur setting)
    '--game-blur-subtle': blurValues.subtle,
    '--game-blur-medium': blurValues.medium,
    '--game-blur-strong': blurValues.strong,

    // Shadows (respects glowIntensity setting)
    '--game-shadow-glow': glowMultiplier > 0
      ? `0 0 ${Math.round(20 * glowMultiplier)}px ${colors.primary.glow}`
      : 'none',
    '--game-shadow-elevated': `0 8px 32px rgba(0, 0, 0, ${0.3 + (glowMultiplier * 0.1)})`,

    // Spacing scale
    '--game-space-xs': spacing.xs,
    '--game-space-sm': spacing.sm,
    '--game-space-md': spacing.md,
    '--game-space-lg': spacing.lg,
    '--game-space-xl': spacing.xl,
    '--game-space-2xl': spacing['2xl'],
    '--game-space-3xl': spacing['3xl'],
    '--game-space-4xl': spacing['4xl'],

    // Effect toggles (for component-level checks)
    '--game-glow-multiplier': String(glowMultiplier),
    '--game-animated-borders': effects.enableAnimatedBorders ? '1' : '0',
  } as ThemeCSSVariables
}

/**
 * Apply CSS variables to the document root
 */
export function applyPresetToDocument(preset: ThemePreset): void {
  const variables = presetToCSSVariables(preset)
  const root = document.documentElement

  Object.entries(variables).forEach(([key, value]) => {
    root.style.setProperty(key, value)
  })
}

/**
 * Remove theme CSS variables from document root
 */
export function clearPresetFromDocument(preset: ThemePreset): void {
  const variables = presetToCSSVariables(preset)
  const root = document.documentElement

  Object.keys(variables).forEach((key) => {
    root.style.removeProperty(key)
  })
}

// =============================================================================
// PRESET MERGING
// =============================================================================

/**
 * Deep merge overrides into a base preset
 */
export function mergePresetWithOverrides(
  base: ThemePreset,
  overrides: ThemeOverrides
): ThemePreset {
  const mergeOptionalColor = (
    baseColor: ThemeColorSet | undefined,
    overrideColor: Partial<ThemeColorSet> | undefined,
  ): ThemeColorSet | undefined => {
    if (!baseColor && !overrideColor) return undefined
    if (!baseColor) return overrideColor as ThemeColorSet | undefined
    return { ...baseColor, ...overrideColor }
  }

  return {
    ...base,
    colors: overrides.colors
      ? {
          primary: { ...base.colors.primary, ...overrides.colors.primary },
          secondary: { ...base.colors.secondary, ...overrides.colors.secondary },
          success: { ...base.colors.success, ...overrides.colors.success },
          danger: { ...base.colors.danger, ...overrides.colors.danger },
          warning: { ...base.colors.warning, ...overrides.colors.warning },
          info: { ...base.colors.info, ...overrides.colors.info },
          degraded: mergeOptionalColor(base.colors.degraded, overrides.colors.degraded),
          disabled: mergeOptionalColor(base.colors.disabled, overrides.colors.disabled),
          unknown: mergeOptionalColor(base.colors.unknown, overrides.colors.unknown),
        }
      : base.colors,
    surfaces: { ...base.surfaces, ...overrides.surfaces },
    borders: { ...base.borders, ...overrides.borders },
    text: { ...base.text, ...overrides.text },
    typography: { ...base.typography, ...overrides.typography },
    effects: { ...base.effects, ...overrides.effects },
  }
}

// =============================================================================
// COLOR UTILITIES
// =============================================================================

/**
 * Convert hex color to rgba
 */
export function hexToRgba(hex: string, alpha: number): string {
  const result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex)
  if (!result) return `rgba(0, 0, 0, ${alpha})`
  const r = parseInt(result[1], 16)
  const g = parseInt(result[2], 16)
  const b = parseInt(result[3], 16)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

/**
 * Darken a hex color by a factor (0-1)
 */
export function darkenColor(hex: string, factor: number = 0.3): string {
  const result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex)
  if (!result) return hex
  const r = Math.max(0, Math.round(parseInt(result[1], 16) * (1 - factor)))
  const g = Math.max(0, Math.round(parseInt(result[2], 16) * (1 - factor)))
  const b = Math.max(0, Math.round(parseInt(result[3], 16) * (1 - factor)))
  return `#${r.toString(16).padStart(2, '0')}${g.toString(16).padStart(2, '0')}${b.toString(16).padStart(2, '0')}`
}

/**
 * Lighten a hex color by a factor (0-1)
 */
export function lightenColor(hex: string, factor: number = 0.2): string {
  const result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex)
  if (!result) return hex
  const r = Math.min(255, Math.round(parseInt(result[1], 16) + (255 - parseInt(result[1], 16)) * factor))
  const g = Math.min(255, Math.round(parseInt(result[2], 16) + (255 - parseInt(result[2], 16)) * factor))
  const b = Math.min(255, Math.round(parseInt(result[3], 16) + (255 - parseInt(result[3], 16)) * factor))
  return `#${r.toString(16).padStart(2, '0')}${g.toString(16).padStart(2, '0')}${b.toString(16).padStart(2, '0')}`
}

/**
 * Generate a complete color set from a base hex color
 */
export function generateColorSet(baseHex: string): {
  base: string
  dim: string
  glow: string
  light: string
} {
  return {
    base: baseHex,
    dim: darkenColor(baseHex, 0.3),
    glow: hexToRgba(baseHex, 0.4),
    light: lightenColor(baseHex, 0.2),
  }
}

// =============================================================================
// ACCESSIBILITY UTILITIES
// =============================================================================

/**
 * Parse hex or rgb/rgba into RGB channels.
 */
function parseColorToRgb(color: string): { r: number; g: number; b: number } | null {
  const value = color.trim()

  const hexMatch = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(value)
  if (hexMatch) {
    return {
      r: parseInt(hexMatch[1], 16),
      g: parseInt(hexMatch[2], 16),
      b: parseInt(hexMatch[3], 16),
    }
  }

  const rgbMatch = /^rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)/i.exec(value)
  if (rgbMatch) {
    return {
      r: Math.min(255, Math.max(0, Number(rgbMatch[1]))),
      g: Math.min(255, Math.max(0, Number(rgbMatch[2]))),
      b: Math.min(255, Math.max(0, Number(rgbMatch[3]))),
    }
  }

  return null
}

function toRelativeLuminance(channel: number): number {
  const c = channel / 255
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
}

/**
 * WCAG contrast ratio helper.
 */
export function getContrastRatio(foreground: string, background: string): number {
  const fg = parseColorToRgb(foreground)
  const bg = parseColorToRgb(background)
  if (!fg || !bg) return 1

  const fgLum = 0.2126 * toRelativeLuminance(fg.r) + 0.7152 * toRelativeLuminance(fg.g) + 0.0722 * toRelativeLuminance(fg.b)
  const bgLum = 0.2126 * toRelativeLuminance(bg.r) + 0.7152 * toRelativeLuminance(bg.g) + 0.0722 * toRelativeLuminance(bg.b)
  const lighter = Math.max(fgLum, bgLum)
  const darker = Math.min(fgLum, bgLum)
  return (lighter + 0.05) / (darker + 0.05)
}

/**
 * Resolve readable text color for a background.
 */
export function getReadableTextColor(background: string, preferDark = '#0b0f19', preferLight = '#f5f7ff'): string {
  const darkContrast = getContrastRatio(preferDark, background)
  const lightContrast = getContrastRatio(preferLight, background)
  return darkContrast >= lightContrast ? preferDark : preferLight
}

/**
 * Ensure contrast ratio by nudging text tone toward black/white.
 */
export function ensureTextContrast(textColor: string, background: string, target = 4.5): string {
  if (getContrastRatio(textColor, background) >= target) return textColor

  const best = getReadableTextColor(background)
  if (getContrastRatio(best, background) >= target) return best

  // Final fallback: guaranteed high contrast candidates.
  const white = '#ffffff'
  const nearBlack = '#0a0a0f'
  return getContrastRatio(white, background) >= getContrastRatio(nearBlack, background) ? white : nearBlack
}

/**
 * Normalize preset to safer readable colors and semantic separation.
 */
export function normalizePresetAccessibility(preset: ThemePreset): ThemePreset {
  const surface = preset.surfaces.medium
  const normalizedTextPrimary = ensureTextContrast(preset.text.primary, surface, 7)
  const normalizedTextSecondary = ensureTextContrast(preset.text.secondary, surface, 4.5)
  const normalizedTextMuted = ensureTextContrast(preset.text.muted, surface, 3)
  const normalizedAccent = ensureTextContrast(preset.text.accent, surface, 4.5)

  const semanticInfo = ensureTextContrast(preset.colors.info.base, surface, 4.5)
  const semanticWarning = ensureTextContrast(preset.colors.warning.base, surface, 4.5)
  const semanticDanger = ensureTextContrast(preset.colors.danger.base, surface, 4.5)
  const semanticSuccess = ensureTextContrast(preset.colors.success.base, surface, 4.5)

  return {
    ...preset,
    text: {
      ...preset.text,
      primary: normalizedTextPrimary,
      secondary: normalizedTextSecondary,
      muted: normalizedTextMuted,
      accent: normalizedAccent,
    },
    colors: {
      ...preset.colors,
      info: { ...preset.colors.info, light: semanticInfo },
      warning: { ...preset.colors.warning, light: semanticWarning },
      danger: { ...preset.colors.danger, light: semanticDanger },
      success: { ...preset.colors.success, light: semanticSuccess },
    },
  }
}

// =============================================================================
// BUTTON VARIANT UTILITIES
// =============================================================================

/**
 * Get button variant colors, falling back to computed values if not in preset
 */
export function getButtonVariantColors(
  preset: ThemePreset,
  variant: keyof ThemePreset['buttonVariants']
): ButtonVariantColors {
  // If preset has explicit button variants, use them
  if (preset.buttonVariants?.[variant]) {
    return preset.buttonVariants[variant]
  }

  // Otherwise, compute from colors
  const colorMap = {
    primary: preset.colors.primary,
    secondary: preset.colors.primary, // secondary button uses primary color
    ghost: null,
    danger: preset.colors.danger,
    success: preset.colors.success,
  }

  const color = colorMap[variant]

  if (variant === 'ghost') {
    return {
      background: 'transparent',
      backgroundHover: 'rgba(255, 255, 255, 0.05)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(255, 255, 255, 0.3)',
    }
  }

  if (variant === 'secondary') {
    return {
      background: 'transparent',
      backgroundHover: `${color!.glow.replace('0.4', '0.1')}`,
      text: 'var(--game-primary)',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    }
  }

  // Primary, danger, success - filled buttons
  const isDarkText = variant === 'primary' || variant === 'success'

  return {
    background: `linear-gradient(135deg, ${color!.base} 0%, ${color!.dim} 100%)`,
    backgroundHover: `linear-gradient(135deg, ${color!.light || color!.base} 0%, ${color!.base} 100%)`,
    text: isDarkText ? '#0a0a0f' : '#ffffff',
    border: color!.base,
    glow: color!.base,
  }
}
