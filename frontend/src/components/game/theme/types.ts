
/**
 * Game Theme Type Definitions
 *
 * Defines the structure for theme presets that control the visual appearance
 * of all game-styled components. Presets can define colors, typography,
 * effects, and animation behaviors.
 */

// =============================================================================
// COLOR DEFINITIONS
// =============================================================================

export interface ThemeColorSet {
  /** Base color (hex) */
  base: string
  /** Dimmed/darker variant */
  dim: string
  /** Glow color (rgba with alpha) */
  glow: string
  /** Lighter/hover variant */
  light?: string
}

export interface ThemeColors {
  /** Primary brand color */
  primary: ThemeColorSet
  /** Secondary accent color */
  secondary: ThemeColorSet
  /** Success state color */
  success: ThemeColorSet
  /** Danger/error state color */
  danger: ThemeColorSet
  /** Warning state color */
  warning: ThemeColorSet
  /** Info state color */
  info: ThemeColorSet
  /**
   * Degraded state color (Phase 6.6).
   *
   * Distinct from `warning` so that "operating with reduced capacity / auto-
   * recovery expected" reads differently from "you should pay attention to
   * this configuration". Maps to `LifecycleState.DEGRADED`.
   *
   * Optional for backwards compatibility — presets that don't define it
   * fall back to `warning` at the CSS variable layer.
   */
  degraded?: ThemeColorSet
  /**
   * Disabled state color (Phase 6.6).
   *
   * Intentionally inert — operator turned this off, integrity check
   * cordoned it off, consent flow blocked it. Distinct from `danger`
   * which implies an active fault. Maps to `LifecycleState.DISABLED`.
   *
   * Optional for backwards compatibility — presets that don't define it
   * fall back to a neutral muted tone at the CSS variable layer.
   */
  disabled?: ThemeColorSet
  /**
   * Unknown / indeterminate state color (Phase 6.6).
   *
   * Distinct from `info` so "we don't have signal yet (probe hasn't run,
   * catalog not synced)" reads as muted-attention rather than informational.
   * Maps to `LifecycleState.UNKNOWN`.
   *
   * Optional for backwards compatibility — presets that don't define it
   * fall back to `info` at the CSS variable layer.
   */
  unknown?: ThemeColorSet
}

// =============================================================================
// SURFACE DEFINITIONS
// =============================================================================

export interface ThemeSurfaces {
  /** Darkest background (main app bg) */
  dark: string
  /** Medium background (cards, panels) */
  medium: string
  /** Light background (elevated elements) */
  light: string
  /** Transparent overlay */
  transparent: string
}

// =============================================================================
// BORDER DEFINITIONS
// =============================================================================

export interface ThemeBorders {
  /** Subtle dividers */
  subtle: string
  /** Medium visibility borders */
  medium: string
  /** Bright/accent borders */
  bright: string
}

// =============================================================================
// TEXT DEFINITIONS
// =============================================================================

/**
 * Text color tokens - Usage guidelines:
 *
 * - **primary**: Main content, headings, interactive labels. Always high contrast.
 *                Use for: titles, button text, important values, navigation items.
 *
 * - **secondary**: Supporting text that MUST be readable. Target: ≥4.5:1 contrast
 *                  on surfaces.medium. Use for: stats, metadata, descriptions,
 *                  card subtitles, form labels, table data.
 *
 * - **muted**: De-emphasized, truly optional text. May be lower contrast (≥3:1).
 *              Use for: timestamps, "optional" labels, disabled hints, decorative.
 *              IMPORTANT: Never use muted for content users need to read.
 *
 * - **accent**: Highlighted text matching primary brand color.
 *               Use for: links, active states, emphasis.
 */
export interface ThemeText {
  /** Primary text (headings, important) - always high contrast */
  primary: string
  /** Secondary text (readable metadata, stats, descriptions) - ≥4.5:1 contrast */
  secondary: string
  /** Muted text (optional/decorative only) - may be low contrast */
  muted: string
  /** Accent text (links, highlights) */
  accent: string
}

// =============================================================================
// TYPOGRAPHY DEFINITIONS
// =============================================================================

export interface ThemeTypography {
  /** Display font (large titles) */
  display: string
  /** Heading font (section headers) */
  heading: string
  /** Body font (content) */
  body: string
}

// =============================================================================
// SPACING DEFINITIONS
// =============================================================================

export interface ThemeSpacing {
  /** Extra small: 4px */
  xs: string
  /** Small: 8px */
  sm: string
  /** Medium: 12px */
  md: string
  /** Large: 16px */
  lg: string
  /** Extra large: 20px */
  xl: string
  /** 2X large: 24px */
  '2xl': string
  /** 3X large: 32px */
  '3xl': string
  /** 4X large: 40px */
  '4xl': string
}

// =============================================================================
// EFFECTS DEFINITIONS
// =============================================================================

export type GlowIntensity = 'none' | 'low' | 'medium' | 'high'
export type BorderStyle = 'sharp' | 'rounded' | 'pill'
export type AnimationSpeed = 'slow' | 'normal' | 'fast'

