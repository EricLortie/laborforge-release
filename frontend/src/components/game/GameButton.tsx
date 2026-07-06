import React, { forwardRef } from 'react'
import { CircularProgress, styled } from '@mui/material'
import { motion, type Variants } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameButton Component
 *
 * A video game-styled button with glow effects, gradient backgrounds,
 * and satisfying hover/click animations powered by framer-motion.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger' | 'success'
export type GameButtonSize = 'sm' | 'md' | 'lg'

export interface GameButtonProps extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, 'color'> {
  /** Visual variant of the button */
  variant?: GameButtonVariant
  /** Size preset */
  size?: GameButtonSize
  /** Whether the button is in a loading state */
  loading?: boolean
  /** Custom glow color (overrides variant default) */
  glowColor?: string
  /** Whether to show glow effect */
  glow?: boolean
  /** Icon to show before the label */
  startIcon?: React.ReactNode
  /** Icon to show after the label */
  endIcon?: React.ReactNode
  /** Whether the button should take full width */
  fullWidth?: boolean
  /** Disable animations */
  disableAnimations?: boolean
  /**
   * MUI-style sx override forwarded to the styled button. Kept as a loose type
   * to match consumers that build sx blocks from utility helpers (some of which
   * produce wider types than the strict `SxProps<Theme>` surface).
   */
  sx?: any

  // Agent accessibility props
  /** Unique identifier for agent interaction */
  agentId?: string
  /** Human-readable name/action for agent interaction */
  agentAction?: string
  /** Additional agent context data */
  agentContext?: Record<string, string>
}

// =============================================================================
// COLOR CONFIG (using CSS variables for theme support)
// =============================================================================

