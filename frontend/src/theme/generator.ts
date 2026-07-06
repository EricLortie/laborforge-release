import { createTheme, type Theme as MuiTheme } from '@mui/material'
import { darken, lighten } from '@mui/material/styles'
import { ComponentTokens, createComponentTokens } from './tokens/components'
import { colors } from './tokens/primitives'
import {
  SemanticColors,
  SemanticTheme,
  cyberNeonColors,
  cyberNeonEffects,
  cyberNeonSpacing,
  cyberNeonTheme,
  cyberNeonTypography
} from './tokens/semantic'
import type { GameTheme, ThemeCustomization, ThemePresetConfig } from './types'
/**
 * Theme Generator
 *
 * Generates complete theme objects from presets and customizations.
 * Produces both CSS variables and MUI theme objects.
 */




// =============================================================================
// PRESET CONFIGURATIONS
// =============================================================================

export const cyberNeonPreset: ThemePresetConfig = {
  id: 'cyber-neon',
  name: 'Cyber Neon',
  description: 'Electric cyan and hot pink on deep black. Glowing borders, floating particles.',
  effects: {
    glowIntensity: 'medium',
    blurIntensity: 'medium',
    particlesEnabled: true,
    animationSpeed: 'normal',
  },
  background: {
    type: 'animated',
    config: {
      baseColor: colors.neutral[50],
      particles: {
        count: 50,
        color: colors.cyan[500],
        behavior: 'float',
      },
      gradient: {
        colors: [colors.neutral[50], colors.neutral[100]],
        angle: 180,
      },
    },
  },
}

export const professionalPreset: ThemePresetConfig = {
  id: 'professional',
  name: 'Professional',
  description: 'Clean, minimal styling with subtle polish. No particle effects.',
  effects: {
    glowIntensity: 'subtle',
    blurIntensity: 'subtle',
    particlesEnabled: false,
    animationSpeed: 'normal',
  },
  background: {
    type: 'solid',
    config: {
      color: '#1a1a24',
    },
  },
}

export const PRESETS: Record<string, ThemePresetConfig> = {
  'cyber-neon': cyberNeonPreset,
  'professional': professionalPreset,
  // More presets will be added here
}

// Alias for external use
export const themePresets = PRESETS
export type ThemePresetId = keyof typeof PRESETS

// =============================================================================
// COLOR UTILITIES
// =============================================================================

function adjustColor(color: string, amount: number): string {
  return amount > 0 ? lighten(color, amount) : darken(color, Math.abs(amount))
}

function hexToRgb(hex: string): { r: number; g: number; b: number } | null {
  const result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex)
  return result ? {
    r: parseInt(result[1], 16),
    g: parseInt(result[2], 16),
    b: parseInt(result[3], 16),
  } : null
}

function createGlow(color: string, intensity: 'none' | 'subtle' | 'medium' | 'intense'): string {
  if (intensity === 'none') return 'none'

  const intensityMap = {
    subtle: { spread1: 10, spread2: 20, opacity1: 0.3, opacity2: 0.15 },
    medium: { spread1: 20, spread2: 40, opacity1: 0.5, opacity2: 0.25 },
    intense: { spread1: 30, spread2: 60, opacity1: 0.7, opacity2: 0.35 },
  }

  const { spread1, spread2, opacity1, opacity2 } = intensityMap[intensity]
  const rgb = hexToRgb(color)
  if (!rgb) return 'none'

  return `0 0 ${spread1}px rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${opacity1}), 0 0 ${spread2}px rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${opacity2})`
}

// =============================================================================
// CSS VARIABLE GENERATOR
// =============================================================================

