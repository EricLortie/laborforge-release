import type { ThemePreset } from '../types'
/**
 * Sunset Theme Preset
 *
 * Based on Catppuccin's warm accent colors - Peach, Flamingo, and Maroon
 * create an energetic, golden-hour inspired palette.
 *
 * Color source: https://catppuccin.com/palette
 *
 * Design principles:
 * - Catppuccin's warm Peach as primary
 * - Flamingo/Rosewater for secondary warmth
 * - Dark Catppuccin base for contrast
 * - High glow for dramatic sunset effect
 */

export const sunsetPreset: ThemePreset = {
  name: 'sunset',
  displayName: 'Sunset',
  description: 'Based on Catppuccin - warm peach and coral tones inspired by golden hour',

  colors: {
    // Catppuccin Peach as primary
    primary: {
      base: '#fab387',      // Catppuccin Peach
      dim: '#e09a74',
      glow: 'rgba(250, 179, 135, 0.4)',
      light: '#fcc5a0',
    },
    // Catppuccin Flamingo as secondary
    secondary: {
      base: '#f2cdcd',      // Catppuccin Flamingo
      dim: '#eba0ac',       // Catppuccin Maroon
      glow: 'rgba(242, 205, 205, 0.35)',
      light: '#f5e0dc',     // Catppuccin Rosewater
    },
    // Catppuccin Green
    success: {
      base: '#a6e3a1',
      dim: '#8dc787',
      glow: 'rgba(166, 227, 161, 0.35)',
      light: '#b8eab4',
    },
    // Catppuccin Red
    danger: {
      base: '#f38ba8',
      dim: '#d67593',
      glow: 'rgba(243, 139, 168, 0.4)',
      light: '#f6a1b8',
    },
    // Catppuccin Yellow
    warning: {
      base: '#f9e2af',
      dim: '#e0c99a',
      glow: 'rgba(249, 226, 175, 0.4)',
      light: '#fbeabf',
    },
    // Catppuccin Teal
    info: {
      base: '#94e2d5',
      dim: '#7ac9bd',
      glow: 'rgba(148, 226, 213, 0.35)',
      light: '#a9e9de',
    },
  },

  surfaces: {
    dark: 'rgba(30, 30, 46, 0.98)',       // Catppuccin Base #1e1e2e
    medium: 'rgba(24, 24, 37, 0.94)',     // Catppuccin Mantle
    light: 'rgba(49, 50, 68, 0.9)',       // Catppuccin Surface0
    transparent: 'rgba(24, 24, 37, 0.6)',
  },

  borders: {
    subtle: 'rgba(250, 179, 135, 0.12)',  // Peach tint
    medium: 'rgba(250, 179, 135, 0.22)',
    bright: 'rgba(250, 179, 135, 0.55)',
  },

  text: {
    primary: '#cdd6f4',                   // Catppuccin Text
    secondary: 'rgba(186, 194, 222, 0.9)', // Subtext1 - bumped for readability
    muted: 'rgba(166, 173, 200, 0.72)',   // Raised from 0.55 for ≥3:1 contrast
    accent: '#fab387',
  },

  typography: {
    display: '"Outfit", "Inter", sans-serif',
    heading: '"Outfit", "Inter", sans-serif',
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
    glowIntensity: 'high',
    borderStyle: 'rounded',
    animationSpeed: 'fast',
    enableBackdropBlur: true,
    enableAnimatedBorders: true,
    enableScanlines: false,
  },

  buttonVariants: {
    primary: {
      background: 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-primary-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-primary-light) 0%, var(--game-primary) 100%)',
      text: '#1e1e2e',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'rgba(250, 179, 135, 0.12)',
      backgroundHover: 'rgba(250, 179, 135, 0.22)',
      text: 'var(--game-primary)',
      border: 'var(--game-primary-dim)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(205, 214, 244, 0.06)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(205, 214, 244, 0.2)',
    },
    danger: {
      background: 'linear-gradient(135deg, var(--game-danger) 0%, var(--game-danger-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-danger-light) 0%, var(--game-danger) 100%)',
      text: '#1e1e2e',
      border: 'var(--game-danger)',
      glow: 'var(--game-danger)',
    },
    success: {
      background: 'linear-gradient(135deg, var(--game-success) 0%, var(--game-success-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-success-light) 0%, var(--game-success) 100%)',
      text: '#1e1e2e',
      border: 'var(--game-success)',
      glow: 'var(--game-success)',
    },
  },
}

export default sunsetPreset
