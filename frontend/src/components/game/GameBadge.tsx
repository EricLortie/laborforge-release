import React, { forwardRef } from 'react'
import { Box, Typography, styled } from '@mui/material'
import { motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameBadge Component
 *
 * A video game-styled badge/chip for status indicators and labels.
 * Features glow effects, pulse animations, and severity colors.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameBadgeSize = 'xs' | 'sm' | 'md' | 'lg'
export type GameBadgeVariant = 'filled' | 'outlined' | 'soft' | 'glow'
export type GameBadgeSeverity = 'primary' | 'success' | 'warning' | 'error' | 'info' | 'neutral'

export interface GameBadgeProps {
  /** Badge content */
  children?: React.ReactNode
  /** Label casing — default uppercase matches status chips; use `none` for proper nouns (e.g. job titles). */
  textCasing?: 'uppercase' | 'none'
  /** Size variant */
  size?: GameBadgeSize
  /** Visual variant */
  variant?: GameBadgeVariant
  /** Color severity */
  severity?: GameBadgeSeverity
  /** Custom color (overrides severity) */
  color?: string
  /** Icon before content */
  icon?: React.ReactNode
  /** Icon after content */
  endIcon?: React.ReactNode
  /** Pulsing animation */
  pulse?: boolean
  /** Make badge clickable */
  onClick?: () => void
  /** Additional className */
  className?: string

  // Agent accessibility props
  agentId?: string
  agentName?: string
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const sizeConfig = {
  xs: {
    padding: '2px 6px',
    fontSize: '0.65rem',
    iconSize: 12,
    gap: '4px',
    borderRadius: '4px',
  },
  sm: {
    padding: '3px 8px',
    fontSize: '0.7rem',
    iconSize: 14,
    gap: '5px',
    borderRadius: '5px',
  },
  md: {
    padding: '4px 10px',
    fontSize: '0.8rem',
    iconSize: 16,
    gap: '6px',
    borderRadius: '6px',
  },
  lg: {
    padding: '6px 14px',
    fontSize: '0.9rem',
    iconSize: 18,
    gap: '8px',
    borderRadius: '8px',
  },
}

// =============================================================================
// SEVERITY COLORS
// =============================================================================

/**
 * Severity → CSS-variable color map, shared with GameStatusDot so a dot and a
 * badge of the same severity render the same color (one source of truth).
 */
export const severityColors: Record<GameBadgeSeverity, string> = {
  primary: 'var(--game-primary)',
  success: 'var(--game-success)',
  warning: 'var(--game-warning)',
  error: 'var(--game-danger)',
  info: 'var(--game-info)',
  neutral: 'var(--game-text-muted)',
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledBadgeProps {
  $size: GameBadgeSize
  $variant: GameBadgeVariant
  $color: string
  $severity: GameBadgeSeverity
  $clickable: boolean
  $pulse: boolean
  $textCasing: 'uppercase' | 'none'
}

const StyledBadge = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledBadgeProps>(({ $size, $variant, $color, $severity, $clickable, $pulse, $textCasing }) => {
  const config = sizeConfig[$size]

  const getBackground = () => {
    switch ($variant) {
      case 'filled':
        return $color
      case 'outlined':
        return 'transparent'
      case 'soft':
        return `${$color}20`
      case 'glow':
        return `linear-gradient(135deg, ${$color}30, ${$color}10)`
      default:
        return $color
    }
  }

  const getBorder = () => {
    switch ($variant) {
      case 'filled':
        return 'none'
      case 'outlined':
        return `1px solid ${$color}`
      case 'soft':
        return `1px solid ${$color}30`
      case 'glow':
        return `1px solid ${$color}50`
      default:
        return 'none'
    }
  }

  const getTextColor = () => {
    switch ($variant) {
      case 'filled':
        return $severity === 'warning' || $severity === 'success' || $severity === 'info'
          ? 'var(--game-surface-dark)'
          : 'var(--game-text-primary)'
      case 'outlined':
      case 'soft':
      case 'glow':
        return $color
      default:
        return '#fff'
    }
  }

  return {
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: config.gap,
    padding: config.padding,
    borderRadius: config.borderRadius,
    background: getBackground(),
    border: getBorder(),
    cursor: $clickable ? 'pointer' : 'default',
    transition: 'all var(--game-transition-fast) ease',
    fontFamily: 'var(--game-font-heading)',
    fontSize: config.fontSize,
    fontWeight: 600,
    color: getTextColor(),
    letterSpacing: '0.03em',
    textTransform: $textCasing === 'none' ? 'none' : 'uppercase',
    whiteSpace: 'nowrap',
    userSelect: 'none',

    ...($variant === 'glow' && {
      boxShadow: `
        0 0 8px ${$color}30,
        inset 0 0 8px ${$color}15
      `,
    }),

    ...($pulse && {
      animation: 'gameBadgePulse 2s ease-in-out infinite',
    }),

    ...($clickable && {
      '&:hover': {
        transform: 'translateY(-1px)',
        boxShadow: `0 4px 12px ${$color}40`,
        ...(($variant === 'outlined' || $variant === 'soft') && {
          background: `${$color}25`,
        }),
      },

      '&:active': {
        transform: 'translateY(0)',
      },
    }),

    '& svg': {
      fontSize: config.iconSize,
    },

    '@keyframes gameBadgePulse': {
      '0%, 100%': {
        opacity: 1,
        boxShadow: `0 0 8px ${$color}30`,
      },
      '50%': {
        opacity: 0.8,
        boxShadow: `0 0 16px ${$color}50`,
      },
    },
  }
})

const IconWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameBadgeSize }>(({ $size }) => {
  const config = sizeConfig[$size]
  return {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',

    '& svg': {
      fontSize: config.iconSize,
    },
  }
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GameBadge = forwardRef<HTMLDivElement, GameBadgeProps>(
  function GameBadge(
    {
      children,
      textCasing = 'uppercase',
      size = 'md',
      variant = 'filled',
      severity = 'primary',
      color,
      icon,
      endIcon,
      pulse = false,
      onClick,
      className,
      agentId,
      agentName,
    },
    ref
  ) {
    const resolvedColor = color || severityColors[severity]

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'badge',
      'data-size': size,
      'data-variant': variant,
      'data-severity': severity,
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
    }

    return (
      <StyledBadge
        ref={ref}
        $size={size}
        $variant={variant}
        $color={resolvedColor}
        $severity={severity}
        $clickable={!!onClick}
        $pulse={pulse}
        $textCasing={textCasing}
        onClick={onClick}
        className={className}
        role={onClick ? 'button' : undefined}
        tabIndex={onClick ? 0 : undefined}
        whileHover={onClick ? { scale: 1.02 } : undefined}
        whileTap={onClick ? { scale: 0.98 } : undefined}
        {...agentDataAttrs}
      >
        {icon && <IconWrapper $size={size}>{icon}</IconWrapper>}
        {children}
        {endIcon && <IconWrapper $size={size}>{endIcon}</IconWrapper>}
      </StyledBadge>
    )
  }
)

export default GameBadge
