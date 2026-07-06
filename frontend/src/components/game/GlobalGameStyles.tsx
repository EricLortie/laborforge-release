import { useEffect } from 'react'
import { GlobalStyles } from '@mui/material'
import { injectGameKeyframes } from './animations'
import { defaultPreset, presetToCSSVariables } from './theme'
import type { ThemePreset } from './theme'
/**
 * GlobalGameStyles Component
 *
 * Injects global CSS for game UI components including:
 * - CSS keyframe animations for borders, glows, and pulses
 * - CSS custom properties (variables) for game theming
 * - Global resets and enhancements for game-styled components
 *
 * This component should be rendered once near the app root.
 * It uses the theme preset system for CSS variable generation.
 */



// =============================================================================
// CSS CUSTOM PROPERTIES (Generated from default preset)
// =============================================================================

/**
 * Generate theme variables from a preset.
 * This allows the variables to be overridden by passing a different preset.
 */
function getThemeVariables(preset: ThemePreset = defaultPreset): Record<string, string> {
  return presetToCSSVariables(preset) as unknown as Record<string, string>
}

// =============================================================================
// GLOBAL STYLES FACTORY
// =============================================================================

/**
 * Create global styles object with theme variables from a preset
 */
function createGlobalGameStyles(preset: ThemePreset = defaultPreset) {
  const themeVariables = getThemeVariables(preset)

  return {
    // Root CSS variables from preset + iOS safe-area forwarding.
    //
    // Components consume `var(--safe-area-inset-bottom)` (and friends)
    // in 22+ places — the bottom dock, fly-up drawers, public layout
    // shell, etc. — so they must be defined on the same `:root` block
    // that emits the `--game-*` tokens. Splitting them across two
    // `:root` keys in this object literal silently overwrites the
    // first (JS keeps the LAST duplicate), which would wipe out the
    // entire preset palette. `viewport-fit=cover` is set in
    // `index.html`; non-iOS browsers resolve `env(...)` to 0, which
    // is the right fallback.
    ':root': {
      ...themeVariables,
      '--safe-area-inset-top': 'env(safe-area-inset-top)',
      '--safe-area-inset-right': 'env(safe-area-inset-right)',
      '--safe-area-inset-bottom': 'env(safe-area-inset-bottom)',
      '--safe-area-inset-left': 'env(safe-area-inset-left)',
    },

  // Dark mode body enhancements
  'body.game-mode': {
    backgroundColor: 'var(--game-surface-dark)',
    color: 'var(--game-text-primary)',
    fontFamily: 'var(--game-font-body)',

    // Subtle scan line overlay effect (optional, can be toggled)
    '&.game-scanlines::before': {
      content: '""',
      position: 'fixed',
      top: 0,
      left: 0,
      right: 0,
      bottom: 0,
      background: `repeating-linear-gradient(
        0deg,
        transparent,
        transparent 2px,
        rgba(0, 0, 0, 0.03) 2px,
        rgba(0, 0, 0, 0.03) 4px
      )`,
      pointerEvents: 'none',
      zIndex: 9999,
    },
  },

  // Game component focus states
  '[data-game-component]:focus-visible': {
    outline: '2px solid var(--game-primary)',
    outlineOffset: '2px',
  },

  // Game button enhancements
  '[data-game-component="button"]': {
    // Ensure hardware acceleration for smooth animations
    transform: 'translateZ(0)',
    willChange: 'transform, box-shadow',
  },

  // Game card enhancements
  '[data-game-component="card"]': {
    transform: 'translateZ(0)',
  },

  // Interactive states for game components
  '[data-game-component][data-interactive="true"]': {
    cursor: 'pointer',
    transition: 'transform var(--game-transition-fast), box-shadow var(--game-transition-fast)',

    '&:hover': {
      transform: 'translateY(-2px)',
    },

    '&:active': {
      transform: 'translateY(0)',
    },
  },

  // Selected state styling
  '[data-game-component][data-selected="true"]': {
    boxShadow: 'var(--game-shadow-glow)',
  },

  // Disabled state
  '[data-game-component][data-disabled="true"]': {
    opacity: 0.5,
    pointerEvents: 'none',
    filter: 'grayscale(0.3)',
  },

  // Loading state
  '[data-game-component][data-loading="true"]': {
    cursor: 'wait',
    pointerEvents: 'none',
  },

  // Scrollbar styling for game mode
  '.game-scrollbar, [data-game-component]': {
    scrollbarWidth: 'thin',
    scrollbarColor: 'var(--game-primary-dim) var(--game-surface-dark)',

    '&::-webkit-scrollbar': {
      width: '8px',
      height: '8px',
    },
    '&::-webkit-scrollbar-track': {
      background: 'var(--game-surface-dark)',
      borderRadius: '4px',
    },
    '&::-webkit-scrollbar-thumb': {
      background: 'var(--game-primary-dim)',
      borderRadius: '4px',
      border: '2px solid var(--game-surface-dark)',

      '&:hover': {
        background: 'var(--game-primary)',
      },
    },
  },

  // Typography for game headings
  '.game-heading, [data-game-typography="heading"]': {
    fontFamily: 'var(--game-font-heading)',
    fontWeight: 600,
    letterSpacing: '0.05em',
    textTransform: 'uppercase',
  },

  '.game-display, [data-game-typography="display"]': {
    fontFamily: 'var(--game-font-display)',
    fontWeight: 700,
    letterSpacing: '0.1em',
    textTransform: 'uppercase',
  },

  // Glow text effect
  '.game-glow-text': {
    color: 'var(--game-primary)',
    textShadow: '0 0 10px var(--game-primary-glow), 0 0 20px var(--game-primary-glow)',
  },

    // Agent-controllable marker classes
    '[data-agent-id]': {
      // Mark elements that can be targeted by agents
      position: 'relative',
    },

    // MUI Skeleton — default `theme.palette.action.hover` renders a
    // light-gray bar that sits awkwardly on the game-theme dark
    // surfaces. Override to a surface-medium tint so loading states
    // feel like they belong to the theme. The wave/pulse animation is
    // a CSS gradient overlay and continues to work over the new base.
    '.MuiSkeleton-root': {
      backgroundColor: 'color-mix(in srgb, var(--game-text-primary) 8%, transparent)',
    },

    // (Safe-area inset variables are now merged into the first `:root`
    // block above — keeping them as their own key here would shadow
    // every `--game-*` token via duplicate-key collapse.)

    // Respect the OS-level `prefers-reduced-motion` setting. The game
    // theme leans heavily on transitions + glow animations; users who
    // ask for less motion should get a near-static experience without
    // every component needing its own disableAnimations prop. We
    // collapse the transition tokens to 0ms and freeze any infinite
    // keyframes (glow pulses, scanline shimmer, etc.) at their
    // first frame.
    '@media (prefers-reduced-motion: reduce)': {
      ':root': {
        '--game-transition-fast': '0ms',
        '--game-transition-medium': '0ms',
        '--game-transition-slow': '0ms',
      },
      '*, *::before, *::after': {
        animationDuration: '0ms !important',
        animationIterationCount: '1 !important',
        transitionDuration: '0ms !important',
      },
    },
  }
}

