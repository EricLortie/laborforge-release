import React, { forwardRef, useCallback } from 'react'
import { Box, BoxProps, styled } from '@mui/material'
import { motion, type HTMLMotionProps, type Variants } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameCard Component
 *
 * A video game-styled card with glassmorphism, glow effects, and hover animations.
 * Uses framer-motion for smooth animations and the theme token system for customization.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameCardVariant = 'default' | 'elevated' | 'outlined' | 'ghost'
export type GameCardSize = 'sm' | 'md' | 'lg'
export type GlowIntensity = 'none' | 'subtle' | 'medium' | 'intense'

export interface GameCardProps extends Omit<BoxProps, 'variant' | 'initial' | 'animate' | 'exit' | 'transition'> {
  /** Visual variant of the card */
  variant?: GameCardVariant
  /** Framer-motion `initial` prop — forwarded when `component={motion.div}` is used. */
  initial?: any
  /** Framer-motion `animate` prop — forwarded when `component={motion.div}` is used. */
  animate?: any
  /** Framer-motion `exit` prop — forwarded when `component={motion.div}` is used. */
  exit?: any
  /** Framer-motion `transition` prop — forwarded when `component={motion.div}` is used. */
  transition?: any
  /** Size preset affecting padding */
  size?: GameCardSize
  /** Whether the card is interactive (shows hover effects) */
  interactive?: boolean
  /** Glow intensity on hover */
  glowIntensity?: GlowIntensity
  /** Whether to show the animated gradient border */
  animatedBorder?: boolean
  /** Whether to show corner accents */
  cornerAccents?: boolean
  /** Custom glow color (defaults to primary) */
  glowColor?: string
  /** Whether the card is currently selected/active */
  selected?: boolean
  /** Whether to disable backdrop blur (for performance) */
  disableBlur?: boolean
  /** Header content */
  header?: React.ReactNode
  /** Footer content */
  footer?: React.ReactNode
  /**
   * When `true` and `footer` is set, the card uses a column flex layout so the footer
   * (e.g. action buttons) stays at the bottom of the card. The main body scrolls if content overflows.
   * Use with `sx={{ height: '100%' }}` (or `minHeight`) when the card sits in a row of equal-height items.
   */
  stickyFooter?: boolean
  /** Disable animations (for reduced motion preference) */
  disableAnimations?: boolean
  /** Custom animation variants */
  motionVariants?: Variants
  /** Animation on mount */
  animateOnMount?: boolean

  // Premium effects (for enhanced landing page cards)
  /** Enable holographic shimmer effect (premium) */
  holographicShimmer?: boolean
  /** Enable pulsing/breathing glow animation (premium) */
  pulsingGlow?: boolean
  /** Enable subtle scan line overlay (premium) */
  scanLines?: boolean
  /** Speed multiplier for animated border (1 = normal, 2 = faster) */
  animatedBorderSpeed?: number

  // Agent accessibility props
  /** Unique identifier for agent interaction */
  agentId?: string
  /** Human-readable name for agent interaction */
  agentName?: string
  /** Additional agent context data */
  agentContext?: Record<string, string>
}

// =============================================================================
// GLOW INTENSITY CONFIG
// =============================================================================

const glowConfig = {
  none: {
    blur: '0px',
    spread: '0px',
    opacity: 0,
  },
  subtle: {
    blur: '15px',
    spread: '2px',
    opacity: 0.3,
  },
  medium: {
    blur: '25px',
    spread: '4px',
    opacity: 0.5,
  },
  intense: {
    blur: '40px',
    spread: '8px',
    opacity: 0.7,
  },
}

// =============================================================================
// ANIMATION VARIANTS
// =============================================================================

const defaultVariants: Variants = {
  hidden: {
    opacity: 0,
    y: 20,
    scale: 0.95,
  },
  visible: {
    opacity: 1,
    y: 0,
    scale: 1,
    transition: {
      duration: 0.3,
      ease: [0.4, 0, 0.2, 1],
    },
  },
  exit: {
    opacity: 0,
    y: -10,
    scale: 0.98,
    transition: {
      duration: 0.2,
    },
  },
}

