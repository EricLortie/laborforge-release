import {
  borderRadii,
  colors,
  durations,
  easings,
  fontFamilies,
  fontSizes,
  fontWeights,
  spacing
} from './primitives'
/**
 * Semantic Tokens - Purpose-based design values
 *
 * These tokens give meaning to primitive values.
 * Components should primarily use these tokens.
 */



// =============================================================================
// THEME MODE TYPE
// =============================================================================

export type ThemeMode = 'dark' | 'light'

// =============================================================================
// SEMANTIC COLOR TOKENS
// =============================================================================

export interface SemanticColors {
  // Brand colors
  primary: {
    default: string
    hover: string
    active: string
    muted: string
    subtle: string
  }
  secondary: {
    default: string
    hover: string
    active: string
    muted: string
    subtle: string
  }
  accent: {
    default: string
    hover: string
    active: string
    muted: string
    subtle: string
  }

  // Backgrounds
  background: {
    base: string        // Deepest background
    elevated: string    // Cards, panels
    overlay: string     // Modal backdrops
    spotlight: string   // Highlighted areas
  }

  // Surfaces (interactive areas)
  surface: {
    default: string
    hover: string
    active: string
    disabled: string
  }

  // Text colors
  text: {
    primary: string
    secondary: string
    muted: string
    disabled: string
    inverse: string
    link: string
    linkHover: string
  }

  // Borders
  border: {
    default: string
    muted: string
    focus: string
    error: string
  }

  // Semantic states
  success: {
    default: string
    muted: string
    text: string
  }
  warning: {
    default: string
    muted: string
    text: string
  }
  error: {
    default: string
    muted: string
    text: string
  }
  info: {
    default: string
    muted: string
    text: string
  }

  // Glow effects (key for video game aesthetic)
  glow: {
    primary: string
    secondary: string
    accent: string
    success: string
    error: string
  }
}

// =============================================================================
// CYBER NEON SEMANTIC COLORS
// =============================================================================

export const cyberNeonColors: SemanticColors = {
  primary: {
    default: colors.cyan[500],
    hover: colors.cyan[400],
    active: colors.cyan[600],
    muted: colors.cyan[700],
    subtle: `${colors.cyan[500]}20`,
  },
  secondary: {
    default: colors.purple[500],
    hover: colors.purple[400],
    active: colors.purple[600],
    muted: colors.purple[700],
    subtle: `${colors.purple[500]}20`,
  },
  accent: {
    default: colors.pink[500],
    hover: colors.pink[400],
    active: colors.pink[600],
    muted: colors.pink[700],
    subtle: `${colors.pink[500]}20`,
  },
  background: {
    base: colors.neutral[50],
    elevated: colors.neutral[100],
    overlay: `${colors.neutral[0]}cc`,
    spotlight: colors.neutral[150],
  },
  surface: {
    default: `${colors.neutral[200]}80`,
    hover: `${colors.neutral[200]}cc`,
    active: colors.neutral[300],
    disabled: `${colors.neutral[300]}40`,
  },
  text: {
    primary: colors.neutral[900],
    secondary: colors.neutral[700],
    muted: colors.neutral[500],
    disabled: colors.neutral[400],
    inverse: colors.neutral[50],
    link: colors.cyan[500],
    linkHover: colors.cyan[400],
  },
  border: {
    default: `${colors.neutral[400]}40`,
    muted: `${colors.neutral[400]}20`,
    focus: colors.cyan[500],
    error: colors.red[500],
  },
  success: {
    default: colors.green[500],
    muted: `${colors.green[500]}30`,
    text: colors.green[400],
  },
  warning: {
    default: colors.orange[500],
    muted: `${colors.orange[500]}30`,
    text: colors.orange[400],
  },
  error: {
    default: colors.red[500],
    muted: `${colors.red[500]}30`,
    text: colors.red[400],
  },
  info: {
    default: colors.blue[500],
    muted: `${colors.blue[500]}30`,
    text: colors.blue[400],
  },
  glow: {
    primary: `0 0 20px ${colors.cyan[500]}60, 0 0 40px ${colors.cyan[500]}30`,
    secondary: `0 0 20px ${colors.purple[500]}60, 0 0 40px ${colors.purple[500]}30`,
    accent: `0 0 20px ${colors.pink[500]}60, 0 0 40px ${colors.pink[500]}30`,
    success: `0 0 20px ${colors.green[500]}60, 0 0 40px ${colors.green[500]}30`,
    error: `0 0 20px ${colors.red[500]}60, 0 0 40px ${colors.red[500]}30`,
  },
}

// =============================================================================
// SEMANTIC TYPOGRAPHY
// =============================================================================

