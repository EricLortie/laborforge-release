import React, { forwardRef, useMemo } from 'react'
import { Box, Skeleton, Typography, styled } from '@mui/material'
import type { ChartOptions } from 'chart.js'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameChartCard Component
 *
 * A video game-styled wrapper for Chart.js charts.
 * Provides consistent styling, headers, loading states, and game-themed visuals.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameChartSize = 'sm' | 'md' | 'lg'

export interface GameChartCardProps {
  /** Chart title */
  title?: string
  /** Chart subtitle or description */
  subtitle?: string
  /** Icon to show in header */
  icon?: React.ReactNode
  /** Header actions (buttons, controls) */
  actions?: React.ReactNode
  /** Size variant */
  size?: GameChartSize
  /** Custom glow color */
  glowColor?: string
  /** Loading state */
  loading?: boolean
  /** Error message */
  error?: string
  /** Chart height (number = px, string = CSS value) */
  height?: number | string
  /** Chart content (the actual Chart.js component) */
  children?: React.ReactNode
  /** Footer content */
  footer?: React.ReactNode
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
    headerPadding: '10px 16px',
    titleSize: '0.9rem',
    subtitleSize: '0.7rem',
    defaultHeight: 200,
  },
  md: {
    padding: '16px 20px',
    headerPadding: '14px 20px',
    titleSize: '1rem',
    subtitleSize: '0.75rem',
    defaultHeight: 280,
  },
  lg: {
    padding: '20px 24px',
    headerPadding: '18px 24px',
    titleSize: '1.1rem',
    subtitleSize: '0.8rem',
    defaultHeight: 360,
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledCardProps {
  $size: GameChartSize
  $glowColor: string
}

const StyledCard = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledCardProps>(({ $size, $glowColor }) => {
  const config = sizeConfig[$size]

  return {
    display: 'flex',
    flexDirection: 'column',
    background: 'rgba(15, 20, 30, 0.85)',
    border: '1px solid rgba(255, 255, 255, 0.08)',
    borderRadius: 'var(--game-radius-lg)',
    backdropFilter: 'blur(var(--game-blur-medium))',
    WebkitBackdropFilter: 'blur(var(--game-blur-medium))',
    overflow: 'hidden',
    position: 'relative',

    // Top accent line
    '&::before': {
      content: '""',
      position: 'absolute',
      top: 0,
      left: '20%',
      right: '20%',
      height: '1px',
      background: `linear-gradient(90deg, transparent, ${$glowColor}50, transparent)`,
    },
  }
})

const HeaderSection = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameChartSize; $glowColor: string }>(({ $size, $glowColor }) => {
  const config = sizeConfig[$size]

  return {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    padding: config.headerPadding,
    borderBottom: '1px solid rgba(255, 255, 255, 0.06)',
    background: `linear-gradient(180deg, ${$glowColor}06 0%, transparent 100%)`,
  }
})

const HeaderLeft = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
  flex: 1,
  minWidth: 0,
})

const IconWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: '36px',
  height: '36px',
  borderRadius: 'var(--game-radius-sm)',
  background: `${$glowColor}15`,
  border: `1px solid ${$glowColor}30`,
  color: $glowColor,
  flexShrink: 0,

  '& svg': {
    fontSize: '20px',
  },
}))

const TitleArea = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '2px',
  minWidth: 0,
})

const TitleText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameChartSize }>(({ $size }) => {
  const config = sizeConfig[$size]

  return {
    fontFamily: '"Rajdhani", "Orbitron", var(--game-font-heading)',
    fontWeight: 600,
    fontSize: config.titleSize,
    color: 'var(--game-text-primary)',
    letterSpacing: '0.02em',
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
  }
})

const SubtitleText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameChartSize }>(({ $size }) => {
  const config = sizeConfig[$size]

  return {
    fontSize: config.subtitleSize,
    color: 'var(--game-text-muted)',
    whiteSpace: 'nowrap',
    overflow: 'hidden',
    textOverflow: 'ellipsis',
  }
})

const ActionsWrapper = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  marginLeft: '16px',
  flexShrink: 0,
})

const ChartSection = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameChartSize; $height: number | string }>(({ $size, $height }) => {
  const config = sizeConfig[$size]

  return {
    flex: 1,
    padding: config.padding,
    minHeight: typeof $height === 'number' ? `${$height}px` : $height,
    position: 'relative',
  }
})

const LoadingSkeleton = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '12px',
  height: '100%',
  justifyContent: 'flex-end',
})

const SkeletonBar = styled(Skeleton)({
  borderRadius: '4px',
  backgroundColor: 'rgba(255, 255, 255, 0.05)',
})

const ErrorWrapper = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  height: '100%',
  padding: '20px',
})

const ErrorText = styled(Typography)({
  color: 'var(--game-danger)',
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.9rem',
  textAlign: 'center',
})

const FooterSection = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameChartSize; $glowColor: string }>(({ $size, $glowColor }) => {
  const config = sizeConfig[$size]

  return {
    padding: `10px ${config.padding.split(' ')[1]}`,
    borderTop: '1px solid rgba(255, 255, 255, 0.06)',
    background: `linear-gradient(0deg, ${$glowColor}04 0%, transparent 100%)`,
  }
})