const hoverVariants = {
  rest: {
    scale: 1,
    y: 0,
  },
  hover: {
    scale: 1.01,
    y: -2,
    transition: {
      duration: 0.2,
      ease: [0.4, 0, 0.2, 1],
    },
  },
  tap: {
    scale: 0.99,
    y: 0,
    transition: {
      duration: 0.1,
    },
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledCardProps {
  $variant: GameCardVariant
  $size: GameCardSize
  $glowIntensity: GlowIntensity
  $animatedBorder: boolean
  $glowColor: string
  $selected: boolean
  $disableBlur: boolean
  $holographicShimmer: boolean
  $pulsingGlow: boolean
  $scanLines: boolean
  $animatedBorderSpeed: number
  $isClickable: boolean
  $stickyFooter: boolean
}

const StyledCard = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledCardProps>(({
  theme,
  $variant,
  $size,
  $glowIntensity,
  $animatedBorder,
  $glowColor,
  $selected,
  $disableBlur,
  $holographicShimmer,
  $pulsingGlow,
  $scanLines,
  $animatedBorderSpeed,
  $isClickable,
  $stickyFooter,
}) => {
  // Get glow configuration
  const glow = glowConfig[$glowIntensity]

  // Size-based padding
  const paddingMap = {
    sm: theme.spacing(2),
    md: theme.spacing(3),
    lg: theme.spacing(4),
  }

  // Variant-based backgrounds using CSS variables
  const getBackground = () => {
    switch ($variant) {
      case 'elevated':
        return 'var(--game-surface-dark)'
      case 'outlined':
        return 'var(--game-surface-transparent)'
      case 'ghost':
        return 'transparent'
      default:
        return 'var(--game-surface-medium)'
    }
  }

  // Border styles based on variant using CSS variables
  const getBorder = () => {
    if ($variant === 'ghost') return 'none'
    if ($variant === 'outlined') return `1px solid ${$glowColor}30`
    return '1px solid var(--game-border-subtle)'
  }

  const glowOpacityHex = Math.round(glow.opacity * 255).toString(16).padStart(2, '0')

  return {
    position: 'relative',
    background: getBackground(),
    border: getBorder(),
    borderRadius: 'var(--game-radius-md)',
    padding: paddingMap[$size],
    overflow: 'hidden',

    // Pin footer (actions) to the bottom when stickyFooter is enabled
    ...($stickyFooter && {
      display: 'flex',
      flexDirection: 'column',
      minHeight: 0,
    }),

    // Backdrop blur for glassmorphism
    ...(!$disableBlur && {
      backdropFilter: 'blur(var(--game-blur-medium))',
      WebkitBackdropFilter: 'blur(var(--game-blur-medium))',
    }),

    // Box shadow
    boxShadow: $selected
      ? `0 0 ${glow.blur} ${glow.spread} ${$glowColor}${glowOpacityHex},
         0 8px 32px rgba(0, 0, 0, 0.4),
         inset 0 1px 0 rgba(255, 255, 255, 0.05)`
      : `0 4px 20px rgba(0, 0, 0, 0.3),
         inset 0 1px 0 rgba(255, 255, 255, 0.05)`,

    ...($isClickable && {
      touchAction: 'manipulation',
      '&:focus-visible': {
        outline: `2px solid ${$glowColor}`,
        outlineOffset: '3px',
        boxShadow: `0 0 ${glow.blur} ${glow.spread} ${$glowColor}${glowOpacityHex},
          0 0 0 2px rgba(10, 12, 18, 0.9),
          0 8px 32px rgba(0, 0, 0, 0.4),
          inset 0 1px 0 rgba(255, 255, 255, 0.05)`,
      },
    }),

    // Animated gradient border pseudo-element
    ...($animatedBorder && {
      '&::before': {
        content: '""',
        position: 'absolute',
        inset: 0,
        borderRadius: 'inherit',
        padding: '1px',
        background: `linear-gradient(
          var(--gradient-angle, 0deg),
          ${$glowColor},
          transparent 40%,
          transparent 60%,
          ${$glowColor}
        )`,
        WebkitMask: 'linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0)',
        WebkitMaskComposite: 'xor',
        maskComposite: 'exclude',
        opacity: $selected ? 1 : 0.5,
        animation: `borderRotate ${4 / $animatedBorderSpeed}s linear infinite`,
        pointerEvents: 'none',
      },
    }),

    // Inner glow overlay (enhanced for pulsing glow)
    '&::after': {
      content: '""',
      position: 'absolute',
      inset: 0,
      borderRadius: 'inherit',
      background: `radial-gradient(
        ellipse at 50% 0%,
        ${$glowColor}08 0%,
        transparent 70%
      )`,
      pointerEvents: 'none',
      opacity: $selected ? 1 : 0.5,
      transition: 'opacity var(--game-transition-normal) ease',
      ...($pulsingGlow && {
        animation: 'pulseGlow 3s ease-in-out infinite',
      }),
    },

    // Holographic shimmer overlay
    ...($holographicShimmer && {
      '& .holographic-overlay': {
        position: 'absolute',
        inset: 0,
        borderRadius: 'inherit',
        background: `linear-gradient(
          135deg,
          rgba(0, 240, 255, 0.08) 0%,
          rgba(255, 0, 255, 0.06) 25%,
          rgba(255, 255, 0, 0.04) 50%,
          rgba(0, 255, 136, 0.06) 75%,
          rgba(0, 240, 255, 0.08) 100%
        )`,
        backgroundSize: '200% 200%',
        animation: 'holographicShift 4s ease infinite',
        pointerEvents: 'none',
        zIndex: 1,
        mixBlendMode: 'overlay',
      },
    }),

    // Scan lines overlay
    ...($scanLines && {
      '& .scanlines-overlay': {
        position: 'absolute',
        inset: 0,
        borderRadius: 'inherit',
        background: `repeating-linear-gradient(
          0deg,
          transparent,
          transparent 2px,
          rgba(0, 0, 0, 0.03) 2px,
          rgba(0, 0, 0, 0.03) 4px
        )`,
        pointerEvents: 'none',
        zIndex: 2,
      },
    }),

    // Keyframes for animated border
    '@keyframes borderRotate': {
      '0%': {
        '--gradient-angle': '0deg',
      },
      '100%': {
        '--gradient-angle': '360deg',
      },
    },

    // Keyframes for pulsing glow
    '@keyframes pulseGlow': {
      '0%, 100%': {
        opacity: 0.5,
      },
      '50%': {
        opacity: 1,
      },
    },

    // Keyframes for holographic shimmer
    '@keyframes holographicShift': {
      '0%': {
        backgroundPosition: '0% 50%',
      },
      '50%': {
        backgroundPosition: '100% 50%',
      },
      '100%': {
        backgroundPosition: '0% 50%',
      },
    },

    // Support CSS custom property animation
    '@property --gradient-angle': {
      syntax: '"<angle>"',
      inherits: 'false',
      initialValue: '0deg',
    },
  }
})

// Size-based corner accent configuration (offset = inset from card edge; larger values clear rounded corners)
const cornerAccentConfig = {
  sm: { size: '12px', offset: '11px', borderWidth: '1.5px' },
  md: { size: '16px', offset: '13px', borderWidth: '2px' },
  lg: { size: '20px', offset: '15px', borderWidth: '2px' },
}

const CornerAccent = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $position: string; $glowColor: string; $size: GameCardSize }>(({
  $position,
  $glowColor,
  $size,
}) => {
  const config = cornerAccentConfig[$size]
  return {
    position: 'absolute',
    width: config.size,
    height: config.size,
    pointerEvents: 'none',
    opacity: 0.6,

    ...($position === 'top-left' && {
      top: config.offset,
      left: config.offset,
      borderTop: `${config.borderWidth} solid ${$glowColor}`,
      borderLeft: `${config.borderWidth} solid ${$glowColor}`,
    }),
    ...($position === 'top-right' && {
      top: config.offset,
      right: config.offset,
      borderTop: `${config.borderWidth} solid ${$glowColor}`,
      borderRight: `${config.borderWidth} solid ${$glowColor}`,
    }),
    ...($position === 'bottom-left' && {
      bottom: config.offset,
      left: config.offset,
      borderBottom: `${config.borderWidth} solid ${$glowColor}`,
      borderLeft: `${config.borderWidth} solid ${$glowColor}`,
    }),
    ...($position === 'bottom-right' && {
      bottom: config.offset,
      right: config.offset,
      borderBottom: `${config.borderWidth} solid ${$glowColor}`,
      borderRight: `${config.borderWidth} solid ${$glowColor}`,
    }),
  }
})

// Size-based header/footer padding configuration
const headerFooterConfig = {
  sm: { padding: 'var(--game-space-sm) var(--game-space-md)', margin: '-16px' }, // 16px = theme.spacing(2)
  md: { padding: 'var(--game-space-md) var(--game-space-lg)', margin: '-24px' }, // 24px = theme.spacing(3)
  lg: { padding: 'var(--game-space-lg) var(--game-space-xl)', margin: '-32px' }, // 32px = theme.spacing(4)
}

const CardHeader = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string; $size: GameCardSize; $stickyFooter: boolean }>(({
  $glowColor,
  $size,
  $stickyFooter,
}) => {
  const config = headerFooterConfig[$size]
  return {
    padding: config.padding,
    marginBottom: 'var(--game-space-lg)',
    marginLeft: config.margin,
    marginRight: config.margin,
    marginTop: config.margin,
    borderBottom: `1px solid ${$glowColor}20`,
    background: `linear-gradient(180deg, ${$glowColor}08 0%, transparent 100%)`,
    ...($stickyFooter && { flexShrink: 0 }),
  }
})

