import type { ThemePreset } from '../types'
/**
 * Neon Cyber Theme Preset
 *
 * Based on Tokyo Night - a clean dark theme celebrating the lights of
 * Downtown Tokyo at night. Maintains cyberpunk aesthetics with refined accents.
 *
 * Color source: https://github.com/tokyo-night/tokyo-night-vscode-theme
 *
 * Design principles:
 * - Tokyo Night's signature cyan and magenta
 * - Deep blue-black backgrounds
 * - High contrast for readability
 * - Prominent glow effects for emphasis
 */

export const neonPreset: ThemePreset = {
  name: 'neon',
  displayName: 'Neon Cyber',
  description: 'Based on Tokyo Night - cyberpunk aesthetics with refined cyan and magenta accents',

  colors: {
    // Tokyo Night Cyan as primary
    primary: {
      base: '#7dcfff',      // Tokyo Night Cyan
      dim: '#5fb3e3',
      glow: 'rgba(125, 207, 255, 0.4)',
      light: '#9bd9ff',
    },
    // Tokyo Night Magenta/Purple as secondary
    secondary: {
      base: '#bb9af7',      // Tokyo Night Purple
      dim: '#9d7cd8',
      glow: 'rgba(187, 154, 247, 0.4)',
      light: '#cdb0ff',
    },
    // Tokyo Night Green
    success: {
      base: '#9ece6a',
      dim: '#85b555',
      glow: 'rgba(158, 206, 106, 0.4)',
      light: '#b1d881',
    },
    // Tokyo Night Red
    danger: {
      base: '#f7768e',
      dim: '#db6276',
      glow: 'rgba(247, 118, 142, 0.4)',
      light: '#f991a5',
    },
    // Tokyo Night Orange/Yellow
    warning: {
      base: '#e0af68',
      dim: '#c99853',
      glow: 'rgba(224, 175, 104, 0.4)',
      light: '#e7c085',
    },
    // Tokyo Night Blue
    info: {
      base: '#7aa2f7',
      dim: '#6289db',
      glow: 'rgba(122, 162, 247, 0.4)',
      light: '#94b4f9',
    },
  },

  surfaces: {
    dark: 'rgba(26, 27, 38, 0.98)',       // Tokyo Night #1a1b26
    medium: 'rgba(36, 40, 59, 0.92)',     // Tokyo Night Storm #24283b
    light: 'rgba(52, 58, 83, 0.85)',
    transparent: 'rgba(26, 27, 38, 0.6)',
  },

  borders: {
    subtle: 'rgba(86, 95, 137, 0.2)',     // Tokyo Night Comment #565f89
    medium: 'rgba(86, 95, 137, 0.35)',
    bright: 'rgba(125, 207, 255, 0.5)',   // Cyan accent
  },

  text: {
    primary: '#c0caf5',                   // Tokyo Night Foreground
    secondary: 'rgba(178, 186, 222, 0.92)', // Readable metadata - bumped for ≥4.5:1 contrast
    muted: 'rgba(135, 145, 180, 0.78)',   // De-emphasized only - raised floor for ≥3:1 contrast
    accent: '#7dcfff',
  },

  typography: {
    display: '"Orbitron", "Rajdhani", sans-serif',
    heading: '"Rajdhani", "Orbitron", sans-serif',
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
    borderStyle: 'sharp',
    animationSpeed: 'normal',
    enableBackdropBlur: true,
    enableAnimatedBorders: true,
    enableScanlines: false,
  },

  buttonVariants: {
    primary: {
      background: 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-primary-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-primary-light) 0%, var(--game-primary) 100%)',
      text: '#1a1b26',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'transparent',
      backgroundHover: 'rgba(125, 207, 255, 0.12)',
      text: 'var(--game-primary)',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(192, 202, 245, 0.06)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(192, 202, 245, 0.3)',
    },
    danger: {
      background: 'linear-gradient(135deg, var(--game-danger) 0%, var(--game-danger-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-danger-light) 0%, var(--game-danger) 100%)',
      text: '#1a1b26',
      border: 'var(--game-danger)',
      glow: 'var(--game-danger)',
    },
    success: {
      background: 'linear-gradient(135deg, var(--game-success) 0%, var(--game-success-dim) 100%)',
      backgroundHover: 'linear-gradient(135deg, var(--game-success-light) 0%, var(--game-success) 100%)',
      text: '#1a1b26',
      border: 'var(--game-success)',
      glow: 'var(--game-success)',
    },
  },
}

export default neonPreset