export interface ThemeEffects {
  /** Intensity of glow effects */
  glowIntensity: GlowIntensity
  /** Border radius style */
  borderStyle: BorderStyle
  /** Animation speed multiplier */
  animationSpeed: AnimationSpeed
  /** Enable backdrop blur (glassmorphism) */
  enableBackdropBlur: boolean
  /** Enable animated borders */
  enableAnimatedBorders: boolean
  /** Enable scanlines overlay */
  enableScanlines: boolean
}

// =============================================================================
// BUTTON VARIANT DEFINITIONS
// =============================================================================

export interface ButtonVariantColors {
  /** Background (can be gradient) */
  background: string
  /** Hover background */
  backgroundHover: string
  /** Text color */
  text: string
  /** Border color */
  border: string
  /** Glow color */
  glow: string
}

export interface ThemeButtonVariants {
  primary: ButtonVariantColors
  secondary: ButtonVariantColors
  ghost: ButtonVariantColors
  danger: ButtonVariantColors
  success: ButtonVariantColors
}

// =============================================================================
// COMPLETE PRESET DEFINITION
// =============================================================================

export interface ThemePreset {
  /** Unique identifier */
  name: string
  /** Human-readable name */
  displayName: string
  /** Optional description */
  description?: string

  /** Color palette */
  colors: ThemeColors
  /** Surface/background colors */
  surfaces: ThemeSurfaces
  /** Border colors */
  borders: ThemeBorders
  /** Text colors */
  text: ThemeText
  /** Typography settings */
  typography: ThemeTypography
  /** Spacing scale */
  spacing: ThemeSpacing
  /** Visual effects settings */
  effects: ThemeEffects
  /** Button variant overrides (computed from colors if not provided) */
  buttonVariants?: ThemeButtonVariants
}

// =============================================================================
// HELPER TYPE FOR PARTIAL OVERRIDES
// =============================================================================

/**
 * Deep partial type for color overrides - allows partial color sets
 */
export type ThemeColorOverrides = {
  [K in keyof ThemeColors]?: Partial<ThemeColorSet>
}

/**
 * Lifecycle severity color keys (Phase 6.6).
 *
 * Used by ``presetToCSSVariables`` to emit ``--game-degraded`` etc. and by
 * primitives like ``StatusPill`` / ``HealthMetricCard`` to look up severity
 * tones without scattering hex codes.
 */
export type LifecycleSeverityColorKey = 'degraded' | 'disabled' | 'unknown'

export type ThemeOverrides = Partial<{
  colors: ThemeColorOverrides
  surfaces: Partial<ThemeSurfaces>
  borders: Partial<ThemeBorders>
  text: Partial<ThemeText>
  typography: Partial<ThemeTypography>
  effects: Partial<ThemeEffects>
}>

// =============================================================================
// CSS VARIABLE MAP TYPE
// =============================================================================

export interface ThemeCSSVariables {
  // Colors
  '--game-primary': string
  '--game-primary-dim': string
  '--game-primary-glow': string
  '--game-primary-light': string
  '--game-secondary': string
  '--game-secondary-dim': string
  '--game-secondary-glow': string
  '--game-success': string
  '--game-success-dim': string
  '--game-success-glow': string
  '--game-danger': string
  '--game-danger-dim': string
  '--game-danger-glow': string
  '--game-error': string
  '--game-error-glow': string
  '--game-warning': string
  '--game-warning-dim': string
  '--game-warning-glow': string
  '--game-info': string
  '--game-info-dim': string
  '--game-info-glow': string
  // Lifecycle severity tokens (Phase 6.6)
  '--game-degraded': string
  '--game-degraded-dim': string
  '--game-degraded-glow': string
  '--game-disabled': string
  '--game-disabled-dim': string
  '--game-disabled-glow': string
  '--game-unknown': string
  '--game-unknown-dim': string
  '--game-unknown-glow': string
  '--game-semantic-role': string
  '--game-semantic-status': string
  '--game-semantic-category': string

  // Surfaces
  '--game-surface-dark': string
  '--game-surface-medium': string
  '--game-surface-light': string
  '--game-surface-transparent': string

  // Borders
  '--game-border-subtle': string
  '--game-border-medium': string
  '--game-border-bright': string

  // Text
  '--game-text-primary': string
  '--game-text-secondary': string
  '--game-text-muted': string
  '--game-text-accent': string

  // Typography
  '--game-font-display': string
  '--game-font-heading': string
  '--game-font-body': string

  // Transitions (derived from effects.animationSpeed)
  '--game-transition-fast': string
  '--game-transition-normal': string
  '--game-transition-slow': string

  // Spacing scale
  '--game-space-xs': string
  '--game-space-sm': string
  '--game-space-md': string
  '--game-space-lg': string
  '--game-space-xl': string
  '--game-space-2xl': string
  '--game-space-3xl': string
  '--game-space-4xl': string

  // Border radius (derived from effects.borderStyle)
  '--game-radius-sm': string
  '--game-radius-md': string
  '--game-radius-lg': string

  // Blur
  '--game-blur-subtle': string
  '--game-blur-medium': string
  '--game-blur-strong': string

  // Shadows
  '--game-shadow-glow': string
  '--game-shadow-elevated': string

  // Effect toggles (for component-level checks)
  '--game-glow-multiplier': string
  '--game-animated-borders': string
}