// =============================================================================
// CHART THEME UTILITY
// =============================================================================

/**
 * Get game-themed Chart.js options that can be merged with chart-specific options.
 * Use this to ensure consistent styling across all charts.
 */
export function getGameChartOptions(glowColor: string = '#00d4ff'): Partial<ChartOptions<'line' | 'bar' | 'doughnut' | 'radar'>> {
  return {
    responsive: true,
    maintainAspectRatio: false,
    plugins: {
      legend: {
        labels: {
          color: 'rgba(255, 255, 255, 0.7)',
          font: {
            family: '"Inter", "Rajdhani", sans-serif',
            size: 11,
          },
          padding: 16,
          usePointStyle: true,
          pointStyle: 'circle',
        },
      },
      tooltip: {
        backgroundColor: 'rgba(15, 20, 30, 0.95)',
        titleColor: glowColor,
        bodyColor: 'rgba(255, 255, 255, 0.9)',
        borderColor: `${glowColor}40`,
        borderWidth: 1,
        padding: 12,
        cornerRadius: 8,
        titleFont: {
          family: '"Rajdhani", sans-serif',
          weight: 600,
          size: 13,
        },
        bodyFont: {
          family: '"Inter", sans-serif',
          size: 12,
        },
        displayColors: true,
        boxPadding: 4,
      },
    },
    scales: {
      x: {
        grid: {
          color: 'rgba(255, 255, 255, 0.05)',
          drawTicks: false,
        },
        ticks: {
          color: 'rgba(255, 255, 255, 0.5)',
          font: {
            family: '"Inter", sans-serif',
            size: 10,
          },
          padding: 8,
        },
        border: {
          color: 'rgba(255, 255, 255, 0.1)',
        },
      },
      y: {
        grid: {
          color: 'rgba(255, 255, 255, 0.05)',
          drawTicks: false,
        },
        ticks: {
          color: 'rgba(255, 255, 255, 0.5)',
          font: {
            family: '"Inter", sans-serif',
            size: 10,
          },
          padding: 8,
        },
        border: {
          display: false,
        },
      },
    },
  } as Partial<ChartOptions<'line' | 'bar' | 'doughnut' | 'radar'>>
}

/**
 * Generate game-themed colors for chart datasets.
 */
export function getGameChartColors(glowColor: string = '#00d4ff', count: number = 5): string[] {
  const baseColors = [
    glowColor,
    '#a855f7', // purple
    '#22c55e', // green
    '#f59e0b', // amber
    '#ef4444', // red
    '#3b82f6', // blue
    '#ec4899', // pink
    '#14b8a6', // teal
  ]

  return Array.from({ length: count }, (_, i) => baseColors[i % baseColors.length])
}

// =============================================================================
// COMPONENT
// =============================================================================

export const GameChartCard = forwardRef<HTMLDivElement, GameChartCardProps>(
  function GameChartCard(
    {
      title,
      subtitle,
      icon,
      actions,
      size = 'md',
      glowColor = 'var(--game-primary)',
      loading = false,
      error,
      height,
      children,
      footer,
      className,
      agentId,
      agentName,
    },
    ref
  ) {
    const config = sizeConfig[size]
    const chartHeight = height ?? config.defaultHeight

    const hasHeader = title || icon || actions

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'chart-card',
      'data-size': size,
      'data-loading': loading ? 'true' : 'false',
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
    }

    return (
      <StyledCard
        ref={ref}
        $size={size}
        $glowColor={glowColor}
        className={className}
        {...agentDataAttrs}
      >
        {hasHeader && (
          <HeaderSection $size={size} $glowColor={glowColor}>
            <HeaderLeft>
              {icon && (
                <IconWrapper $glowColor={glowColor}>
                  {icon}
                </IconWrapper>
              )}
              {(title || subtitle) && (
                <TitleArea>
                  {title && <TitleText $size={size}>{title}</TitleText>}
                  {subtitle && <SubtitleText $size={size}>{subtitle}</SubtitleText>}
                </TitleArea>
              )}
            </HeaderLeft>
            {actions && (
              <ActionsWrapper>
                {actions}
              </ActionsWrapper>
            )}
          </HeaderSection>
        )}

        <ChartSection $size={size} $height={chartHeight}>
          {loading ? (
            <LoadingSkeleton>
              <Box sx={{ display: 'flex', gap: 1, height: '100%', alignItems: 'flex-end' }}>
                {[60, 80, 45, 90, 70, 85, 55].map((height, i) => (
                  <SkeletonBar
                    key={i}
                    variant="rectangular"
                    width="14%"
                    height={`${height}%`}
                  />
                ))}
              </Box>
            </LoadingSkeleton>
          ) : error ? (
            <ErrorWrapper>
              <ErrorText>{error}</ErrorText>
            </ErrorWrapper>
          ) : (
            children
          )}
        </ChartSection>

        {footer && (
          <FooterSection $size={size} $glowColor={glowColor}>
            {footer}
          </FooterSection>
        )}
      </StyledCard>
    )
  }
)

export default GameChartCard
