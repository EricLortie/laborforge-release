import { type Transition, type Variants } from 'framer-motion'
/**
 * Game Animation Variants and Utilities
 *
 * Framer Motion animation configurations for the game UI components.
 * Includes variants, transitions, and helper utilities.
 */



// =============================================================================
// CSS KEYFRAMES (inject into document)
// =============================================================================

export const gameKeyframes = `
  @keyframes gameGlowPulse {
    0%, 100% { opacity: 0.5; }
    50% { opacity: 1; }
  }

  @keyframes gameBorderRotate {
    0% { --gradient-angle: 0deg; }
    100% { --gradient-angle: 360deg; }
  }

  @keyframes gameShimmer {
    0% { background-position: -200% 0; }
    100% { background-position: 200% 0; }
  }

  @keyframes gameFloat {
    0%, 100% { transform: translateY(0); }
    50% { transform: translateY(-10px); }
  }

  @keyframes gameNeonFlicker {
    0%, 100% { opacity: 1; }
    41% { opacity: 1; }
    42% { opacity: 0.8; }
    43% { opacity: 1; }
    45% { opacity: 0.3; }
    46% { opacity: 1; }
  }

  @property --gradient-angle {
    syntax: "<angle>";
    inherits: false;
    initial-value: 0deg;
  }
`

// =============================================================================
// TRANSITION PRESETS
// =============================================================================

export const transitions = {
  /** Fast transition for micro-interactions */
  fast: {
    duration: 0.15,
    ease: [0.4, 0, 0.2, 1],
  } as Transition,

  /** Normal transition for most UI changes */
  normal: {
    duration: 0.3,
    ease: [0.4, 0, 0.2, 1],
  } as Transition,

  /** Slow transition for dramatic effects */
  slow: {
    duration: 0.5,
    ease: [0.4, 0, 0.2, 1],
  } as Transition,

  /** Spring transition for bouncy effects */
  spring: {
    type: 'spring',
    stiffness: 300,
    damping: 20,
  } as Transition,

  /** Bouncy spring for playful interactions */
  bouncy: {
    type: 'spring',
    stiffness: 400,
    damping: 10,
  } as Transition,

  /** Smooth ease out for exits */
  easeOut: {
    duration: 0.3,
    ease: [0, 0, 0.2, 1],
  } as Transition,

  /** Smooth ease in for entrances */
  easeIn: {
    duration: 0.3,
    ease: [0.4, 0, 1, 1],
  } as Transition,
}

// =============================================================================
// ENTRANCE/EXIT VARIANTS
// =============================================================================

/** Fade in/out animation */
export const fadeVariants: Variants = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: transitions.normal,
  },
  exit: {
    opacity: 0,
    transition: transitions.fast,
  },
}

/** Scale in/out animation */
export const scaleVariants: Variants = {
  hidden: { opacity: 0, scale: 0.9 },
  visible: {
    opacity: 1,
    scale: 1,
    transition: transitions.spring,
  },
  exit: {
    opacity: 0,
    scale: 0.95,
    transition: transitions.fast,
  },
}

/** Slide up animation */
export const slideUpVariants: Variants = {
  hidden: { opacity: 0, y: 20 },
  visible: {
    opacity: 1,
    y: 0,
    transition: transitions.normal,
  },
  exit: {
    opacity: 0,
    y: -10,
    transition: transitions.fast,
  },
}

/** Slide down animation */
export const slideDownVariants: Variants = {
  hidden: { opacity: 0, y: -20 },
  visible: {
    opacity: 1,
    y: 0,
    transition: transitions.normal,
  },
  exit: {
    opacity: 0,
    y: 10,
    transition: transitions.fast,
  },
}

/** Slide left animation */
export const slideLeftVariants: Variants = {
  hidden: { opacity: 0, x: 20 },
  visible: {
    opacity: 1,
    x: 0,
    transition: transitions.normal,
  },
  exit: {
    opacity: 0,
    x: -20,
    transition: transitions.fast,
  },
}

/** Slide right animation */
export const slideRightVariants: Variants = {
  hidden: { opacity: 0, x: -20 },
  visible: {
    opacity: 1,
    x: 0,
    transition: transitions.normal,
  },
  exit: {
    opacity: 0,
    x: 20,
    transition: transitions.fast,
  },
}

