import React, { forwardRef, useEffect, useState } from 'react'
import TrendingDownIcon from '@mui/icons-material/TrendingDown'
import TrendingFlatIcon from '@mui/icons-material/TrendingFlat'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import { Box, Typography, styled } from '@mui/material'
import { GameTooltip } from '.'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameMetricCard Component
 *
 * A video game-styled metric/stat card for dashboards.
 * Features animated counters, glow effects, and trend indicators.
 */

// =============================================================================
// TYPES
// =============================================================================

export type GameMetricSize = 'sm' | 'md' | 'lg'
export type GameMetricTrend = 'up' | 'down' | 'flat' | 'none'

export interface GameMetricCardProps {
  /** The metric value (number or string) */
  value: number | string
  /** Label describing the metric */
  label: string
  /** Optional icon */
  icon?: React.ReactNode
  /** Size variant */
  size?: GameMetricSize
  /** Trend direction */
  trend?: GameMetricTrend
  /** Trend value (e.g., "+12%") */
  trendValue?: string
  /** Custom glow color */
  glowColor?: string
  /** Format value as currency */
  currency?: boolean
  /** Format value as percentage */
  percentage?: boolean
  /** Suffix to add (e.g., "ms", "MB") */
  suffix?: string
  /** Prefix to add (e.g., "$", "#") */
  prefix?: string
  /** Animate the counter on mount */
  animated?: boolean
  /** Animation duration in ms */
  animationDuration?: number
  /** Tooltip text */
  tooltip?: string
  /** Click handler */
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
  sm: {
    padding: '12px 16px',
    valueSize: '1.5rem',
    labelSize: '0.7rem',
    iconSize: 20,
    trendSize: '0.65rem',
    minWidth: '100px',
  },
  md: {
    padding: '16px 20px',
    valueSize: '2rem',
    labelSize: '0.8rem',
    iconSize: 24,
    trendSize: '0.75rem',
    minWidth: '140px',
  },
  lg: {
    padding: '20px 24px',
    valueSize: '2.5rem',
    labelSize: '0.9rem',
    iconSize: 32,
    trendSize: '0.85rem',
    minWidth: '180px',
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledCardProps {
  $size: GameMetricSize
  $glowColor: string
  $clickable: boolean
}

const StyledCard = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledCardProps>(({ $size, $glowColor, $clickable }) => {
  const config = sizeConfig[$size]

  return {
    display: 'flex',
    flexDirection: 'column',
    padding: config.padding,
    minWidth: config.minWidth,
    background: 'var(--game-surface-medium)',
    border: '1px solid var(--game-border-subtle)',
    borderRadius: 'var(--game-radius-md)',
    backdropFilter: 'blur(var(--game-blur-medium))',
    WebkitBackdropFilter: 'blur(var(--game-blur-medium))',
    position: 'relative',
    overflow: 'hidden',
    transition: 'all var(--game-transition-fast) ease',
    cursor: $clickable ? 'pointer' : 'default',

    '&::before': {
      content: '""',
      position: 'absolute',
      top: 0,
      left: 0,
      right: 0,
      height: '2px',
      background: `linear-gradient(90deg, transparent, ${$glowColor}60, transparent)`,
      opacity: 0.6,
    },

    '&:hover': $clickable ? {
      borderColor: `${$glowColor}40`,
      boxShadow: `0 4px 20px ${$glowColor}20`,
      transform: 'translateY(-2px)',
    } : {},
  }
})

const HeaderRow = styled(Box)({
  display: 'flex',
  alignItems: 'flex-start',
  justifyContent: 'space-between',
  gap: 'var(--game-space-md)',
  marginBottom: 'var(--game-space-sm)',
})

const IconWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string; $size: GameMetricSize }>(
  ({ $glowColor, $size }) => {
    const config = sizeConfig[$size]
    return {
      display: 'flex',
      alignItems: 'center',
      justifyContent: 'center',
      width: config.iconSize + 12,
      height: config.iconSize + 12,
      borderRadius: 'var(--game-radius-sm)',
      background: `${$glowColor}15`,
      color: $glowColor,
      flexShrink: 0,

      '& svg': {
        fontSize: config.iconSize,
      },
    }
  }
)

const TrendBadge = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $trend: GameMetricTrend; $size: GameMetricSize }>(
  ({ $trend, $size }) => {
    const config = sizeConfig[$size]
    // Use CSS variables for theme-consistent colors
    const getStyles = () => {
      switch ($trend) {
        case 'up':
          return { bg: 'var(--game-success-glow)', color: 'var(--game-success)' }
        case 'down':
          return { bg: 'var(--game-danger-glow)', color: 'var(--game-danger)' }
        case 'flat':
          return { bg: 'var(--game-border-subtle)', color: 'var(--game-text-muted)' }
        default:
          return { bg: 'transparent', color: 'transparent' }
      }
    }
    const trendColors = getStyles()

    return {
      display: 'flex',
      alignItems: 'center',
      gap: 'var(--game-space-xs)',
      padding: 'var(--game-space-xs) var(--game-space-sm)',
      borderRadius: 'var(--game-radius-sm)',
      background: trendColors.bg,
      color: trendColors.color,
      fontSize: config.trendSize,
      fontFamily: 'var(--game-font-body)',
      fontWeight: 500,

      '& svg': {
        fontSize: '0.9em',
      },
    }
  }
)