// Default styles using the default preset
const defaultGlobalGameStyles = createGlobalGameStyles(defaultPreset)

// =============================================================================
// COMPONENT
// =============================================================================

export interface GlobalGameStylesProps {
  /** Enable scanlines effect (default: false) */
  enableScanlines?: boolean
  /** Enable game mode body class (default: true) */
  enableGameMode?: boolean
  /** Optional theme preset to use */
  preset?: ThemePreset
}

export function GlobalGameStyles({
  enableScanlines = false,
  enableGameMode = true,
  preset,
}: GlobalGameStylesProps) {
  // Inject keyframes on mount
  useEffect(() => {
    injectGameKeyframes()
  }, [])

  // Toggle body classes based on props
  useEffect(() => {
    const body = document.body

    if (enableGameMode) {
      body.classList.add('game-mode')
    } else {
      body.classList.remove('game-mode')
    }

    if (enableScanlines) {
      body.classList.add('game-scanlines')
    } else {
      body.classList.remove('game-scanlines')
    }

    return () => {
      body.classList.remove('game-mode', 'game-scanlines')
    }
  }, [enableGameMode, enableScanlines])

  // Use preset-specific styles or default
  const styles = preset ? createGlobalGameStyles(preset) : defaultGlobalGameStyles

  return <GlobalStyles styles={styles} />
}

export default GlobalGameStyles
