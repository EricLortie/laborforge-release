import type { ThemePreset } from '../types'
/**
 * Forest Theme Preset
 *
 * Based on Tailwind CSS green palette - a nature-inspired theme with
 * calming greens and earthy accents. Designed for extended use.
 *
 * Color source: https://tailwindcss.com/docs/customizing-colors
 *
 * Design principles:
 * - Tailwind's green-500/600 as primary greens
 * - Lime secondary for natural variation
 * - Teal info color for organic feel
 * - Deep forest backgrounds
 * - Subtle, natural glow effects
 */

export const forestPreset: ThemePreset = {
  name: 'forest',
  displayName: 'Forest',
  description: 'A nature-inspired theme with calming greens and organic warmth',

  colors: {
    primary: {
      base: '#22c55e',
      dim: '#16a34a',
      glow: 'rgba(34, 197, 94, 0.3)',
      light: '#4ade80',
    },
    secondary: {
      base: '#a3e635',
      dim: '#84cc16',
      glow: 'rgba(163, 230, 53, 0.3)',
      light: '#bef264',
    },
    success: {
      base: '#10b981',
      dim: '#059669',
      glow: 'rgba(16, 185, 129, 0.3)',
      light: '#34d399',
    },
    danger: {
      base: '#ef4444',
      dim: '#dc2626',
      glow: 'rgba(239, 68, 68, 0.3)',
      light: '#f87171',
    },
    warning: {
      base: '#eab308',
      dim: '#ca8a04',
      glow: 'rgba(234, 179, 8, 0.3)',
      light: '#facc15',
    },
    info: {
      base: '#14b8a6',
      dim: '#0d9488',
      glow: 'rgba(20, 184, 166, 0.3)',
      light: '#2dd4bf',
    },
  },

  surfaces: {
    dark: 'rgba(12, 20, 15, 0.98)',
    medium: 'rgba(18, 30, 22, 0.94)',
    light: 'rgba(25, 42, 32, 0.9)',
    transparent: 'rgba(18, 30, 22, 0.6)',
  },

  borders: {
    subtle: 'rgba(34, 197, 94, 0.1)',
    medium: 'rgba(34, 197, 94, 0.18)',
    bright: 'rgba(34, 197, 94, 0.45)',
  },

  text: {
    primary: 'rgba(240, 253, 244, 0.95)',
    secondary: 'rgba(220, 252, 231, 0.88)', // Bumped for ≥4.5:1 contrast
    muted: 'rgba(187, 247, 208, 0.68)',     // Raised from 0.5 for ≥3:1 contrast
    accent: '#4ade80',
  },

  typography: {
    display: '"DM Sans", "Inter", sans-serif',
    heading: '"DM Sans", "Inter", sans-serif',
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
      text: '#0c140f',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'rgba(34, 197, 94, 0.1)',
      backgroundHover: 'rgba(34, 197, 94, 0.2)',
      text: 'var(--game-primary)',
      border: 'var(--game-primary-dim)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(240, 253, 244, 0.05)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(240, 253, 244, 0.2)',
    },
    danger: {
      background: 'linear-gradient(135deg, var(--game-danger) 0%, var(--game-danger-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-danger-light) 0%, var(--game-danger) 100%)',
      text: '#ffffff',
      border: 'var(--game-danger)',
      glow: 'var(--game-danger)',
    },
    success: {
      background: 'linear-gradient(135deg, var(--game-success) 0%, var(--game-success-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-success-light) 0%, var(--game-success) 100%)',
      text: '#0c140f',
      border: 'var(--game-success)',
      glow: 'var(--game-success)',
    },
  },
}

export default forestPreset
