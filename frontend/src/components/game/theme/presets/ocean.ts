import type { ThemePreset } from '../types'
/**
 * Ocean Theme Preset
 *
 * Based on the Nord Frost color palette - an arctic, north-bluish theme
 * inspired by the beauty of arctic landscapes and frozen seas.
 *
 * Color source: https://www.nordtheme.com/docs/colors-and-palettes
 *
 * Design principles:
 * - Nord's signature arctic blue-gray tones
 * - Frost colors for calm, focused accents
 * - Deep Polar Night backgrounds
 * - Clean, minimalist aesthetic
 */

export const oceanPreset: ThemePreset = {
  name: 'ocean',
  displayName: 'Nord',
  description: 'Based on Nord - arctic blue-gray tones inspired by frozen landscapes',

  colors: {
    // Nord Frost colors as primary palette
    primary: {
      base: '#88c0d0',      // Nord8 - Frost
      dim: '#5e81ac',       // Nord10 - Frost dark
      glow: 'rgba(136, 192, 208, 0.35)',
      light: '#8fbcbb',     // Nord7 - Frost light
    },
    secondary: {
      base: '#81a1c1',      // Nord9 - Frost
      dim: '#5e81ac',       // Nord10
      glow: 'rgba(129, 161, 193, 0.35)',
      light: '#88c0d0',
    },
    // Nord Aurora Green
    success: {
      base: '#a3be8c',      // Nord14
      dim: '#8faa78',
      glow: 'rgba(163, 190, 140, 0.35)',
      light: '#b4cba0',
    },
    // Nord Aurora Red
    danger: {
      base: '#bf616a',      // Nord11
      dim: '#a5545c',
      glow: 'rgba(191, 97, 106, 0.35)',
      light: '#d08086',
    },
    // Nord Aurora Yellow
    warning: {
      base: '#ebcb8b',      // Nord13
      dim: '#d4b576',
      glow: 'rgba(235, 203, 139, 0.35)',
      light: '#f0d8a4',
    },
    // Nord Aurora Purple
    info: {
      base: '#b48ead',      // Nord15
      dim: '#9e7997',
      glow: 'rgba(180, 142, 173, 0.35)',
      light: '#c5a4bf',
    },
  },

  surfaces: {
    dark: 'rgba(46, 52, 64, 0.98)',       // Nord0 - Polar Night
    medium: 'rgba(59, 66, 82, 0.95)',     // Nord1 - Polar Night
    light: 'rgba(67, 76, 94, 0.92)',      // Nord2 - Polar Night
    transparent: 'rgba(46, 52, 64, 0.65)',
  },

  borders: {
    subtle: 'rgba(76, 86, 106, 0.3)',     // Nord3
    medium: 'rgba(76, 86, 106, 0.5)',
    bright: 'rgba(136, 192, 208, 0.5)',   // Frost accent
  },

  text: {
    primary: '#eceff4',                   // Nord6 - Snow Storm
    secondary: 'rgba(216, 222, 233, 0.88)', // Nord4 - Snow Storm, bumped for readability
    muted: 'rgba(145, 155, 175, 0.75)',   // Lighter gray-blue for ≥3:1 contrast
    accent: '#88c0d0',
  },

  typography: {
    display: '"Plus Jakarta Sans", "Inter", sans-serif',
    heading: '"Plus Jakarta Sans", "Inter", sans-serif',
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
    animationSpeed: 'normal',
    enableBackdropBlur: true,
    enableAnimatedBorders: false,
    enableScanlines: false,
  },

  buttonVariants: {
    primary: {
      background: 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-primary-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-primary-light) 0%, var(--game-primary) 100%)',
      text: '#2e3440',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'rgba(136, 192, 208, 0.12)',
      backgroundHover: 'rgba(136, 192, 208, 0.2)',
      text: 'var(--game-primary)',
      border: 'var(--game-primary-dim)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(236, 239, 244, 0.06)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(236, 239, 244, 0.2)',
    },
    danger: {
      background: 'linear-gradient(135deg, var(--game-danger) 0%, var(--game-danger-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-danger-light) 0%, var(--game-danger) 100%)',
      text: '#2e3440',
      border: 'var(--game-danger)',
      glow: 'var(--game-danger)',
    },
    success: {
      background: 'linear-gradient(135deg, var(--game-success) 0%, var(--game-success-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-success-light) 0%, var(--game-success) 100%)',
      text: '#2e3440',
      border: 'var(--game-success)',
      glow: 'var(--game-success)',
    },
  },
}

export default oceanPreset
