import type { ThemePreset } from '../types'

/**
 * Forge Theme Preset
 *
 * Platform signature theme blending the public dashboard's calmer hierarchy
 * with the landing page's cinematic atmosphere. The goal is a lower-brightness
 * default that still feels alive and distinctly LaborForge.
 */
export const forgePreset: ThemePreset = {
  name: 'forge',
  displayName: 'Forge Cinematic',
  description: 'A cinematic LaborForge signature theme with calmer glow, cool depth, and polished platform accents',

  colors: {
    primary: {
      base: '#8fbaff',
      dim: '#6d93d6',
      glow: 'rgba(143, 186, 255, 0.28)',
      light: '#bdd7ff',
    },
    secondary: {
      base: '#7fd8d4',
      dim: '#58b2ae',
      glow: 'rgba(127, 216, 212, 0.24)',
      light: '#a6ebe7',
    },
    success: {
      base: '#66d6a5',
      dim: '#45b484',
      glow: 'rgba(102, 214, 165, 0.24)',
      light: '#8ae3bb',
    },
    danger: {
      base: '#ff8b8b',
      dim: '#d66b6b',
      glow: 'rgba(255, 139, 139, 0.24)',
      light: '#ffafaf',
    },
    warning: {
      base: '#d9b675',
      dim: '#b79254',
      glow: 'rgba(217, 182, 117, 0.22)',
      light: '#e5c995',
    },
    info: {
      base: '#8daeea',
      dim: '#6f8fc9',
      glow: 'rgba(141, 174, 234, 0.24)',
      light: '#aec6f2',
    },
    // --------------------------------------------------------------------
    // Lifecycle severity tones (Phase 6.6)
    // Deliberately distinct from success / danger / warning / info so a
    // dashboard glance can tell "this is degraded" from "this is a warning
    // you should read" from "this is intentionally off". Maps to the
    // LifecycleState enum at modules/lifecycle/states.py.
    // --------------------------------------------------------------------
    // Amber — auto-recovering, signal not severe enough for danger but
    // distinct from `warning` (which is for configuration-level callouts).
    degraded: {
      base: '#e8a456',
      dim: '#b8803f',
      glow: 'rgba(232, 164, 86, 0.22)',
      light: '#f0bb7c',
    },
    // Neutral slate — intentionally inert. Operator turned it off; this is
    // not a fault, so don't tint it red.
    disabled: {
      base: '#7d8597',
      dim: '#5e6675',
      glow: 'rgba(125, 133, 151, 0.2)',
      light: '#9aa2b3',
    },
    // Muted blue-grey — "we don't have signal yet". Distinct from `info`
    // (which is informational, present) and `disabled` (intentionally off).
    unknown: {
      base: '#6b8bb0',
      dim: '#506a8a',
      glow: 'rgba(107, 139, 176, 0.2)',
      light: '#8aa6c8',
    },
  },

  surfaces: {
    dark: 'rgba(8, 12, 24, 0.985)',
    medium: 'rgba(18, 26, 44, 0.9)',
    light: 'rgba(33, 46, 74, 0.76)',
    transparent: 'rgba(10, 16, 30, 0.62)',
  },

  borders: {
    subtle: 'rgba(151, 175, 222, 0.14)',
    medium: 'rgba(151, 175, 222, 0.28)',
    bright: 'rgba(143, 186, 255, 0.42)',
  },

  text: {
    primary: '#e8eefc',
    secondary: 'rgba(216, 226, 247, 0.88)',
    muted: 'rgba(161, 176, 210, 0.76)',
    accent: '#8fbaff',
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
    glowIntensity: 'low',
    borderStyle: 'rounded',
    animationSpeed: 'normal',
    enableBackdropBlur: true,
    enableAnimatedBorders: false,
    enableScanlines: false,
  },

  buttonVariants: {
    primary: {
      background: 'linear-gradient(135deg, rgba(143, 186, 255, 0.95) 0%, rgba(127, 216, 212, 0.92) 100%)',
      backgroundHover: 'linear-gradient(135deg, rgba(189, 215, 255, 0.98) 0%, rgba(166, 235, 231, 0.94) 100%)',
      text: '#081020',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'rgba(143, 186, 255, 0.08)',
      backgroundHover: 'rgba(143, 186, 255, 0.14)',
      text: 'var(--game-text-primary)',
      border: 'var(--game-border-medium)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(232, 238, 252, 0.06)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(143, 186, 255, 0.2)',
    },
    danger: {
      background: 'linear-gradient(135deg, rgba(255, 139, 139, 0.9) 0%, rgba(214, 107, 107, 0.92) 100%)',
      backgroundHover: 'linear-gradient(135deg, rgba(255, 175, 175, 0.95) 0%, rgba(255, 139, 139, 0.95) 100%)',
      text: '#140b0d',
      border: 'var(--game-danger)',
      glow: 'var(--game-danger)',
    },
    success: {
      background: 'linear-gradient(135deg, rgba(102, 214, 165, 0.92) 0%, rgba(69, 180, 132, 0.94) 100%)',
      backgroundHover: 'linear-gradient(135deg, rgba(138, 227, 187, 0.96) 0%, rgba(102, 214, 165, 0.96) 100%)',
      text: '#081510',
      border: 'var(--game-success)',
      glow: 'var(--game-success)',
    },
  },
}

export default forgePreset