export function generateCSSVariables(
  semantic: SemanticTheme,
  components: ComponentTokens,
  preset: ThemePresetConfig
): Record<string, string> {
  const vars: Record<string, string> = {}

  // ----- COLORS -----
  // Primary
  vars['--color-primary'] = semantic.colors.primary.default
  vars['--color-primary-hover'] = semantic.colors.primary.hover
  vars['--color-primary-active'] = semantic.colors.primary.active
  vars['--color-primary-muted'] = semantic.colors.primary.muted
  vars['--color-primary-subtle'] = semantic.colors.primary.subtle

  // Secondary
  vars['--color-secondary'] = semantic.colors.secondary.default
  vars['--color-secondary-hover'] = semantic.colors.secondary.hover
  vars['--color-secondary-active'] = semantic.colors.secondary.active

  // Accent
  vars['--color-accent'] = semantic.colors.accent.default
  vars['--color-accent-hover'] = semantic.colors.accent.hover

  // Background
  vars['--color-bg-base'] = semantic.colors.background.base
  vars['--color-bg-elevated'] = semantic.colors.background.elevated
  vars['--color-bg-overlay'] = semantic.colors.background.overlay
  vars['--color-bg-spotlight'] = semantic.colors.background.spotlight

  // Surface
  vars['--color-surface'] = semantic.colors.surface.default
  vars['--color-surface-hover'] = semantic.colors.surface.hover
  vars['--color-surface-active'] = semantic.colors.surface.active
  vars['--color-surface-disabled'] = semantic.colors.surface.disabled

  // Text
  vars['--color-text-primary'] = semantic.colors.text.primary
  vars['--color-text-secondary'] = semantic.colors.text.secondary
  vars['--color-text-muted'] = semantic.colors.text.muted
  vars['--color-text-disabled'] = semantic.colors.text.disabled
  vars['--color-text-inverse'] = semantic.colors.text.inverse
  vars['--color-text-link'] = semantic.colors.text.link

  // Border
  vars['--color-border'] = semantic.colors.border.default
  vars['--color-border-muted'] = semantic.colors.border.muted
  vars['--color-border-focus'] = semantic.colors.border.focus
  vars['--color-border-error'] = semantic.colors.border.error

  // Semantic states
  vars['--color-success'] = semantic.colors.success.default
  vars['--color-success-muted'] = semantic.colors.success.muted
  vars['--color-warning'] = semantic.colors.warning.default
  vars['--color-warning-muted'] = semantic.colors.warning.muted
  vars['--color-error'] = semantic.colors.error.default
  vars['--color-error-muted'] = semantic.colors.error.muted
  vars['--color-info'] = semantic.colors.info.default
  vars['--color-info-muted'] = semantic.colors.info.muted

  // ----- GLOWS -----
  // Defensive check - glow might not exist on all theme configurations
  const glow = semantic.colors?.glow
  vars['--glow-primary'] = glow?.primary ?? 'none'
  vars['--glow-secondary'] = glow?.secondary ?? 'none'
  vars['--glow-accent'] = glow?.accent ?? 'none'
  vars['--glow-success'] = glow?.success ?? 'none'
  vars['--glow-error'] = glow?.error ?? 'none'

  // ----- TYPOGRAPHY -----
  vars['--font-heading'] = semantic.typography.fontFamily.heading
  vars['--font-body'] = semantic.typography.fontFamily.body
  vars['--font-mono'] = semantic.typography.fontFamily.mono
  vars['--font-accent'] = semantic.typography.fontFamily.accent

  vars['--text-xs'] = semantic.typography.fontSize.xs
  vars['--text-sm'] = semantic.typography.fontSize.sm
  vars['--text-base'] = semantic.typography.fontSize.base
  vars['--text-lg'] = semantic.typography.fontSize.lg
  vars['--text-xl'] = semantic.typography.fontSize.xl
  vars['--text-2xl'] = semantic.typography.fontSize['2xl']
  vars['--text-3xl'] = semantic.typography.fontSize['3xl']
  vars['--text-4xl'] = semantic.typography.fontSize['4xl']
  vars['--text-5xl'] = semantic.typography.fontSize['5xl']

  // ----- SPACING -----
  vars['--space-xs'] = semantic.spacing.component.paddingXs
  vars['--space-sm'] = semantic.spacing.component.paddingSm
  vars['--space-md'] = semantic.spacing.component.paddingMd
  vars['--space-lg'] = semantic.spacing.component.paddingLg
  vars['--space-xl'] = semantic.spacing.component.paddingXl

  vars['--gap-sm'] = semantic.spacing.layout.gapSm
  vars['--gap-md'] = semantic.spacing.layout.gapMd
  vars['--gap-lg'] = semantic.spacing.layout.gapLg
  vars['--gap-xl'] = semantic.spacing.layout.gapXl

  // ----- EFFECTS -----
  vars['--radius-none'] = semantic.effects.borderRadius.none
  vars['--radius-sm'] = semantic.effects.borderRadius.sm
  vars['--radius-md'] = semantic.effects.borderRadius.md
  vars['--radius-lg'] = semantic.effects.borderRadius.lg
  vars['--radius-xl'] = semantic.effects.borderRadius.xl
  vars['--radius-full'] = semantic.effects.borderRadius.full

  vars['--blur-sm'] = semantic.effects.blur.sm
  vars['--blur-md'] = semantic.effects.blur.md
  vars['--blur-lg'] = semantic.effects.blur.lg
  vars['--blur-backdrop'] = semantic.effects.blur.backdrop

  vars['--transition-fast'] = semantic.effects.transition.fast
  vars['--transition-normal'] = semantic.effects.transition.normal
  vars['--transition-slow'] = semantic.effects.transition.slow

  vars['--duration-fast'] = semantic.effects.animation.duration.fast
  vars['--duration-normal'] = semantic.effects.animation.duration.normal
  vars['--duration-slow'] = semantic.effects.animation.duration.slow

  vars['--easing-default'] = semantic.effects.animation.easing.default
  vars['--easing-out'] = semantic.effects.animation.easing.easeOut
  vars['--easing-spring'] = semantic.effects.animation.easing.spring

  // ----- GAME CARD -----
  vars['--card-bg'] = components.gameCard.background
  vars['--card-bg-hover'] = components.gameCard.backgroundHover
  vars['--card-border-color'] = components.gameCard.borderColor
  vars['--card-border-color-hover'] = components.gameCard.borderColorHover
  vars['--card-border-radius'] = components.gameCard.borderRadius
  vars['--card-backdrop-blur'] = components.gameCard.backdropBlur
  vars['--card-shadow'] = components.gameCard.boxShadow
  vars['--card-shadow-hover'] = components.gameCard.boxShadowHover
  vars['--card-padding'] = components.gameCard.padding

  // ----- GAME BUTTON -----
  vars['--btn-font'] = components.gameButton.fontFamily
  vars['--btn-font-size'] = components.gameButton.fontSize
  vars['--btn-font-weight'] = String(components.gameButton.fontWeight)
  vars['--btn-height'] = components.gameButton.height
  vars['--btn-padding-x'] = components.gameButton.paddingX
  vars['--btn-radius'] = components.gameButton.borderRadius
  vars['--btn-transition'] = components.gameButton.transition

  vars['--btn-primary-bg'] = components.gameButton.primaryBackground
  vars['--btn-primary-bg-hover'] = components.gameButton.primaryBackgroundHover
  vars['--btn-primary-text'] = components.gameButton.primaryText
  vars['--btn-primary-glow'] = components.gameButton.primaryGlow

  vars['--btn-secondary-bg'] = components.gameButton.secondaryBackground
  vars['--btn-secondary-bg-hover'] = components.gameButton.secondaryBackgroundHover
  vars['--btn-secondary-text'] = components.gameButton.secondaryText
  vars['--btn-secondary-border'] = components.gameButton.secondaryBorder
  vars['--btn-secondary-glow'] = components.gameButton.secondaryGlow

  // ----- GAME PANEL -----
  vars['--panel-bg'] = components.gamePanel.background
  vars['--panel-border-color'] = components.gamePanel.borderColor
  vars['--panel-border-radius'] = components.gamePanel.borderRadius
  vars['--panel-backdrop-blur'] = components.gamePanel.backdropBlur
  vars['--panel-shadow'] = components.gamePanel.boxShadow
  vars['--panel-padding'] = components.gamePanel.padding

  // ----- GAME INPUT -----
  vars['--input-bg'] = components.gameInput.background
  vars['--input-bg-focus'] = components.gameInput.backgroundFocus
  vars['--input-border'] = components.gameInput.borderColor
  vars['--input-border-focus'] = components.gameInput.borderColorFocus
  vars['--input-border-error'] = components.gameInput.borderColorError
  vars['--input-radius'] = components.gameInput.borderRadius
  vars['--input-height'] = components.gameInput.height
  vars['--input-glow-focus'] = components.gameInput.glowFocus
  vars['--input-glow-error'] = components.gameInput.glowError

  return vars
}