export interface SemanticTypography {
  fontFamily: {
    heading: string
    body: string
    mono: string
    accent: string
  }
  fontSize: {
    xs: string
    sm: string
    base: string
    lg: string
    xl: string
    '2xl': string
    '3xl': string
    '4xl': string
    '5xl': string
  }
  fontWeight: {
    normal: number
    medium: number
    semibold: number
    bold: number
  }
  heading: {
    h1: { fontSize: string; fontWeight: number; lineHeight: number }
    h2: { fontSize: string; fontWeight: number; lineHeight: number }
    h3: { fontSize: string; fontWeight: number; lineHeight: number }
    h4: { fontSize: string; fontWeight: number; lineHeight: number }
    h5: { fontSize: string; fontWeight: number; lineHeight: number }
    h6: { fontSize: string; fontWeight: number; lineHeight: number }
  }
}

export const cyberNeonTypography: SemanticTypography = {
  fontFamily: {
    heading: fontFamilies.display,
    body: fontFamilies.body,
    mono: fontFamilies.mono,
    accent: fontFamilies.accent,
  },
  fontSize: {
    xs: fontSizes.xs,
    sm: fontSizes.sm,
    base: fontSizes.base,
    lg: fontSizes.lg,
    xl: fontSizes.xl,
    '2xl': fontSizes['2xl'],
    '3xl': fontSizes['3xl'],
    '4xl': fontSizes['4xl'],
    '5xl': fontSizes['5xl'],
  },
  fontWeight: {
    normal: fontWeights.normal,
    medium: fontWeights.medium,
    semibold: fontWeights.semibold,
    bold: fontWeights.bold,
  },
  heading: {
    h1: { fontSize: fontSizes['5xl'], fontWeight: fontWeights.bold, lineHeight: 1.1 },
    h2: { fontSize: fontSizes['4xl'], fontWeight: fontWeights.bold, lineHeight: 1.2 },
    h3: { fontSize: fontSizes['3xl'], fontWeight: fontWeights.semibold, lineHeight: 1.25 },
    h4: { fontSize: fontSizes['2xl'], fontWeight: fontWeights.semibold, lineHeight: 1.3 },
    h5: { fontSize: fontSizes.xl, fontWeight: fontWeights.medium, lineHeight: 1.4 },
    h6: { fontSize: fontSizes.lg, fontWeight: fontWeights.medium, lineHeight: 1.4 },
  },
}

// =============================================================================
// SEMANTIC SPACING
// =============================================================================

export interface SemanticSpacing {
  component: {
    paddingXs: string
    paddingSm: string
    paddingMd: string
    paddingLg: string
    paddingXl: string
  }
  layout: {
    gapSm: string
    gapMd: string
    gapLg: string
    gapXl: string
    sectionPadding: string
    containerMaxWidth: string
  }
}

export const cyberNeonSpacing: SemanticSpacing = {
  component: {
    paddingXs: spacing[1],
    paddingSm: spacing[2],
    paddingMd: spacing[4],
    paddingLg: spacing[6],
    paddingXl: spacing[8],
  },
  layout: {
    gapSm: spacing[2],
    gapMd: spacing[4],
    gapLg: spacing[6],
    gapXl: spacing[8],
    sectionPadding: spacing[8],
    containerMaxWidth: '1400px',
  },
}

// =============================================================================
// SEMANTIC EFFECTS
// =============================================================================

export interface SemanticEffects {
  borderRadius: {
    none: string
    sm: string
    md: string
    lg: string
    xl: string
    full: string
  }
  blur: {
    sm: string
    md: string
    lg: string
    backdrop: string
  }
  transition: {
    fast: string
    normal: string
    slow: string
  }
  animation: {
    duration: {
      fast: string
      normal: string
      slow: string
    }
    easing: {
      default: string
      easeOut: string
      spring: string
    }
  }
}

export const cyberNeonEffects: SemanticEffects = {
  borderRadius: {
    none: borderRadii.none,
    sm: borderRadii.sm,
    md: borderRadii.base,
    lg: borderRadii.lg,
    xl: borderRadii.xl,
    full: borderRadii.full,
  },
  blur: {
    sm: '4px',
    md: '8px',
    lg: '16px',
    backdrop: '12px',
  },
  transition: {
    fast: `${durations.fast} ${easings.easeOut}`,
    normal: `${durations.normal} ${easings.easeOut}`,
    slow: `${durations.slow} ${easings.easeOut}`,
  },
  animation: {
    duration: {
      fast: durations.fast,
      normal: durations.normal,
      slow: durations.slow,
    },
    easing: {
      default: easings.easeOut,
      easeOut: easings.easeOutExpo,
      spring: easings.spring,
    },
  },
}

// =============================================================================
// COMPLETE SEMANTIC THEME
// =============================================================================

export interface SemanticTheme {
  colors: SemanticColors
  typography: SemanticTypography
  spacing: SemanticSpacing
  effects: SemanticEffects
}

export const cyberNeonTheme: SemanticTheme = {
  colors: cyberNeonColors,
  typography: cyberNeonTypography,
  spacing: cyberNeonSpacing,
  effects: cyberNeonEffects,
}