const ValueText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameMetricSize; $glowColor: string }>(
  ({ $size, $glowColor }) => {
    const config = sizeConfig[$size]
    return {
      fontFamily: '"Rajdhani", "Orbitron", var(--game-font-heading)',
      fontSize: config.valueSize,
      fontWeight: 700,
      color: 'var(--game-text-primary)',
      lineHeight: 1.2,
      textShadow: `0 0 20px ${$glowColor}30`,
      letterSpacing: '0.02em',
    }
  }
)

const LabelText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameMetricSize }>(({ $size }) => {
  const config = sizeConfig[$size]
  return {
    fontFamily: 'var(--game-font-body)',
    fontSize: config.labelSize,
    color: 'var(--game-text-muted)',
    textTransform: 'uppercase',
    letterSpacing: '0.05em',
    marginTop: 'var(--game-space-xs)',
  }
})

// =============================================================================
// UTILITIES
// =============================================================================

function formatNumber(value: number, options?: {
  currency?: boolean
  percentage?: boolean
  prefix?: string
  suffix?: string
}): string {
  let formatted: string

  if (options?.currency) {
    formatted = new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: 'USD',
      minimumFractionDigits: 0,
      maximumFractionDigits: 2,
    }).format(value)
  } else if (options?.percentage) {
    formatted = `${value.toFixed(1)}%`
  } else if (value >= 1000000) {
    formatted = `${(value / 1000000).toFixed(1)}M`
  } else if (value >= 1000) {
    formatted = `${(value / 1000).toFixed(1)}K`
  } else if (Number.isInteger(value)) {
    formatted = value.toLocaleString()
  } else {
    formatted = value.toFixed(2)
  }

  if (options?.prefix && !options?.currency) {
    formatted = options.prefix + formatted
  }
  if (options?.suffix) {
    formatted = formatted + options.suffix
  }

  return formatted
}

function useAnimatedCounter(
  targetValue: number,
  animated: boolean,
  duration: number
): number {
  const [displayValue, setDisplayValue] = useState(animated ? 0 : targetValue)

  useEffect(() => {
    if (!animated || typeof targetValue !== 'number') {
      setDisplayValue(targetValue)
      return
    }

    const startTime = Date.now()
    const startValue = 0

    const animate = () => {
      const elapsed = Date.now() - startTime
      const progress = Math.min(elapsed / duration, 1)
      // Ease out cubic
      const eased = 1 - Math.pow(1 - progress, 3)
      const current = startValue + (targetValue - startValue) * eased

      setDisplayValue(Math.round(current))

      if (progress < 1) {
        requestAnimationFrame(animate)
      } else {
        setDisplayValue(targetValue)
      }
    }

    requestAnimationFrame(animate)
  }, [targetValue, animated, duration])

  return displayValue
}

// =============================================================================
// COMPONENT
// =============================================================================

export const GameMetricCard = forwardRef<HTMLDivElement, GameMetricCardProps>(
  function GameMetricCard(
    {
      value,
      label,
      icon,
      size = 'md',
      trend = 'none',
      trendValue,
      glowColor = 'var(--game-primary)',
      currency = false,
      percentage = false,
      suffix,
      prefix,
      animated = true,
      animationDuration = 800,
      tooltip,
      onClick,
      className,
      agentId,
      agentName,
    },
    ref
  ) {
    const numericValue = typeof value === 'number' ? value : parseFloat(value) || 0
    const animatedValue = useAnimatedCounter(
      numericValue,
      animated && typeof value === 'number',
      animationDuration
    )

    const displayValue = typeof value === 'string'
      ? value
      : formatNumber(animatedValue, { currency, percentage, prefix, suffix })

    const TrendIcon = trend === 'up'
      ? TrendingUpIcon
      : trend === 'down'
        ? TrendingDownIcon
        : TrendingFlatIcon

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'metric-card',
      'data-size': size,
      'data-trend': trend,
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
    }

    const card = (
      <StyledCard
        ref={ref}
        $size={size}
        $glowColor={glowColor}
        $clickable={!!onClick}
        onClick={onClick}
        className={className}
        role={onClick ? 'button' : undefined}
        tabIndex={onClick ? 0 : undefined}
        {...agentDataAttrs}
      >
        <HeaderRow>
          {icon && (
            <IconWrapper $glowColor={glowColor} $size={size}>
              {icon}
            </IconWrapper>
          )}
          {trend !== 'none' && trendValue && (
            <TrendBadge $trend={trend} $size={size}>
              <TrendIcon />
              {trendValue}
            </TrendBadge>
          )}
        </HeaderRow>

        <ValueText $size={size} $glowColor={glowColor}>
          {displayValue}
        </ValueText>

        <LabelText $size={size}>
          {label}
        </LabelText>
      </StyledCard>
    )

    if (tooltip) {
      return (
        <GameTooltip title={tooltip} arrow>
          {card}
        </GameTooltip>
      )
    }

    return card
  }
)

export default GameMetricCard
