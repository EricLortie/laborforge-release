import { SemanticTheme, cyberNeonTheme } from './semantic'
/**
 * Component Tokens - Component-specific design values
 *
 * These tokens provide default styling for specific components.
 * They reference semantic tokens and can be overridden per-theme.
 */



// =============================================================================
// GAME CARD TOKENS
// =============================================================================

export interface GameCardTokens {
  // Background
  background: string
  backgroundHover: string
  backgroundActive: string

  // Border
  borderWidth: string
  borderColor: string
  borderColorHover: string
  borderRadius: string

  // Effects
  backdropBlur: string
  boxShadow: string
  boxShadowHover: string
  glowColor: string
  glowIntensity: string

  // Spacing
  padding: string
  paddingSm: string
  paddingLg: string

  // Transitions
  transition: string

  // Header (if applicable)
  headerBackground: string
  headerBorderColor: string
}

export function createGameCardTokens(theme: SemanticTheme): GameCardTokens {
  // Defensive check for glow (may not exist on all theme configs)
  const glow = theme.colors?.glow
  return {
    background: theme.colors.surface.default,
    backgroundHover: theme.colors.surface.hover,
    backgroundActive: theme.colors.surface.active,

    borderWidth: '1px',
    borderColor: theme.colors.border.default,
    borderColorHover: theme.colors.primary.default,
    borderRadius: theme.effects.borderRadius.lg,

    backdropBlur: theme.effects.blur.backdrop,
    boxShadow: `0 4px 20px ${theme.colors.background.base}80`,
    boxShadowHover: glow?.primary ?? 'none',
    glowColor: theme.colors.primary.default,
    glowIntensity: '0.4',

    padding: theme.spacing.component.paddingMd,
    paddingSm: theme.spacing.component.paddingSm,
    paddingLg: theme.spacing.component.paddingLg,

    transition: theme.effects.transition.normal,

    headerBackground: `${theme.colors.primary.default}10`,
    headerBorderColor: `${theme.colors.primary.default}30`,
  }
}

// =============================================================================
// GAME BUTTON TOKENS
// =============================================================================

export interface GameButtonTokens {
  // Typography
  fontFamily: string
  fontWeight: number
  fontSize: string
  fontSizeSm: string
  fontSizeLg: string
  textTransform: string
  letterSpacing: string

  // Sizing
  height: string
  heightSm: string
  heightLg: string
  paddingX: string
  paddingXSm: string
  paddingXLg: string

  // Border
  borderWidth: string
  borderRadius: string
  borderRadiusSm: string
  borderRadiusLg: string

  // Primary variant
  primaryBackground: string
  primaryBackgroundHover: string
  primaryBackgroundActive: string
  primaryText: string
  primaryBorder: string
  primaryGlow: string

  // Secondary variant
  secondaryBackground: string
  secondaryBackgroundHover: string
  secondaryText: string
  secondaryBorder: string
  secondaryGlow: string

  // Ghost variant
  ghostBackground: string
  ghostBackgroundHover: string
  ghostText: string
  ghostBorder: string

  // Danger variant
  dangerBackground: string
  dangerBackgroundHover: string
  dangerText: string
  dangerGlow: string

  // Disabled state
  disabledBackground: string
  disabledText: string
  disabledBorder: string

  // Effects
  transition: string
  hoverScale: string
  activeScale: string
}

export function createGameButtonTokens(theme: SemanticTheme): GameButtonTokens {
  // Defensive check for glow (may not exist on all theme configs)
  const glow = theme.colors?.glow
  return {
    fontFamily: theme.typography.fontFamily.accent,
    fontWeight: theme.typography.fontWeight.semibold,
    fontSize: theme.typography.fontSize.sm,
    fontSizeSm: theme.typography.fontSize.xs,
    fontSizeLg: theme.typography.fontSize.base,
    textTransform: 'uppercase',
    letterSpacing: '0.05em',

    height: '40px',
    heightSm: '32px',
    heightLg: '48px',
    paddingX: theme.spacing.component.paddingMd,
    paddingXSm: theme.spacing.component.paddingSm,
    paddingXLg: theme.spacing.component.paddingLg,

    borderWidth: '2px',
    borderRadius: theme.effects.borderRadius.md,
    borderRadiusSm: theme.effects.borderRadius.sm,
    borderRadiusLg: theme.effects.borderRadius.lg,

    primaryBackground: `linear-gradient(135deg, ${theme.colors.primary.default}, ${theme.colors.primary.active})`,
    primaryBackgroundHover: `linear-gradient(135deg, ${theme.colors.primary.hover}, ${theme.colors.primary.default})`,
    primaryBackgroundActive: theme.colors.primary.active,
    primaryText: theme.colors.text.inverse,
    primaryBorder: theme.colors.primary.default,
    primaryGlow: glow?.primary ?? 'none',

    secondaryBackground: 'transparent',
    secondaryBackgroundHover: theme.colors.primary.subtle,
    secondaryText: theme.colors.primary.default,
    secondaryBorder: theme.colors.primary.default,
    secondaryGlow: glow?.primary ?? 'none',

    ghostBackground: 'transparent',
    ghostBackgroundHover: theme.colors.surface.hover,
    ghostText: theme.colors.text.secondary,
    ghostBorder: 'transparent',

    dangerBackground: `linear-gradient(135deg, ${theme.colors.error.default}, #cc2020)`,
    dangerBackgroundHover: theme.colors.error.default,
    dangerText: theme.colors.text.inverse,
    dangerGlow: glow?.error ?? 'none',

    disabledBackground: theme.colors.surface.disabled,
    disabledText: theme.colors.text.disabled,
    disabledBorder: theme.colors.border.muted,

    transition: theme.effects.transition.fast,
    hoverScale: '1.02',
    activeScale: '0.98',
  }
}

