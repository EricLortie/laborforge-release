import type { ThemePreset } from '../types'
/**
 * Terminal Theme Preset
 *
 * A classic hacker/terminal aesthetic with green-on-black,
 * inspired by IBM 5151 monochrome monitors and P1 phosphor displays.
 *
 * Color source: Classic CRT phosphor specifications
 * - P1 Phosphor Green: #33FF00 (historically accurate)
 * - IBM 5151 Amber: #FFB000 (used as secondary)
 *
 * Design principles:
 * - Authentic phosphor green (#00ff00)
 * - Pure black backgrounds for contrast
 * - High glow for CRT bloom effect
 * - Sharp, blocky shapes
 * - Optional scanlines for authenticity
 */

export const terminalPreset: ThemePreset = {
  name: 'terminal',
  displayName: 'Terminal',
  description: 'A classic hacker aesthetic with phosphor green and CRT-inspired effects',

  colors: {
    primary: {
      base: '#00ff00',
      dim: '#00cc00',
      glow: 'rgba(0, 255, 0, 0.45)',
      light: '#33ff33',
    },
    secondary: {
      base: '#00ffcc',
      dim: '#00ccaa',
      glow: 'rgba(0, 255, 204, 0.4)',
      light: '#33ffdd',
    },
    success: {
      base: '#00ff88',
      dim: '#00cc66',
      glow: 'rgba(0, 255, 136, 0.4)',
      light: '#33ff99',
    },
    danger: {
      base: '#ff3333',
      dim: '#cc2222',
      glow: 'rgba(255, 51, 51, 0.45)',
      light: '#ff5555',
    },
    warning: {
      base: '#ffff00',
      dim: '#cccc00',
      glow: 'rgba(255, 255, 0, 0.4)',
      light: '#ffff33',
    },
    info: {
      base: '#00ccff',
      dim: '#00aacc',
      glow: 'rgba(0, 204, 255, 0.4)',
      light: '#33ddff',
    },
  },

  surfaces: {
    dark: 'rgba(0, 0, 0, 0.98)',
    medium: 'rgba(5, 10, 5, 0.95)',
    light: 'rgba(10, 20, 10, 0.92)',
    transparent: 'rgba(0, 10, 0, 0.7)',
  },

  borders: {
    subtle: 'rgba(0, 255, 0, 0.15)',
    medium: 'rgba(0, 255, 0, 0.3)',
    bright: 'rgba(0, 255, 0, 0.6)',
  },

  text: {
    primary: 'rgba(0, 255, 0, 0.95)',
    secondary: 'rgba(0, 255, 0, 0.75)',
    muted: 'rgba(0, 255, 0, 0.45)',
    accent: '#00ff00',
  },

  typography: {
    display: '"JetBrains Mono", "Fira Code", monospace',
    heading: '"JetBrains Mono", "Fira Code", monospace',
    body: '"JetBrains Mono", "Fira Code", monospace',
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
    animationSpeed: 'fast',
    enableBackdropBlur: false,
    enableAnimatedBorders: true,
    enableScanlines: true,
  },

  buttonVariants: {
    primary: {
      background: 'rgba(0, 255, 0, 0.15)',
      backgroundHover: 'rgba(0, 255, 0, 0.25)',
      text: '#00ff00',
      border: 'var(--game-primary)',
      glow: 'var(--game-primary)',
    },
    secondary: {
      background: 'transparent',
      backgroundHover: 'rgba(0, 255, 0, 0.1)',
      text: 'var(--game-primary)',
      border: 'var(--game-primary-dim)',
      glow: 'var(--game-primary)',
    },
    ghost: {
      background: 'transparent',
      backgroundHover: 'rgba(0, 255, 0, 0.08)',
      text: 'var(--game-text-secondary)',
      border: 'transparent',
      glow: 'rgba(0, 255, 0, 0.3)',
    },
    danger: {
      background: 'rgba(255, 51, 51, 0.15)',
      backgroundHover: 'rgba(255, 51, 51, 0.25)',
      text: '#ff3333',
      border: 'var(--game-danger)',
      glow: 'var(--game-danger)',
    },
    success: {
      background: 'rgba(0, 255, 136, 0.15)',
      backgroundHover: 'rgba(0, 255, 136, 0.25)',
      text: '#00ff88',
      border: 'var(--game-success)',
      glow: 'var(--game-success)',
    },
  },
}

export default terminalPreset