// =============================================================================
// MUI THEME GENERATOR
// =============================================================================

export function generateMuiTheme(
  semantic: SemanticTheme,
  mode: 'dark' | 'light'
): MuiTheme {
  return createTheme({
    palette: {
      mode,
      primary: {
        main: semantic.colors.primary.default,
        light: semantic.colors.primary.hover,
        dark: semantic.colors.primary.active,
        contrastText: semantic.colors.text.inverse,
      },
      secondary: {
        main: semantic.colors.secondary.default,
        light: semantic.colors.secondary.hover,
        dark: semantic.colors.secondary.active,
        contrastText: semantic.colors.text.inverse,
      },
      error: {
        main: semantic.colors.error.default,
      },
      warning: {
        main: semantic.colors.warning.default,
      },
      success: {
        main: semantic.colors.success.default,
      },
      info: {
        main: semantic.colors.info.default,
      },
      background: {
        default: semantic.colors.background.base,
        paper: semantic.colors.background.elevated,
      },
      text: {
        primary: semantic.colors.text.primary,
        secondary: semantic.colors.text.secondary,
        disabled: semantic.colors.text.disabled,
      },
      divider: semantic.colors.border.default,
    },
    shape: {
      borderRadius: 8,
    },
    typography: {
      fontFamily: semantic.typography.fontFamily.body,
      h1: {
        fontFamily: semantic.typography.fontFamily.heading,
        fontSize: semantic.typography.heading.h1.fontSize,
        fontWeight: semantic.typography.heading.h1.fontWeight,
        lineHeight: semantic.typography.heading.h1.lineHeight,
      },
      h2: {
        fontFamily: semantic.typography.fontFamily.heading,
        fontSize: semantic.typography.heading.h2.fontSize,
        fontWeight: semantic.typography.heading.h2.fontWeight,
        lineHeight: semantic.typography.heading.h2.lineHeight,
      },
      h3: {
        fontFamily: semantic.typography.fontFamily.heading,
        fontSize: semantic.typography.heading.h3.fontSize,
        fontWeight: semantic.typography.heading.h3.fontWeight,
        lineHeight: semantic.typography.heading.h3.lineHeight,
      },
      h4: {
        fontFamily: semantic.typography.fontFamily.heading,
        fontSize: semantic.typography.heading.h4.fontSize,
        fontWeight: semantic.typography.heading.h4.fontWeight,
        lineHeight: semantic.typography.heading.h4.lineHeight,
      },
      h5: {
        fontFamily: semantic.typography.fontFamily.heading,
        fontSize: semantic.typography.heading.h5.fontSize,
        fontWeight: semantic.typography.heading.h5.fontWeight,
        lineHeight: semantic.typography.heading.h5.lineHeight,
      },
      h6: {
        fontFamily: semantic.typography.fontFamily.heading,
        fontSize: semantic.typography.heading.h6.fontSize,
        fontWeight: semantic.typography.heading.h6.fontWeight,
        lineHeight: semantic.typography.heading.h6.lineHeight,
      },
      button: {
        fontFamily: semantic.typography.fontFamily.accent,
        fontWeight: semantic.typography.fontWeight.semibold,
        textTransform: 'none',
      },
    },
    components: {
      // MUI's stock variantMapping defaults `subtitle1` and `subtitle2` to
      // `<h6>`, which means every workspace card whose lead is tagged as
      // a subtitle silently becomes an h6 element. The audit found this
      // produced systemic h2 → h6 skips across Settings (Branding / SEO
      // Overrides / Default Tools / Chat Typing), the workspace agent
      // detail page (Self-reflection / Moment of autonomy / Jobs &
      // Scheduled Work / Baseline Content), and the conversation list.
      //
      // Re-map subtitles to `<div>` so they're styled as headings but
      // semantically non-heading. Surfaces that genuinely want a
      // sub-section heading should pass `component="h3"` (or whatever
      // level fits under their h2 anchor) explicitly. h1-h6 variants
      // keep their natural mapping; body / inherit stay as paragraphs.
      MuiTypography: {
        defaultProps: {
          variantMapping: {
            h1: 'h1',
            h2: 'h2',
            h3: 'h3',
            h4: 'h4',
            h5: 'h5',
            h6: 'h6',
            subtitle1: 'div',
            subtitle2: 'div',
            body1: 'p',
            body2: 'p',
            inherit: 'p',
          },
        },
      },
    },
  })
}