// =============================================================================
// GAME PANEL TOKENS
// =============================================================================

export interface GamePanelTokens {
  // Background
  background: string
  backgroundHeader: string

  // Border
  borderWidth: string
  borderColor: string
  borderRadius: string

  // Effects
  backdropBlur: string
  boxShadow: string

  // Spacing
  padding: string
  headerPadding: string
  contentPadding: string
  footerPadding: string
  gap: string

  // Header
  headerHeight: string
  headerFontSize: string
  headerFontWeight: number
  headerFontFamily: string

  // Dividers
  dividerColor: string
  dividerWidth: string
}

export function createGamePanelTokens(theme: SemanticTheme): GamePanelTokens {
  return {
    background: theme.colors.surface.default,
    backgroundHeader: `${theme.colors.primary.default}08`,

    borderWidth: '1px',
    borderColor: theme.colors.border.default,
    borderRadius: theme.effects.borderRadius.lg,

    backdropBlur: theme.effects.blur.backdrop,
    boxShadow: `0 8px 32px ${theme.colors.background.base}60`,

    padding: theme.spacing.component.paddingLg,
    headerPadding: theme.spacing.component.paddingMd,
    contentPadding: theme.spacing.component.paddingMd,
    footerPadding: theme.spacing.component.paddingMd,
    gap: theme.spacing.layout.gapMd,

    headerHeight: '56px',
    headerFontSize: theme.typography.fontSize.lg,
    headerFontWeight: theme.typography.fontWeight.semibold,
    headerFontFamily: theme.typography.fontFamily.heading,

    dividerColor: theme.colors.border.muted,
    dividerWidth: '1px',
  }
}

// =============================================================================
// GAME INPUT TOKENS
// =============================================================================

export interface GameInputTokens {
  // Background
  background: string
  backgroundFocus: string
  backgroundError: string
  backgroundDisabled: string

  // Border
  borderWidth: string
  borderColor: string
  borderColorFocus: string
  borderColorError: string
  borderRadius: string

  // Text
  textColor: string
  textColorPlaceholder: string
  textColorDisabled: string
  fontSize: string
  fontFamily: string

  // Sizing
  height: string
  heightSm: string
  heightLg: string
  paddingX: string

  // Label
  labelColor: string
  labelColorFocus: string
  labelColorError: string
  labelFontSize: string

  // Effects
  glowFocus: string
  glowError: string
  transition: string
}

export function createGameInputTokens(theme: SemanticTheme): GameInputTokens {
  return {
    background: `${theme.colors.background.elevated}80`,
    backgroundFocus: theme.colors.background.elevated,
    backgroundError: `${theme.colors.error.muted}20`,
    backgroundDisabled: theme.colors.surface.disabled,

    borderWidth: '1px',
    borderColor: theme.colors.border.default,
    borderColorFocus: theme.colors.primary.default,
    borderColorError: theme.colors.error.default,
    borderRadius: theme.effects.borderRadius.md,

    textColor: theme.colors.text.primary,
    textColorPlaceholder: theme.colors.text.muted,
    textColorDisabled: theme.colors.text.disabled,
    fontSize: theme.typography.fontSize.base,
    fontFamily: theme.typography.fontFamily.body,

    height: '44px',
    heightSm: '36px',
    heightLg: '52px',
    paddingX: theme.spacing.component.paddingMd,

    labelColor: theme.colors.text.secondary,
    labelColorFocus: theme.colors.primary.default,
    labelColorError: theme.colors.error.default,
    labelFontSize: theme.typography.fontSize.sm,

    glowFocus: `0 0 0 3px ${theme.colors.primary.default}30`,
    glowError: `0 0 0 3px ${theme.colors.error.default}30`,
    transition: theme.effects.transition.fast,
  }
}

// =============================================================================
// COMPLETE COMPONENT TOKENS
// =============================================================================

export interface ComponentTokens {
  gameCard: GameCardTokens
  gameButton: GameButtonTokens
  gamePanel: GamePanelTokens
  gameInput: GameInputTokens
}

export function createComponentTokens(theme: SemanticTheme): ComponentTokens {
  return {
    gameCard: createGameCardTokens(theme),
    gameButton: createGameButtonTokens(theme),
    gamePanel: createGamePanelTokens(theme),
    gameInput: createGameInputTokens(theme),
  }
}

// =============================================================================
// DEFAULT CYBER NEON COMPONENT TOKENS
// =============================================================================

export const cyberNeonComponentTokens = createComponentTokens(cyberNeonTheme)