/** Bounce in animation */
export const bounceVariants: Variants = {
  hidden: { opacity: 0, scale: 0.3 },
  visible: {
    opacity: 1,
    scale: 1,
    transition: transitions.bouncy,
  },
  exit: {
    opacity: 0,
    scale: 0.5,
    transition: transitions.fast,
  },
}

// =============================================================================
// HOVER/TAP VARIANTS
// =============================================================================

/** Card hover effect */
export const cardHoverVariants: Variants = {
  rest: { scale: 1, y: 0 },
  hover: {
    scale: 1.02,
    y: -4,
    transition: transitions.fast,
  },
  tap: {
    scale: 0.98,
    y: 0,
    transition: { duration: 0.1 },
  },
}

/** Button hover effect */
export const buttonHoverVariants: Variants = {
  rest: { scale: 1, y: 0 },
  hover: {
    scale: 1.05,
    y: -2,
    transition: transitions.fast,
  },
  tap: {
    scale: 0.95,
    y: 1,
    transition: { duration: 0.1 },
  },
}

/** Subtle hover effect */
export const subtleHoverVariants: Variants = {
  rest: { scale: 1 },
  hover: {
    scale: 1.02,
    transition: transitions.fast,
  },
  tap: {
    scale: 0.98,
    transition: { duration: 0.1 },
  },
}

/** Icon hover effect */
export const iconHoverVariants: Variants = {
  rest: { scale: 1, rotate: 0 },
  hover: {
    scale: 1.1,
    rotate: 5,
    transition: transitions.spring,
  },
  tap: {
    scale: 0.9,
    transition: { duration: 0.1 },
  },
}

// =============================================================================
// STAGGER VARIANTS
// =============================================================================

/**
 * Container for staggered children.
 *
 * ## Entrance is transform-only (no opacity fade) — on purpose
 *
 * A container/item that animates `opacity` 0 → 1 gets promoted to a GPU
 * compositing layer for the fade. In big card grids inside an `overflow:auto`
 * scroll container, Chromium can leave that layer "set to visible but never
 * painted" once the animation ends — the cards stay **blank until the user
 * scrolls / resizes** and forces a repaint. It bit `/discover` and
 * `/discover/content` on first load *and* on browser-back from a detail page.
 * Keying the consumer with `useLocation().key` only papered over the back-nav
 * case, not first load.
 *
 * The fix: animate **only `transform`** (a gentle slide). The content stays
 * opaque the whole time, so the worst case is a slight position glitch — never
 * blank content. The container itself has no visual entrance; it only
 * orchestrates the children's stagger timing. Existing `key={location.key}`
 * props on consumers (PublicContentDirectoryPage, DiscoverPage,
 * PublicActivityFeed) are now redundant but harmless.
 *
 * Keep this transform-only when adding new list grids; don't reintroduce an
 * `opacity: 0` entrance on staggered grids.
 */
export const staggerContainerVariants: Variants = {
  hidden: {},
  visible: {
    transition: {
      staggerChildren: 0.1,
      delayChildren: 0.1,
    },
  },
  exit: {
    transition: {
      staggerChildren: 0.05,
      staggerDirection: -1,
    },
  },
}

/** Fast stagger container (orchestration-only; see staggerContainerVariants). */
export const fastStaggerContainerVariants: Variants = {
  hidden: {},
  visible: {
    transition: {
      staggerChildren: 0.05,
      delayChildren: 0.05,
    },
  },
}

/** Stagger child item — transform-only entrance (no opacity; see container note). */
export const staggerItemVariants: Variants = {
  hidden: { y: 20 },
  visible: {
    y: 0,
    transition: transitions.normal,
  },
  exit: {
    opacity: 0,
    y: -10,
    transition: transitions.fast,
  },
}

/** Stagger child from left — transform-only entrance. */
export const staggerItemLeftVariants: Variants = {
  hidden: { x: -20 },
  visible: {
    x: 0,
    transition: transitions.normal,
  },
}

/** Stagger child from right — transform-only entrance. */
export const staggerItemRightVariants: Variants = {
  hidden: { x: 20 },
  visible: {
    x: 0,
    transition: transitions.normal,
  },
}

