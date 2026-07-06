import type { ThemePreset } from '../types'
/**
 * Rose Theme Preset
 *
 * Based on the Rosé Pine color scheme - a soft, elegant theme with
 * gentle pink and mauve tones. One of the most popular modern themes.
 *
 * Color source: https://rosepinetheme.com/palette/
 *
 * Design principles:
 * - Rosé Pine's signature soft, muted pastels
 * - Gentle warmth without being overwhelming
 * - Low contrast for comfortable extended use
 * - Smooth, graceful animations
 */

export const rosePreset: ThemePreset = {
  name: 'rose',
  displayName: 'Rosé Pine',
  description: 'Based on Rosé Pine - soft, elegant pastels with gentle pink and mauve tones',

  colors: {
    // Rose is the signature color
    primary: {
      base: '#ebbcba',      // Rosé Pine Rose
      dim: '#d4a5a3',
      glow: 'rgba(235, 188, 186, 0.32)',
      light: '#f2d0ce',
    },
    // Iris for secondary accent
    secondary: {
      base: '#c4a7e7',      // Rosé Pine Iris
      dim: '#a98cd3',
      glow: 'rgba(196, 167, 231, 0.32)',
      light: '#d4bef0',
    },
    // Foam (teal-ish green) for success
    success: {
      base: '#9ccfd8',      // Rosé Pine Foam
      dim: '#7fbcc6',
      glow: 'rgba(156, 207, 216, 0.32)',
      light: '#b5dbe2',
    },
    // Love (soft red) for danger
    danger: {
      base: '#eb6f92',      // Rosé Pine Love
      dim: '#d65a7d',
      glow: 'rgba(235, 111, 146, 0.32)',
      light: '#f08aa7',
    },
    // Gold for warning
    warning: {
      base: '#f6c177',      // Rosé Pine Gold
      dim: '#e0a85e',
      glow: 'rgba(246, 193, 119, 0.32)',
      light: '#f8cf93',
    },
    // Pine for info
    info: {
      base: '#31748f',      // Rosé Pine Pine
      dim: '#285e75',
      glow: 'rgba(49, 116, 143, 0.32)',
      light: '#4a8ca6',
    },
  },

  surfaces: {
    dark: 'rgba(25, 23, 36, 0.98)',       // Rosé Pine Base #191724
    medium: 'rgba(31, 29, 46, 0.95)',     // Rosé Pine Surface #1f1d2e
    light: 'rgba(38, 35, 58, 0.92)',      // Rosé Pine Overlay #26233a
    transparent: 'rgba(25, 23, 36, 0.6)',
  },

  borders: {
    subtle: 'rgba(110, 106, 134, 0.15)',  // Based on Muted color
    medium: 'rgba(110, 106, 134, 0.25)',
    bright: 'rgba(235, 188, 186, 0.45)',  // Rose accent
  },

  text: {
    primary: '#e0def4',                   // Rosé Pine Text
    secondary: 'rgba(160, 156, 186, 0.92)', // Rosé Pine Subtle - bumped for readability
    muted: 'rgba(145, 140, 170, 0.78)',   // Lighter for ≥3:1 contrast on dark surface
    accent: '#ebbcba',
  },

  typography: {
    display: '"Lexend", "Inter", sans-serif',
    heading: '"Lexend", "Inter", sans-serif',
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
      text: '#191724',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'rgba(235, 188, 186, 0.12)',
      backgroundHover: 'rgba(235, 188, 186, 0.2)',
      text: 'var(--game-primary)',
      border: 'var(--game-primary-dim)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(224, 222, 244, 0.05)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(224, 222, 244, 0.2)',
    },
    danger: {
      background: 'linear-gradient(135deg, var(--game-danger) 0%, var(--game-danger-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-danger-light) 0%, var(--game-danger) 100%)',
      text: '#191724',
      border: 'var(--game-danger)',
      glow: 'var(--game-danger)',
    },
    success: {
      background: 'linear-gradient(135deg, var(--game-success) 0%, var(--game-success-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-success-light) 0%, var(--game-success) 100%)',
      text: '#191724',
      border: 'var(--game-success)',
      glow: 'var(--game-success)',
    },
  },
}

export default rosePreset