// =============================================================================
// MAIN THEME GENERATOR
// =============================================================================

export interface GenerateThemeOptions {
  presetId: string
  mode: 'dark' | 'light'
  customization?: ThemeCustomization | null
}

export function generateTheme(options: GenerateThemeOptions): GameTheme {
  const { presetId, mode, customization } = options

  // Get preset or fall back to cyber-neon
  const preset = PRESETS[presetId] || PRESETS['cyber-neon']

  // Start with base semantic theme (cyber-neon for now)
  let semantic: SemanticTheme = { ...cyberNeonTheme }

  // Apply customizations if provided
  if (customization?.colors) {
    const newColors = { ...semantic.colors }

    if (customization.colors.primary) {
      const primaryColor = customization.colors.primary
      newColors.primary = {
        default: primaryColor,
        hover: adjustColor(primaryColor, 0.1),
        active: adjustColor(primaryColor, -0.1),
        muted: adjustColor(primaryColor, -0.3),
        subtle: `${primaryColor}20`,
      }
      newColors.glow = {
        ...newColors.glow,
        primary: createGlow(primaryColor, preset.effects.glowIntensity),
      }
    }

    if (customization.colors.secondary) {
      const secondaryColor = customization.colors.secondary
      newColors.secondary = {
        default: secondaryColor,
        hover: adjustColor(secondaryColor, 0.1),
        active: adjustColor(secondaryColor, -0.1),
        muted: adjustColor(secondaryColor, -0.3),
        subtle: `${secondaryColor}20`,
      }
      newColors.glow = {
        ...newColors.glow,
        secondary: createGlow(secondaryColor, preset.effects.glowIntensity),
      }
    }

    if (customization.colors.accent) {
      const accentColor = customization.colors.accent
      newColors.accent = {
        default: accentColor,
        hover: adjustColor(accentColor, 0.1),
        active: adjustColor(accentColor, -0.1),
        muted: adjustColor(accentColor, -0.3),
        subtle: `${accentColor}20`,
      }
      newColors.glow = {
        ...newColors.glow,
        accent: createGlow(accentColor, preset.effects.glowIntensity),
      }
    }

    semantic = { ...semantic, colors: newColors }
  }

  // Apply typography customizations
  if (customization?.typography) {
    const newTypography = { ...semantic.typography }

    if (customization.typography.headingFont) {
      newTypography.fontFamily = {
        ...newTypography.fontFamily,
        heading: customization.typography.headingFont,
      }
    }

    if (customization.typography.bodyFont) {
      newTypography.fontFamily = {
        ...newTypography.fontFamily,
        body: customization.typography.bodyFont,
      }
    }

    semantic = { ...semantic, typography: newTypography }
  }

  // Generate component tokens from semantic theme
  const components = createComponentTokens(semantic)

  // Generate CSS variables
  const cssVariables = generateCSSVariables(semantic, components, preset)

  // Generate MUI theme
  const mui = generateMuiTheme(semantic, mode)

  return {
    mode,
    preset,
    semantic,
    components,
    mui,
    cssVariables,
  }
}

// =============================================================================
// CSS INJECTION HELPER
// =============================================================================

export function injectCSSVariables(variables: Record<string, string>): void {
  const root = document.documentElement

  Object.entries(variables).forEach(([key, value]) => {
    root.style.setProperty(key, value)
  })
}

export function generateCSSString(variables: Record<string, string>): string {
  const entries = Object.entries(variables)
    .map(([key, value]) => `  ${key}: ${value};`)
    .join('\n')

  return `:root {\n${entries}\n}`
}