const CardFooter = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string; $size: GameCardSize; $stickyFooter: boolean }>(({
  $glowColor,
  $size,
  $stickyFooter,
}) => {
  const config = headerFooterConfig[$size]
  return {
    padding: config.padding,
    marginTop: 'var(--game-space-lg)',
    marginLeft: config.margin,
    marginRight: config.margin,
    marginBottom: config.margin,
    borderTop: `1px solid ${$glowColor}20`,
    background: `linear-gradient(0deg, ${$glowColor}05 0%, transparent 100%)`,
    ...($stickyFooter && { flexShrink: 0 }),
  }
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GameCard = forwardRef<HTMLDivElement, GameCardProps>(function GameCard(
  {
    variant = 'default',
    size = 'md',
    interactive = false,
    glowIntensity = 'subtle',
    animatedBorder = false,
    cornerAccents = false,
    glowColor = 'var(--game-primary)',
    selected = false,
    disableBlur = false,
    disableAnimations = false,
    motionVariants,
    animateOnMount = true,
    header,
    footer,
    stickyFooter = false,
    children,
    sx,
    onClick,
    onKeyDown,
    // Premium effects
    holographicShimmer = false,
    pulsingGlow = false,
    scanLines = false,
    animatedBorderSpeed = 1,
    // Agent accessibility props
    agentId,
    agentName,
    agentContext,
    ...props
  },
  ref
) {
  // Resolve glow color
  const resolvedGlowColor = glowColor
  const isClickable = interactive && typeof onClick === 'function'
  const useStickyFooter = Boolean(stickyFooter && footer)

  // Determine which variants to use
  const variants = motionVariants || defaultVariants

  // Motion props based on whether animations are enabled
  const motionProps: Partial<HTMLMotionProps<'div'>> = disableAnimations
    ? {}
    : {
        variants: interactive ? hoverVariants : variants,
        initial: animateOnMount ? 'hidden' : 'visible',
        animate: 'visible',
        exit: 'exit',
        ...(isClickable && {
          initial: 'rest',
          whileHover: 'hover',
          whileTap: 'tap',
        }),
      }

  const handleKeyDown = useCallback((event: React.KeyboardEvent<HTMLDivElement>) => {
    onKeyDown?.(event)
    if (event.defaultPrevented || !isClickable) {
      return
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      onClick?.(event as unknown as React.MouseEvent<HTMLDivElement>)
    }
  }, [isClickable, onClick, onKeyDown])

  // Build agent data attributes
  const agentDataAttrs: Record<string, string | undefined> = {
    'data-game-component': 'card',
    'data-variant': variant,
    'data-size': size,
    'data-interactive': interactive ? 'true' : 'false',
    'data-selected': selected ? 'true' : 'false',
    'data-sticky-footer': useStickyFooter ? 'true' : 'false',
    ...(agentId && { 'data-agent-id': agentId }),
    ...(agentName && { 'data-agent-name': agentName }),
    ...Object.fromEntries(
      Object.entries(agentContext || {}).map(([k, v]) => [`data-agent-${k}`, v])
    ),
  }

  return (
    <StyledCard
      ref={ref}
      $variant={variant}
      $size={size}
      $glowIntensity={glowIntensity}
      $animatedBorder={animatedBorder}
      $glowColor={resolvedGlowColor}
      $selected={selected}
      $disableBlur={disableBlur}
      $holographicShimmer={holographicShimmer && !disableAnimations}
      $pulsingGlow={pulsingGlow && !disableAnimations}
      $scanLines={scanLines}
      $animatedBorderSpeed={animatedBorderSpeed}
      $isClickable={isClickable}
      $stickyFooter={useStickyFooter}
      style={{ cursor: isClickable ? 'pointer' : 'default' }}
      role={isClickable ? 'button' : undefined}
      tabIndex={isClickable ? 0 : undefined}
      aria-selected={selected}
      onClick={onClick}
      onKeyDown={handleKeyDown}
      {...agentDataAttrs}
      {...motionProps}
      {...props}
      // Layout margins, width, flex, etc. must live on the card root — applying `sx`
      // only to the inner content Box broke sibling spacing (e.g. mb between stacked cards).
      sx={sx}
    >
      {/* Premium effect overlays */}
      {holographicShimmer && !disableAnimations && <Box className="holographic-overlay" />}
      {scanLines && <Box className="scanlines-overlay" />}

      {cornerAccents && (
        <>
          <CornerAccent $position="top-left" $glowColor={resolvedGlowColor} $size={size} />
          <CornerAccent $position="top-right" $glowColor={resolvedGlowColor} $size={size} />
          <CornerAccent $position="bottom-left" $glowColor={resolvedGlowColor} $size={size} />
          <CornerAccent $position="bottom-right" $glowColor={resolvedGlowColor} $size={size} />
        </>
      )}

      {header && (
        <CardHeader
          $glowColor={resolvedGlowColor}
          $size={size}
          $stickyFooter={useStickyFooter}
          initial={disableAnimations ? undefined : { opacity: 0 }}
          animate={disableAnimations ? undefined : { opacity: 1 }}
          transition={{ delay: 0.1 }}
        >
          {header}
        </CardHeader>
      )}

      <Box
        data-game-card-content
        sx={{
          position: 'relative',
          zIndex: 1,
          ...(useStickyFooter && {
            flex: '1 1 auto',
            minHeight: 0,
            overflow: 'auto',
          }),
        }}
      >
        {children}
      </Box>

      {footer && (
        <CardFooter
          $glowColor={resolvedGlowColor}
          $size={size}
          $stickyFooter={useStickyFooter}
          initial={disableAnimations ? undefined : { opacity: 0 }}
          animate={disableAnimations ? undefined : { opacity: 1 }}
          transition={{ delay: 0.15 }}
        >
          {footer}
        </CardFooter>
      )}
    </StyledCard>
  )
})

export default GameCard
