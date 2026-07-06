import type { ThemePreset } from '../types'
/**
 * Aurora Theme Preset
 *
 * Based on the Nord Aurora color palette - ethereal colors inspired by
 * the Aurora Borealis (Northern Lights). Uses the vibrant accent colors
 * from Nord with mystical, shifting undertones.
 *
 * Color source: https://www.nordtheme.com/docs/colors-and-palettes
 *
 * Design principles:
 * - Nord Aurora's magical, shifting colors
 * - Green/teal primary inspired by actual auroras
 * - Purple secondary for mystical depth
 * - High glow for ethereal effect
 */

export const auroraPreset: ThemePreset = {
  name: 'aurora',
  displayName: 'Aurora',
  description: 'Based on Nord Aurora - ethereal colors inspired by the Northern Lights',

  colors: {
    // Green (most common aurora color) as primary
    primary: {
      base: '#a3be8c',      // Nord14 - Aurora Green
      dim: '#8faa78',
      glow: 'rgba(163, 190, 140, 0.4)',
      light: '#b8cf9f',
    },
    // Purple (rare aurora color) as secondary
    secondary: {
      base: '#b48ead',      // Nord15 - Aurora Purple
      dim: '#9e7997',
      glow: 'rgba(180, 142, 173, 0.4)',
      light: '#c7a6c0',
    },
    // Teal/Frost for success (aurora often has teal)
    success: {
      base: '#8fbcbb',      // Nord7 - Frost
      dim: '#7aa8a7',
      glow: 'rgba(143, 188, 187, 0.35)',
      light: '#a5cccc',
    },
    // Nord Aurora Red for danger
    danger: {
      base: '#bf616a',      // Nord11
      dim: '#a5545c',
      glow: 'rgba(191, 97, 106, 0.35)',
      light: '#d08086',
    },
    // Nord Aurora Yellow for warning
    warning: {
      base: '#ebcb8b',      // Nord13
      dim: '#d4b576',
      glow: 'rgba(235, 203, 139, 0.35)',
      light: '#f0d8a4',
    },
    // Nord Frost for info (blue tones)
    info: {
      base: '#81a1c1',      // Nord9 - Frost
      dim: '#5e81ac',       // Nord10
      glow: 'rgba(129, 161, 193, 0.35)',
      light: '#96b4d0',
    },
  },

  surfaces: {
    dark: 'rgba(46, 52, 64, 0.98)',       // Nord0 - Polar Night
    medium: 'rgba(59, 66, 82, 0.94)',     // Nord1
    light: 'rgba(67, 76, 94, 0.9)',       // Nord2
    transparent: 'rgba(46, 52, 64, 0.65)',
  },

  borders: {
    subtle: 'rgba(163, 190, 140, 0.12)',  // Green tint
    medium: 'rgba(163, 190, 140, 0.22)',
    bright: 'rgba(163, 190, 140, 0.5)',
  },

  text: {
    primary: '#eceff4',                   // Nord6 - Snow Storm
    secondary: 'rgba(229, 233, 240, 0.88)', // Nord5 - bumped for readability
    muted: 'rgba(145, 155, 175, 0.75)',   // Lighter gray-blue for ≥3:1 contrast
    accent: '#a3be8c',
  },

  typography: {
    display: '"Sora", "Inter", sans-serif',
    heading: '"Sora", "Inter", sans-serif',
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
    animationSpeed: 'slow',
    enableBackdropBlur: true,
    enableAnimatedBorders: true,
    enableScanlines: false,
  },

  buttonVariants: {
    primary: {
      // Aurora gradient - green to purple like actual northern lights
      background: 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-secondary-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-primary-light) 0%, var(--game-primary) 100%)',
      text: '#2e3440',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'rgba(163, 190, 140, 0.12)',
      backgroundHover: 'rgba(163, 190, 140, 0.2)',
      text: 'var(--game-primary)',
      border: 'var(--game-primary-dim)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(236, 239, 244, 0.05)',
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

export default auroraPreset