// =============================================================================
// SPECIAL EFFECTS VARIANTS
// =============================================================================

/** Glow pulse animation */
export const glowPulseVariants: Variants = {
  pulse: {
    boxShadow: [
      '0 0 20px rgba(0, 240, 255, 0.3)',
      '0 0 40px rgba(0, 240, 255, 0.6)',
      '0 0 20px rgba(0, 240, 255, 0.3)',
    ],
    transition: {
      duration: 2,
      repeat: Infinity,
      ease: 'easeInOut',
    },
  },
}

/** Floating animation */
export const floatVariants: Variants = {
  float: {
    y: [0, -10, 0],
    transition: {
      duration: 3,
      repeat: Infinity,
      ease: 'easeInOut',
    },
  },
}

/** Shake animation (for errors) */
export const shakeVariants: Variants = {
  shake: {
    x: [0, -5, 5, -5, 5, 0],
    transition: {
      duration: 0.5,
      ease: 'easeInOut',
    },
  },
}

/** Spin animation */
export const spinVariants: Variants = {
  spin: {
    rotate: 360,
    transition: {
      duration: 1,
      repeat: Infinity,
      ease: 'linear',
    },
  },
}

// =============================================================================
// COLLAPSE/EXPAND VARIANTS
// =============================================================================

/** Collapse animation for content sections */
export const collapseVariants: Variants = {
  collapsed: {
    height: 0,
    opacity: 0,
    transition: {
      height: { duration: 0.3, ease: [0.4, 0, 0.2, 1] },
      opacity: { duration: 0.2 },
    },
  },
  expanded: {
    height: 'auto',
    opacity: 1,
    transition: {
      height: { duration: 0.3, ease: [0.4, 0, 0.2, 1] },
      opacity: { duration: 0.2, delay: 0.1 },
    },
  },
}

// =============================================================================
// UTILITY FUNCTIONS
// =============================================================================

/** Inject game keyframes into document head */
let keyframesInjected = false

export function injectGameKeyframes(): void {
  if (keyframesInjected || typeof document === 'undefined') return

  const style = document.createElement('style')
  style.id = 'game-keyframes'
  style.textContent = gameKeyframes
  document.head.appendChild(style)
  keyframesInjected = true
}

/** Create custom stagger delay for list items */
export function getStaggerDelay(index: number, baseDelay = 0.05): number {
  return index * baseDelay
}

/** Create stagger transition for a specific index */
export function createStaggerTransition(
  index: number,
  baseDelay = 0.05
): Transition {
  return {
    ...transitions.normal,
    delay: getStaggerDelay(index, baseDelay),
  }
}

/** Create custom glow color variants */
export function createGlowPulseVariants(color: string): Variants {
  return {
    pulse: {
      boxShadow: [
        `0 0 20px ${color}4d`,
        `0 0 40px ${color}99`,
        `0 0 20px ${color}4d`,
      ],
      transition: {
        duration: 2,
        repeat: Infinity,
        ease: 'easeInOut',
      },
    },
  }
}

/** Combine multiple variant objects */
export function combineVariants(...variants: Variants[]): Variants {
  return variants.reduce((acc, variant) => ({ ...acc, ...variant }), {})
}

// =============================================================================
// PRESETS OBJECT (for easy access)
// =============================================================================

export const animationPresets = {
  // Entrance/Exit
  fade: fadeVariants,
  scale: scaleVariants,
  slideUp: slideUpVariants,
  slideDown: slideDownVariants,
  slideLeft: slideLeftVariants,
  slideRight: slideRightVariants,
  bounce: bounceVariants,

  // Hover/Tap
  cardHover: cardHoverVariants,
  buttonHover: buttonHoverVariants,
  subtleHover: subtleHoverVariants,
  iconHover: iconHoverVariants,

  // Stagger
  staggerContainer: staggerContainerVariants,
  fastStaggerContainer: fastStaggerContainerVariants,
  staggerItem: staggerItemVariants,
  staggerItemLeft: staggerItemLeftVariants,
  staggerItemRight: staggerItemRightVariants,

  // Special Effects
  glowPulse: glowPulseVariants,
  float: floatVariants,
  shake: shakeVariants,
  spin: spinVariants,

  // Collapse
  collapse: collapseVariants,
}

export default animationPresets
