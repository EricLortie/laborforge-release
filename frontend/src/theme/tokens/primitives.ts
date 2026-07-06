
/**
 * Primitive Tokens - Raw design values
 *
 * These are the foundational values that semantic tokens reference.
 * Never use these directly in components - always go through semantic tokens.
 */

// =============================================================================
// COLOR SCALES
// =============================================================================

export const colors = {
  // Neutrals (used for backgrounds, text, borders)
  neutral: {
    0: '#000000',
    50: '#0a0a0f',
    100: '#121218',
    150: '#1a1a24',
    200: '#222230',
    300: '#32324a',
    400: '#484866',
    500: '#606080',
    600: '#8080a0',
    700: '#a0a0c0',
    800: '#c0c0d8',
    900: '#e0e0f0',
    950: '#f0f0f8',
    1000: '#ffffff',
  },

  // Cyber Cyan (primary for Cyber Neon theme)
  cyan: {
    50: '#e0ffff',
    100: '#b3ffff',
    200: '#80ffff',
    300: '#4dffff',
    400: '#1affff',
    500: '#00f0ff',  // Main cyber cyan
    600: '#00c4d4',
    700: '#0099a8',
    800: '#006d7a',
    900: '#00424d',
    950: '#002129',
  },

  // Hot Pink (accent for Cyber Neon theme)
  pink: {
    50: '#fff0f8',
    100: '#ffe0f0',
    200: '#ffc0e0',
    300: '#ff90c8',
    400: '#ff60b0',
    500: '#ff00aa',  // Main hot pink
    600: '#d4008c',
    700: '#a8006e',
    800: '#7a0050',
    900: '#4d0032',
    950: '#290019',
  },

  // Electric Purple (secondary option)
  purple: {
    50: '#f8f0ff',
    100: '#f0e0ff',
    200: '#e0c0ff',
    300: '#c890ff',
    400: '#b060ff',
    500: '#9000ff',
    600: '#7400d4',
    700: '#5800a8',
    800: '#3c007a',
    900: '#20004d',
    950: '#100029',
  },

  // Neon Green (success/positive)
  green: {
    50: '#e8fff0',
    100: '#c0ffe0',
    200: '#90ffc8',
    300: '#60ffb0',
    400: '#30ff98',
    500: '#00ff80',
    600: '#00d468',
    700: '#00a850',
    800: '#007a3a',
    900: '#004d24',
    950: '#002912',
  },

  // Warning Orange
  orange: {
    50: '#fff8e8',
    100: '#ffe8c0',
    200: '#ffd090',
    300: '#ffb860',
    400: '#ffa030',
    500: '#ff8800',
    600: '#d47000',
    700: '#a85800',
    800: '#7a4000',
    900: '#4d2800',
    950: '#291400',
  },

  // Error Red
  red: {
    50: '#fff0f0',
    100: '#ffe0e0',
    200: '#ffc0c0',
    300: '#ff9090',
    400: '#ff6060',
    500: '#ff3030',
    600: '#d42020',
    700: '#a81818',
    800: '#7a1010',
    900: '#4d0808',
    950: '#290404',
  },

  // Info Blue
  blue: {
    50: '#f0f8ff',
    100: '#e0f0ff',
    200: '#c0e0ff',
    300: '#90c8ff',
    400: '#60b0ff',
    500: '#3090ff',
    600: '#2070d4',
    700: '#1850a8',
    800: '#10387a',
    900: '#08204d',
    950: '#041029',
  },
} as const

// =============================================================================
// TYPOGRAPHY
// =============================================================================

export const fontFamilies = {
  // Display/Heading fonts - bold, impactful
  display: '"Orbitron", "Rajdhani", "Exo 2", sans-serif',

  // Body text - readable, clean
  body: '"Inter", "Roboto", "Helvetica Neue", sans-serif',

  // Monospace - code, data
  mono: '"JetBrains Mono", "Fira Code", "Consolas", monospace',

  // Accent - special UI elements
  accent: '"Audiowide", "Electrolize", sans-serif',
} as const

export const fontSizes = {
  xs: '0.75rem',     // 12px
  sm: '0.875rem',    // 14px
  base: '1rem',      // 16px
  lg: '1.125rem',    // 18px
  xl: '1.25rem',     // 20px
  '2xl': '1.5rem',   // 24px
  '3xl': '1.875rem', // 30px
  '4xl': '2.25rem',  // 36px
  '5xl': '3rem',     // 48px
  '6xl': '3.75rem',  // 60px
  '7xl': '4.5rem',   // 72px
} as const

