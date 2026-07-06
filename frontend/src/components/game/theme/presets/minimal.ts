import type { ThemePreset } from '../types'
/**
 * Minimal Theme Preset
 *
 * Based on Catppuccin Mocha's neutral base colors - a clean, professional
 * theme with carefully balanced grays and subtle accent colors.
 *
 * Color source: https://catppuccin.com/palette
 *
 * Design principles:
 * - Catppuccin's balanced neutral grays
 * - Subtle Lavender accent for refinement
 * - No glow effects for professional look
 * - Clean, sharp corners
 */

export const minimalPreset: ThemePreset = {
  name: 'minimal',
  displayName: 'Minimal',
  description: 'Based on Catppuccin - clean, professional with balanced grays and subtle accents',

  colors: {
    // Lavender as subtle primary (not overwhelming)
    primary: {
      base: '#b4befe',      // Catppuccin Lavender
      dim: '#9399b2',       // Overlay2
      glow: 'rgba(180, 190, 254, 0.2)',
      light: '#cdd6f4',     // Text
    },
    // Blue as secondary
    secondary: {
      base: '#89b4fa',      // Catppuccin Blue
      dim: '#7f849c',       // Overlay1
      glow: 'rgba(137, 180, 250, 0.2)',
      light: '#a5c4fc',
    },
    // Catppuccin Green
    success: {
      base: '#a6e3a1',
      dim: '#8dc787',
      glow: 'rgba(166, 227, 161, 0.2)',
      light: '#b8eab4',
    },
    // Catppuccin Red
    danger: {
      base: '#f38ba8',
      dim: '#d67593',
      glow: 'rgba(243, 139, 168, 0.2)',
      light: '#f6a1b8',
    },
    // Catppuccin Yellow
    warning: {
      base: '#f9e2af',
      dim: '#e0c99a',
      glow: 'rgba(249, 226, 175, 0.2)',
      light: '#fbeabf',
    },
    // Catppuccin Sapphire
    info: {
      base: '#74c7ec',
      dim: '#5fb2d6',
      glow: 'rgba(116, 199, 236, 0.2)',
      light: '#8dd1f0',
    },
    // --------------------------------------------------------------------
    // Lifecycle severity tones (Phase 6.6) — Catppuccin-aligned
    // See forge.ts for the rationale on distinctness from warning/danger/info.
    // --------------------------------------------------------------------
    // Catppuccin Peach — degraded (auto-recovering, amber)
    degraded: {
      base: '#fab387',
      dim: '#dc9a73',
      glow: 'rgba(250, 179, 135, 0.2)',
      light: '#fbc09a',
    },
    // Catppuccin Overlay1 — disabled (intentionally off, neutral)
    disabled: {
      base: '#7f849c',
      dim: '#6c7086',
      glow: 'rgba(127, 132, 156, 0.18)',
      light: '#9399b2',
    },
    // Catppuccin Sky — unknown (muted, distinct from Sapphire info)
    unknown: {
      base: '#89dceb',
      dim: '#74c4d1',
      glow: 'rgba(137, 220, 235, 0.18)',
      light: '#a0e3ef',
    },
  },

  surfaces: {
    dark: 'rgba(30, 30, 46, 0.98)',       // Catppuccin Base #1e1e2e
    medium: 'rgba(24, 24, 37, 0.96)',     // Catppuccin Mantle #181825
    light: 'rgba(49, 50, 68, 0.94)',      // Catppuccin Surface0 #313244
    transparent: 'rgba(24, 24, 37, 0.7)',
  },

  borders: {
    subtle: 'rgba(88, 91, 112, 0.2)',     // Surface2
    medium: 'rgba(88, 91, 112, 0.35)',
    bright: 'rgba(180, 190, 254, 0.3)',   // Lavender accent
  },

  text: {
    primary: '#cdd6f4',                   // Catppuccin Text
    secondary: 'rgba(186, 194, 222, 0.9)', // Subtext1 - bumped for readability
    muted: 'rgba(166, 173, 200, 0.72)',   // Subtext0 - raised floor for ≥3:1 contrast
    accent: '#b4befe',
  },

  typography: {
    display: '"Inter", system-ui, sans-serif',
    heading: '"Inter", system-ui, sans-serif',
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
    glowIntensity: 'none',
    borderStyle: 'rounded',
    animationSpeed: 'fast',
    enableBackdropBlur: false,
    enableAnimatedBorders: false,
    enableScanlines: false,
  },

  buttonVariants: {
    primary: {
      background: 'rgba(180, 190, 254, 0.12)',
      backgroundHover: 'rgba(180, 190, 254, 0.2)',
      text: '#cdd6f4',
      border: 'rgba(180, 190, 254, 0.25)',
      glow: 'transparent',
    },
    secondary: {
      background: 'transparent',
      backgroundHover: 'rgba(205, 214, 244, 0.06)',
      text: 'var(--game-text-primary)',
      border: 'rgba(88, 91, 112, 0.35)',
      glow: 'transparent',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(205, 214, 244, 0.04)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'transparent',
    },
    danger: {
      background: 'rgba(243, 139, 168, 0.12)',
      backgroundHover: 'rgba(243, 139, 168, 0.2)',
      text: '#f38ba8',
      border: 'rgba(243, 139, 168, 0.3)',
      glow: 'transparent',
    },
    success: {
      background: 'rgba(166, 227, 161, 0.12)',
      backgroundHover: 'rgba(166, 227, 161, 0.2)',
      text: '#a6e3a1',
      border: 'rgba(166, 227, 161, 0.3)',
      glow: 'transparent',
    },
  },
}

export default minimalPreset
