import type { ThemePreset } from '../types'
/**
 * Midnight Theme Preset
 *
 * Based on the Dracula color scheme - the iconic dark purple theme
 * with vibrant accents that's been highly rated across 200+ applications.
 *
 * Color source: https://draculatheme.com/spec
 *
 * Design principles:
 * - Dracula's signature purple and pink accents
 * - High contrast for readability (WCAG 2.1 compliant)
 * - Deep backgrounds with vibrant syntax colors
 * - Medium glow for subtle emphasis
 */

export const midnightPreset: ThemePreset = {
  name: 'midnight',
  displayName: 'Midnight',
  description: 'Based on Dracula - the iconic dark purple theme with vibrant accents',

  colors: {
    // Purple is Dracula's signature primary
    primary: {
      base: '#bd93f9',      // Dracula Purple
      dim: '#9d79d9',
      glow: 'rgba(189, 147, 249, 0.35)',
      light: '#caa8ff',
    },
    // Pink is the secondary accent
    secondary: {
      base: '#ff79c6',      // Dracula Pink
      dim: '#e066b0',
      glow: 'rgba(255, 121, 198, 0.35)',
      light: '#ff9ad4',
    },
    // Dracula Green
    success: {
      base: '#50fa7b',
      dim: '#3dd965',
      glow: 'rgba(80, 250, 123, 0.35)',
      light: '#72fb95',
    },
    // Dracula Red
    danger: {
      base: '#ff5555',
      dim: '#e04545',
      glow: 'rgba(255, 85, 85, 0.35)',
      light: '#ff7777',
    },
    // Dracula Yellow
    warning: {
      base: '#f1fa8c',
      dim: '#dce67a',
      glow: 'rgba(241, 250, 140, 0.35)',
      light: '#f5fba3',
    },
    // Dracula Cyan
    info: {
      base: '#8be9fd',
      dim: '#6fd4ea',
      glow: 'rgba(139, 233, 253, 0.35)',
      light: '#a5effe',
    },
  },

  surfaces: {
    dark: 'rgba(40, 42, 54, 0.98)',       // Dracula Background #282a36
    medium: 'rgba(68, 71, 90, 0.92)',     // Dracula Selection #44475a
    light: 'rgba(98, 114, 164, 0.25)',    // Dracula Comment/Current Line
    transparent: 'rgba(40, 42, 54, 0.6)',
  },

  borders: {
    subtle: 'rgba(98, 114, 164, 0.2)',    // Based on Comment color
    medium: 'rgba(98, 114, 164, 0.35)',
    bright: 'rgba(189, 147, 249, 0.5)',   // Primary purple
  },

  text: {
    primary: '#f8f8f2',                   // Dracula Foreground
    secondary: 'rgba(248, 248, 242, 0.82)', // Bumped for readable metadata
    muted: 'rgba(148, 160, 200, 0.75)',   // Lighter base for ≥3:1 contrast
    accent: '#bd93f9',
  },

  typography: {
    display: '"Space Grotesk", "Inter", sans-serif',
    heading: '"Space Grotesk", "Inter", sans-serif',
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
    glowIntensity: 'medium',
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
      text: '#282a36',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'rgba(189, 147, 249, 0.15)',
      backgroundHover: 'rgba(189, 147, 249, 0.25)',
      text: 'var(--game-primary)',
      border: 'var(--game-primary-dim)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(248, 248, 242, 0.05)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(248, 248, 242, 0.2)',
    },
    danger: {
      background: 'linear-gradient(135deg, var(--game-danger) 0%, var(--game-danger-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-danger-light) 0%, var(--game-danger) 100%)',
      text: '#282a36',
      border: 'var(--game-danger)',
      glow: 'var(--game-danger)',
    },
    success: {
      background: 'linear-gradient(135deg, var(--game-success) 0%, var(--game-success-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-success-light) 0%, var(--game-success) 100%)',
      text: '#282a36',
      border: 'var(--game-success)',
      glow: 'var(--game-success)',
    },
  },
}

export default midnightPreset
