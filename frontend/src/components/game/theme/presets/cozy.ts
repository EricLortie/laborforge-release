import type { ThemePreset } from '../types'
/**
 * Cozy Theme Preset
 *
 * Based on the Gruvbox color scheme - a retro groove theme with
 * warm, earthy tones. One of the most beloved "easy on the eyes" themes.
 *
 * Color source: https://github.com/morhetz/gruvbox
 *
 * Design principles:
 * - Gruvbox's signature warm brown backgrounds
 * - Retro, earthy accent colors
 * - Comfortable for extended use
 * - Rounded, friendly shapes
 */

export const cozyPreset: ThemePreset = {
  name: 'cozy',
  displayName: 'Gruvbox',
  description: 'Based on Gruvbox - warm retro groove with earthy, comfortable tones',

  colors: {
    // Gruvbox Orange as primary (warm and inviting)
    primary: {
      base: '#fe8019',      // Gruvbox Bright Orange
      dim: '#d65d0e',       // Gruvbox Orange
      glow: 'rgba(254, 128, 25, 0.3)',
      light: '#fabd2f',     // Faded toward yellow
    },
    // Gruvbox Purple as secondary
    secondary: {
      base: '#d3869b',      // Gruvbox Bright Purple
      dim: '#b16286',       // Gruvbox Purple
      glow: 'rgba(211, 134, 155, 0.3)',
      light: '#e0a3b3',
    },
    // Gruvbox Green for success
    success: {
      base: '#b8bb26',      // Gruvbox Bright Green
      dim: '#98971a',       // Gruvbox Green
      glow: 'rgba(184, 187, 38, 0.3)',
      light: '#c9cc4c',
    },
    // Gruvbox Red for danger
    danger: {
      base: '#fb4934',      // Gruvbox Bright Red
      dim: '#cc241d',       // Gruvbox Red
      glow: 'rgba(251, 73, 52, 0.3)',
      light: '#fc6e5e',
    },
    // Gruvbox Yellow for warning
    warning: {
      base: '#fabd2f',      // Gruvbox Bright Yellow
      dim: '#d79921',       // Gruvbox Yellow
      glow: 'rgba(250, 189, 47, 0.3)',
      light: '#fbcc5c',
    },
    // Gruvbox Blue for info
    info: {
      base: '#83a598',      // Gruvbox Bright Aqua
      dim: '#458588',       // Gruvbox Blue/Aqua
      glow: 'rgba(131, 165, 152, 0.3)',
      light: '#9db9ae',
    },
  },

  surfaces: {
    dark: 'rgba(40, 40, 40, 0.98)',       // Gruvbox dark0 #282828
    medium: 'rgba(60, 56, 54, 0.95)',     // Gruvbox dark1 #3c3836
    light: 'rgba(80, 73, 69, 0.9)',       // Gruvbox dark2 #504945
    transparent: 'rgba(40, 40, 40, 0.6)',
  },

  borders: {
    subtle: 'rgba(168, 153, 132, 0.12)',  // Gruvbox gray
    medium: 'rgba(168, 153, 132, 0.2)',
    bright: 'rgba(254, 128, 25, 0.4)',    // Orange accent
  },

  text: {
    primary: '#ebdbb2',                   // Gruvbox light1
    secondary: 'rgba(213, 196, 161, 0.9)', // Gruvbox light2 - bumped for readability
    muted: 'rgba(180, 165, 145, 0.78)',   // Lighter warm gray for ≥3:1 contrast
    accent: '#fe8019',
  },

  typography: {
    display: '"Poppins", "Inter", sans-serif',
    heading: '"Poppins", "Inter", sans-serif',
    body: '"Inter", system-ui, sans-serif',
  },

  spacing: {
    xs: '4px',
    sm: '8px',
    md: '12px',
    lg: '16px',
    xl: '20px',
    '2xl': '24px',
    '3xl': '32px',
    '4xl': '40px',
  },

  effects: {
    glowIntensity: 'low',
    borderStyle: 'rounded',
    animationSpeed: 'slow',
    enableBackdropBlur: true,
    enableAnimatedBorders: false,
    enableScanlines: false,
  },

  buttonVariants: {
    primary: {
      background: 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-primary-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-primary-light) 0%, var(--game-primary) 100%)',
      text: '#282828',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'rgba(254, 128, 25, 0.12)',
      backgroundHover: 'rgba(254, 128, 25, 0.22)',
      text: 'var(--game-primary)',
      border: 'var(--game-primary-dim)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(235, 219, 178, 0.06)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(235, 219, 178, 0.2)',
    },
    danger: {
      background: 'linear-gradient(135deg, var(--game-danger) 0%, var(--game-danger-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-danger-light) 0%, var(--game-danger) 100%)',
      text: '#282828',
      border: 'var(--game-danger)',
      glow: 'var(--game-danger)',
    },
    success: {
      background: 'linear-gradient(135deg, var(--game-success) 0%, var(--game-success-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-success-light) 0%, var(--game-success) 100%)',
      text: '#282828',
      border: 'var(--game-success)',
      glow: 'var(--game-success)',
    },
  },
}

export default cozyPreset