export const fontWeights = {
  thin: 100,
  light: 300,
  normal: 400,
  medium: 500,
  semibold: 600,
  bold: 700,
  extrabold: 800,
  black: 900,
} as const

export const lineHeights = {
  none: 1,
  tight: 1.25,
  snug: 1.375,
  normal: 1.5,
  relaxed: 1.625,
  loose: 2,
} as const

// =============================================================================
// SPACING
// =============================================================================

export const spacing = {
  0: '0',
  px: '1px',
  0.5: '0.125rem',  // 2px
  1: '0.25rem',     // 4px
  1.5: '0.375rem',  // 6px
  2: '0.5rem',      // 8px
  2.5: '0.625rem',  // 10px
  3: '0.75rem',     // 12px
  3.5: '0.875rem',  // 14px
  4: '1rem',        // 16px
  5: '1.25rem',     // 20px
  6: '1.5rem',      // 24px
  7: '1.75rem',     // 28px
  8: '2rem',        // 32px
  9: '2.25rem',     // 36px
  10: '2.5rem',     // 40px
  11: '2.75rem',    // 44px
  12: '3rem',       // 48px
  14: '3.5rem',     // 56px
  16: '4rem',       // 64px
  20: '5rem',       // 80px
  24: '6rem',       // 96px
  28: '7rem',       // 112px
  32: '8rem',       // 128px
} as const

// =============================================================================
// BORDERS & RADII
// =============================================================================

export const borderWidths = {
  none: '0',
  thin: '1px',
  medium: '2px',
  thick: '3px',
  heavy: '4px',
} as const

export const borderRadii = {
  none: '0',
  sm: '0.25rem',    // 4px
  base: '0.5rem',   // 8px
  md: '0.75rem',    // 12px
  lg: '1rem',       // 16px
  xl: '1.5rem',     // 24px
  '2xl': '2rem',    // 32px
  full: '9999px',
} as const

// =============================================================================
// SHADOWS & EFFECTS
// =============================================================================

export const shadows = {
  none: 'none',
  sm: '0 1px 2px rgba(0, 0, 0, 0.3)',
  base: '0 2px 4px rgba(0, 0, 0, 0.4)',
  md: '0 4px 8px rgba(0, 0, 0, 0.4)',
  lg: '0 8px 16px rgba(0, 0, 0, 0.4)',
  xl: '0 12px 24px rgba(0, 0, 0, 0.5)',
  '2xl': '0 24px 48px rgba(0, 0, 0, 0.5)',
  inner: 'inset 0 2px 4px rgba(0, 0, 0, 0.3)',
} as const

export const blurs = {
  none: '0',
  sm: '4px',
  base: '8px',
  md: '12px',
  lg: '16px',
  xl: '24px',
  '2xl': '40px',
  '3xl': '64px',
} as const

// =============================================================================
// ANIMATION TIMING
// =============================================================================

export const durations = {
  instant: '0ms',
  fastest: '50ms',
  faster: '100ms',
  fast: '150ms',
  normal: '250ms',
  slow: '400ms',
  slower: '600ms',
  slowest: '1000ms',
} as const

export const easings = {
  linear: 'linear',
  easeIn: 'cubic-bezier(0.4, 0, 1, 1)',
  easeOut: 'cubic-bezier(0, 0, 0.2, 1)',
  easeInOut: 'cubic-bezier(0.4, 0, 0.2, 1)',
  easeInExpo: 'cubic-bezier(0.7, 0, 0.84, 0)',
  easeOutExpo: 'cubic-bezier(0.16, 1, 0.3, 1)',
  easeInOutExpo: 'cubic-bezier(0.87, 0, 0.13, 1)',
  spring: 'cubic-bezier(0.175, 0.885, 0.32, 1.275)',
} as const

// =============================================================================
// Z-INDEX LAYERS
// =============================================================================

export const zIndices = {
  hide: -1,
  base: 0,
  docked: 10,
  dropdown: 1000,
  sticky: 1100,
  banner: 1200,
  overlay: 1300,
  modal: 1400,
  popover: 1500,
  toast: 1600,
  tooltip: 1700,
  cursor: 1800,
} as const

// =============================================================================
// BREAKPOINTS
// =============================================================================

export const breakpoints = {
  xs: '0px',
  sm: '640px',
  md: '768px',
  lg: '1024px',
  xl: '1280px',
  '2xl': '1536px',
} as const
