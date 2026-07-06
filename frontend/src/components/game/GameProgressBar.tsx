import React, { forwardRef } from 'react'
import { Box, LinearProgress, Typography, styled } from '@mui/material'
import { motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameProgressBar Component
 *
 * A video game-styled progress bar for loading states and metrics.
 * Features glow effects, animations, and customizable appearance.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameProgressSize = 'sm' | 'md' | 'lg'
export type GameProgressVariant = 'determinate' | 'indeterminate' | 'buffer'

export interface GameProgressBarProps {
  /** Current progress value (0-100) */
  value?: number
  /** Buffer value for buffer variant */
  bufferValue?: number
  /** Progress variant */
  variant?: GameProgressVariant
  /** Size variant */
  size?: GameProgressSize
  /** Show percentage label */
  showLabel?: boolean
  /** Custom label */
  label?: string
  /** Label position */
  labelPosition?: 'top' | 'right' | 'inside'
  /** Custom glow color */
  glowColor?: string
  /** Striped animation */
  striped?: boolean
  /** Animated stripes */
  animated?: boolean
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
    height: 6,
    borderRadius: 3,
    labelSize: '0.7rem',
  },
  md: {
    height: 10,
    borderRadius: 5,
    labelSize: '0.8rem',
  },
  lg: {
    height: 16,
    borderRadius: 8,
    labelSize: '0.9rem',
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledProgressProps {
  $size: GameProgressSize
  $glowColor: string
  $striped: boolean
  $animated: boolean
}

const ProgressWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $labelPosition: string }>(({ $labelPosition }) => ({
  display: 'flex',
  alignItems: $labelPosition === 'right' ? 'center' : 'flex-start',
  flexDirection: $labelPosition === 'top' ? 'column' : 'row',
  gap: $labelPosition === 'top' ? '6px' : '12px',
  width: '100%',
}))

const ProgressContainer = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameProgressSize }>(({ $size }) => {
  const config = sizeConfig[$size]
  return {
    position: 'relative',
    flex: 1,
    width: '100%',
    height: config.height,
    borderRadius: config.borderRadius,
    background: 'rgba(255, 255, 255, 0.05)',
    border: '1px solid rgba(255, 255, 255, 0.1)',
    overflow: 'hidden',
  }
})

const StyledProgress = styled(LinearProgress, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledProgressProps>(({ $size, $glowColor, $striped, $animated }) => {
  const config = sizeConfig[$size]

  return {
    height: '100%',
    borderRadius: config.borderRadius,
    backgroundColor: 'transparent',

    '& .MuiLinearProgress-bar': {
      borderRadius: config.borderRadius,
      background: $striped
        ? `repeating-linear-gradient(
            45deg,
            ${$glowColor},
            ${$glowColor} 10px,
            ${$glowColor}cc 10px,
            ${$glowColor}cc 20px
          )`
        : `linear-gradient(90deg, ${$glowColor}80, ${$glowColor})`,
      boxShadow: `
        0 0 8px ${$glowColor}60,
        inset 0 0 4px rgba(255, 255, 255, 0.3)
      `,
      animation: $animated && $striped
        ? 'gameProgressStripes 1s linear infinite'
        : undefined,
    },

    '& .MuiLinearProgress-bar1Buffer': {
      background: `${$glowColor}40`,
    },

    '& .MuiLinearProgress-bar2Buffer': {
      background: 'rgba(255, 255, 255, 0.1)',
    },

    '& .MuiLinearProgress-dashed': {
      display: 'none',
    },

    '@keyframes gameProgressStripes': {
      '0%': {
        backgroundPosition: '0 0',
      },
      '100%': {
        backgroundPosition: '40px 0',
      },
    },
  }
})

const TopLabel = styled(Box)(({
  display: 'flex',
  justifyContent: 'space-between',
  alignItems: 'center',
  width: '100%',
}))

const LabelText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameProgressSize }>(({ $size }) => {
  const config = sizeConfig[$size]
  return {
    fontFamily: 'var(--game-font-body)',
    fontSize: config.labelSize,
    color: 'var(--game-text-muted)',
    whiteSpace: 'nowrap',
  }
})

const ValueText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameProgressSize; $glowColor: string }>(
  ({ $size, $glowColor }) => {
    const config = sizeConfig[$size]
    return {
      fontFamily: '"Rajdhani", var(--game-font-heading)',
      fontSize: config.labelSize,
      fontWeight: 600,
      color: $glowColor,
      whiteSpace: 'nowrap',
    }
  }
)

const InsideLabel = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameProgressSize; $visible: boolean }>(
  ({ $size, $visible }) => {
    const config = sizeConfig[$size]
    return {
      position: 'absolute',
      top: '50%',
      left: '50%',
      transform: 'translate(-50%, -50%)',
      fontFamily: '"Rajdhani", var(--game-font-heading)',
      fontSize: $size === 'sm' ? '0.6rem' : config.labelSize,
      fontWeight: 600,
      color: 'white',
      textShadow: '0 1px 2px rgba(0, 0, 0, 0.5)',
      opacity: $visible && $size !== 'sm' ? 1 : 0,
      pointerEvents: 'none',
    }
  }
)

// =============================================================================
// COMPONENT
// =============================================================================

export const GameProgressBar = forwardRef<HTMLDivElement, GameProgressBarProps>(
  function GameProgressBar(
    {
      value = 0,
      bufferValue,
      variant = 'determinate',
      size = 'md',
      showLabel = false,
      label,
      labelPosition = 'top',
      glowColor = 'var(--game-primary)',
      striped = false,
      animated = false,
      className,
      agentId,
      agentName,
    },
    ref
  ) {
    const normalizedValue = Math.min(100, Math.max(0, value))

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'progress-bar',
      'data-size': size,
      'data-variant': variant,
      'data-value': String(normalizedValue),
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
    }

    const progressBar = (
      <ProgressContainer $size={size}>
        <StyledProgress
          variant={variant === 'buffer' ? 'buffer' : variant}
          value={variant !== 'indeterminate' ? normalizedValue : undefined}
          valueBuffer={bufferValue}
          $size={size}
          $glowColor={glowColor}
          $striped={striped}
          $animated={animated}
        />
        {labelPosition === 'inside' && showLabel && (
          <InsideLabel $size={size} $visible={normalizedValue > 20}>
            {Math.round(normalizedValue)}%
          </InsideLabel>
        )}
      </ProgressContainer>
    )

    if (!showLabel && !label) {
      return (
        <Box ref={ref} className={className} {...agentDataAttrs}>
          {progressBar}
        </Box>
      )
    }

    if (labelPosition === 'top') {
      return (
        <ProgressWrapper
          ref={ref}
          $labelPosition={labelPosition}
          className={className}
          {...agentDataAttrs}
        >
          <TopLabel>
            {label && <LabelText $size={size}>{label}</LabelText>}
            {showLabel && (
              <ValueText $size={size} $glowColor={glowColor}>
                {Math.round(normalizedValue)}%
              </ValueText>
            )}
          </TopLabel>
          {progressBar}
        </ProgressWrapper>
      )
    }

    if (labelPosition === 'right') {
      return (
        <ProgressWrapper
          ref={ref}
          $labelPosition={labelPosition}
          className={className}
          {...agentDataAttrs}
        >
          {progressBar}
          <ValueText $size={size} $glowColor={glowColor}>
            {label || `${Math.round(normalizedValue)}%`}
          </ValueText>
        </ProgressWrapper>
      )
    }

    return (
      <Box ref={ref} className={className} {...agentDataAttrs}>
        {progressBar}
      </Box>
    )
  }
)

export default GameProgressBar