const variantColors = {
  primary: {
    background: 'linear-gradient(135deg, var(--game-primary, #00f0ff) 0%, var(--game-primary-dim, #00c4d4) 100%)',
    backgroundHover: 'linear-gradient(135deg, var(--game-primary-light, var(--game-primary, #00f0ff)) 0%, var(--game-primary, #00f0ff) 100%)',
    text: '#0a0a0f',
    border: 'var(--game-primary, #00f0ff)',
    glow: 'var(--game-primary, #00f0ff)',
  },
  secondary: {
    background: 'transparent',
    backgroundHover: 'var(--game-primary-glow, rgba(0, 240, 255, 0.4))',
    text: 'var(--game-text-primary, var(--game-primary, #ffffff))',
    border: 'var(--game-primary, #00f0ff)',
    glow: 'var(--game-primary, #00f0ff)',
  },
  ghost: {
    background: 'transparent',
    backgroundHover: 'rgba(255, 255, 255, 0.05)',
    text: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
    border: 'transparent',
    glow: 'rgba(255, 255, 255, 0.3)',
  },
  danger: {
    background: 'linear-gradient(135deg, var(--game-danger, #ff3366) 0%, var(--game-danger-dim, #cc2255) 100%)',
    backgroundHover: 'linear-gradient(135deg, var(--game-danger-light, var(--game-danger, #ff3366)) 0%, var(--game-danger, #ff3366) 100%)',
    text: '#ffffff',
    border: 'var(--game-danger, #ff3366)',
    glow: 'var(--game-danger, #ff3366)',
  },
  success: {
    background: 'linear-gradient(135deg, var(--game-success, #00ff88) 0%, var(--game-success-dim, #00cc66) 100%)',
    backgroundHover: 'linear-gradient(135deg, var(--game-success-light, var(--game-success, #00ff88)) 0%, var(--game-success, #00ff88) 100%)',
    text: '#0a0a0f',
    border: 'var(--game-success, #00ff88)',
    glow: 'var(--game-success, #00ff88)',
  },
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const sizeConfig = {
  sm: {
    height: '32px',
    padding: '0 12px',
    fontSize: '0.75rem',
    iconSize: '16px',
  },
  md: {
    height: '40px',
    padding: '0 20px',
    fontSize: '0.875rem',
    iconSize: '20px',
  },
  lg: {
    height: '48px',
    padding: '0 28px',
    fontSize: '1rem',
    iconSize: '24px',
  },
}

// =============================================================================
// ANIMATION VARIANTS
// =============================================================================

const buttonVariants: Variants = {
  rest: {
    scale: 1,
    y: 0,
  },
  hover: {
    scale: 1.02,
    y: -1,
    transition: {
      duration: 0.2,
      ease: [0.4, 0, 0.2, 1],
    },
  },
  tap: {
    scale: 0.98,
    y: 1,
    transition: {
      duration: 0.1,
    },
  },
}

const shineVariants: Variants = {
  rest: {
    x: '-100%',
    opacity: 0,
  },
  hover: {
    x: '100%',
    opacity: 1,
    transition: {
      duration: 0.5,
      ease: 'easeInOut',
    },
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledButtonProps {
  $variant: GameButtonVariant
  $size: GameButtonSize
  $glow: boolean
  $glowColor?: string
  $loading: boolean
  $fullWidth: boolean
}

const StyledButton = styled(motion.button, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledButtonProps>(({
  $variant,
  $size,
  $glow,
  $glowColor,
  $loading,
  $fullWidth,
  theme,
}) => {
  // Defensive: fallback to 'primary' if invalid variant passed
  const colors = variantColors[$variant] || variantColors.primary
  const size = sizeConfig[$size] || sizeConfig.md
  const effectiveGlowColor = $glowColor || colors.glow

  return {
    position: 'relative',
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    height: size.height,
    padding: size.padding,
    fontSize: size.fontSize,
    fontWeight: 600,
    fontFamily: 'var(--game-font-heading)',
    textTransform: 'uppercase',
    letterSpacing: '0.08em',
    color: colors.text,
    background: colors.background,
    border: $variant === 'secondary' ? `2px solid ${colors.border}` : 'none',
    borderRadius: 'var(--game-radius-sm)',
    overflow: 'hidden',
    cursor: $loading ? 'wait' : 'pointer',
    pointerEvents: $loading ? 'none' : 'auto',
    width: $fullWidth ? '100%' : 'auto',
    outline: 'none',

    // Touch-target bump on mobile/portrait-tablet viewports. The sm
    // (32 px) and md (40 px) sizes are good desktop affordances but fall
    // short of the 44 px WCAG 2.1 AAA target that protects against
    // mis-taps on thumb-driven UIs. Below the md breakpoint we expand
    // both heights to 44 px and add a few px of horizontal padding to
    // keep the proportion sane. lg already passes (48 px) and stays as
    // is. Desktop layouts keep the compact sizing so dense panels (chat
    // sidebar, header chips) aren't visually inflated.
    [theme.breakpoints.down('md')]: {
      ...($size === 'sm' && {
        height: '44px',
        padding: '0 18px',
        fontSize: '0.8125rem',
      }),
      ...($size === 'md' && {
        height: '44px',
        padding: '0 22px',
      }),
    },

    // Glow effect
    ...($glow && {
      boxShadow: `0 0 20px ${effectiveGlowColor}40, 0 0 40px ${effectiveGlowColor}20`,
    }),

    // Focus visible (keyboard navigation)
    '&:focus-visible': {
      outline: `2px solid ${effectiveGlowColor}`,
      outlineOffset: '2px',
      boxShadow: `0 0 30px ${effectiveGlowColor}60`,
    },

    // Disabled state — driven by game-theme tokens so brand-overridden
    // themes can re-color the disabled affordance instead of always
    // bottoming out on a translucent-white treatment.
    '&:disabled': {
      background: 'color-mix(in srgb, var(--game-text-primary) 5%, transparent)',
      color: 'var(--game-text-muted)',
      border:
        $variant === 'secondary'
          ? '2px solid color-mix(in srgb, var(--game-text-primary) 10%, transparent)'
          : 'none',
      boxShadow: 'none',
      cursor: 'not-allowed',
      pointerEvents: 'none',
    },

    // Inner highlight
    '&::after': {
      content: '""',
      position: 'absolute',
      top: 0,
      left: 0,
      right: 0,
      height: '50%',
      background: 'linear-gradient(180deg, rgba(255, 255, 255, 0.1) 0%, transparent 100%)',
      borderRadius: '6px 6px 0 0',
      pointerEvents: 'none',
    },
  }
})

const ShineOverlay = styled(motion.span)({
  position: 'absolute',
  top: 0,
  left: 0,
  width: '100%',
  height: '100%',
  background: 'linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.2), transparent)',
  pointerEvents: 'none',
})

const IconWrapper = styled('span', {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $position: 'start' | 'end'; $size: string }>(({
  $position,
  $size,
}) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  marginRight: $position === 'start' ? '8px' : '-4px',
  marginLeft: $position === 'end' ? '8px' : '-4px',
  '& > *': {
    fontSize: $size,
    width: $size,
    height: $size,
  },
}))

const ContentWrapper = styled(motion.span, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $loading: boolean }>(({ $loading }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  opacity: $loading ? 0 : 1,
  position: 'relative',
  zIndex: 1,
}))

const LoadingOverlay = styled(motion.span)({
  position: 'absolute',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  zIndex: 2,
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GameButton = forwardRef<HTMLButtonElement, GameButtonProps>(function GameButton(
  {
    variant = 'primary',
    size = 'md',
    loading = false,
    glowColor,
    glow = true,
    startIcon,
    endIcon,
    fullWidth = false,
    type = 'button',
    disabled,
    disableAnimations = false,
    children,
    // Agent accessibility props
    agentId,
    agentAction,
    agentContext,
    ...props
  },
  ref
) {
  const sizeValues = sizeConfig[size]
  const spinnerSize = parseInt(sizeValues.iconSize) - 4

  const motionProps = disableAnimations
    ? {}
    : {
        variants: buttonVariants,
        initial: 'rest',
        whileHover: disabled || loading ? undefined : 'hover',
        whileTap: disabled || loading ? undefined : 'tap',
      }

  // Build agent data attributes
  const agentDataAttrs: Record<string, string | undefined> = {
    'data-game-component': 'button',
    'data-variant': variant,
    'data-size': size,
    'data-loading': loading ? 'true' : 'false',
    'data-disabled': disabled ? 'true' : 'false',
    ...(agentId && { 'data-agent-id': agentId }),
    ...(agentAction && { 'data-agent-action': agentAction }),
    ...Object.fromEntries(
      Object.entries(agentContext || {}).map(([k, v]) => [`data-agent-${k}`, v])
    ),
  }

  return (
    <StyledButton
      ref={ref}
      $variant={variant}
      $size={size}
      $glow={glow && !disabled}
      $glowColor={glowColor}
      $loading={loading}
      $fullWidth={fullWidth}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading}
      aria-disabled={disabled || loading}
      {...agentDataAttrs}
      {...motionProps}
      {...props}
    >
      {/* Shine effect on hover */}
      {!disableAnimations && (
        <ShineOverlay
          variants={shineVariants}
          initial="rest"
          whileHover="hover"
        />
      )}

      <ContentWrapper $loading={loading}>
        {startIcon && (
          <IconWrapper $position="start" $size={sizeValues.iconSize}>
            {startIcon}
          </IconWrapper>
        )}
        {children}
        {endIcon && (
          <IconWrapper $position="end" $size={sizeValues.iconSize}>
            {endIcon}
          </IconWrapper>
        )}
      </ContentWrapper>

      {loading && (
        <LoadingOverlay
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ duration: 0.2 }}
        >
          <CircularProgress
            size={spinnerSize}
            thickness={4}
            sx={{ color: 'inherit' }}
          />
        </LoadingOverlay>
      )}
    </StyledButton>
  )
})

export default GameButton
