import React, { forwardRef, useMemo } from 'react'
import { Box, Typography, styled } from '@mui/material'
import { GameMetricCard, GameTooltip, StatusPill } from '.'
import type { GameMetricCardProps } from './GameMetricCard'
import type { StatusPillSeverity } from './StatusPill'
import { shouldForwardTransientProp } from '../../utils/styled'

/**
 * HealthMetricCard — variant of GameMetricCard for lifecycle health metrics
 * (Phase 6.6).
 *
 * Shows a 0-100% health score with a severity-tinted ring around the value,
 * a lifecycle ``StatusPill`` derived from the score thresholds, and an
 * optional sparkline for short-term trend.
 *
 * Replaces the inline Chart.js doughnut pattern used in the current
 * ``SystemHealthPanel`` (see ``frontend/src/components/monitoring/
 * SystemHealthPanel.tsx``). This is the primitive only — Phase 6.7
 * swaps the call sites.
 */

// =============================================================================
// TYPES
// =============================================================================

export type HealthMetricSize = 'sm' | 'md' | 'lg'

export interface HealthMetricCardProps {
  /** Display label (e.g. "Platform Health", "Provider Health") */
  label: string
  /** Health score 0–100 (or null/undefined for UNKNOWN state) */
  score: number | null | undefined
  /**
   * Optional explicit severity override. If omitted, severity is derived
   * from the score using the standard thresholds (≥90 healthy, ≥70 degraded,
   * ≥40 blocked, <40 blocked, null → unknown).
   */
  severity?: StatusPillSeverity
  /** Display label inside the pill (overrides default) */
  severityLabel?: string
  /** Optional sparkline: short series of recent score samples (most recent last) */
  sparkline?: number[]
  /** Size variant */
  size?: HealthMetricSize
  /** Optional leading icon */
  icon?: React.ReactNode
  /** Tooltip text — defaults to a state-appropriate description */
  tooltip?: string
  /** Click handler — makes the card interactive */
  onClick?: () => void
  /** Additional className */
  className?: string
  /** Suppress the trailing percentage sign (rare — e.g. when score is dimensionless) */
  hidePercentSuffix?: boolean

  // Forwarded onto the inner GameMetricCard for agent integration
  agentId?: GameMetricCardProps['agentId']
  agentName?: GameMetricCardProps['agentName']
}

// =============================================================================
// SCORE → SEVERITY
// =============================================================================

/**
 * Standard thresholds — match the buckets used by ``PlatformHealthPanel`` so
 * existing operator intuition carries over.
 */
export function scoreToSeverity(
  score: number | null | undefined,
): StatusPillSeverity {
  if (score === null || score === undefined || Number.isNaN(score)) {
    return 'unknown'
  }
  if (score >= 90) return 'healthy'
  if (score >= 70) return 'degraded'
  return 'blocked'
}

function severityToColorVar(severity: StatusPillSeverity): string {
  switch (severity) {
    case 'healthy':
      return 'var(--game-success)'
    case 'degraded':
      return 'var(--game-degraded)'
    case 'blocked':
      return 'var(--game-danger)'
    case 'disabled':
      return 'var(--game-disabled)'
    case 'unknown':
    default:
      return 'var(--game-unknown)'
  }
}

// =============================================================================
// STYLED: minimal SVG sparkline
// =============================================================================

const SparklineSvg = styled('svg', {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $color: string }>(({ $color }) => ({
  display: 'block',
  width: '100%',
  height: '32px',
  '& path.spark-line': {
    stroke: $color,
    strokeWidth: 1.5,
    fill: 'none',
  },
  '& path.spark-fill': {
    fill: $color,
    opacity: 0.15,
  },
}))

interface SparklineProps {
  values: number[]
  color: string
}

function Sparkline({ values, color }: SparklineProps) {
  if (!values || values.length < 2) return null

  const max = Math.max(...values, 100)
  const min = Math.min(...values, 0)
  const range = Math.max(max - min, 1)
  const width = 100
  const height = 32
  const stepX = width / (values.length - 1)

  const points = values.map((v, i) => {
    const x = i * stepX
    const y = height - ((v - min) / range) * height
    return [x, y] as const
  })

  const linePath = points
    .map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x.toFixed(2)},${y.toFixed(2)}`)
    .join(' ')
  const fillPath = `${linePath} L${width.toFixed(2)},${height} L0,${height} Z`

  return (
    <SparklineSvg
      $color={color}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path className="spark-fill" d={fillPath} />
      <path className="spark-line" d={linePath} />
    </SparklineSvg>
  )
}

// =============================================================================
// STYLED WRAPPER
// =============================================================================

const Wrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $color: string; $clickable: boolean }>(({ $color, $clickable }) => ({
  position: 'relative',
  borderRadius: 'var(--game-radius-md)',
  // Inset severity-tinted border that survives backdrop blur on the inner card
  boxShadow: `inset 0 0 0 1px ${$color}55`,
  transition: 'all var(--game-transition-fast) ease',
  cursor: $clickable ? 'pointer' : 'default',
  '&:hover': $clickable
    ? {
        boxShadow: `inset 0 0 0 1px ${$color}, 0 4px 18px ${$color}22`,
      }
    : {},
  // The accent strip at top blends with the existing GameMetricCard ::before
  '&::before': {
    content: '""',
    position: 'absolute',
    inset: '-1px -1px auto -1px',
    height: '3px',
    background: `linear-gradient(90deg, transparent, ${$color}, transparent)`,
    borderRadius: 'var(--game-radius-md) var(--game-radius-md) 0 0',
    pointerEvents: 'none',
    zIndex: 1,
  },
}))

const SparklineRow = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '4px',
  padding: '0 var(--game-space-lg) var(--game-space-sm)',
  marginTop: 'calc(-1 * var(--game-space-sm))',
})

const SparklineLabel = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.65rem',
  color: 'var(--game-text-muted)',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
})

const PillRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'flex-start',
  gap: 'var(--game-space-sm)',
  padding: '0 var(--game-space-lg) var(--game-space-md)',
})

// =============================================================================
// COMPONENT
// =============================================================================

export const HealthMetricCard = forwardRef<HTMLDivElement, HealthMetricCardProps>(
  function HealthMetricCard(
    {
      label,
      score,
      severity: severityProp,
      severityLabel,
      sparkline,
      size = 'md',
      icon,
      tooltip,
      onClick,
      className,
      hidePercentSuffix = false,
      agentId,
      agentName,
    },
    ref,
  ) {
    const severity = severityProp ?? scoreToSeverity(score)
    const color = useMemo(() => severityToColorVar(severity), [severity])

    const displayValue =
      score === null || score === undefined || Number.isNaN(score)
        ? '—'
        : Math.round(score)
    const numericForCard = typeof displayValue === 'number' ? displayValue : 0
    const showValueAsString = typeof displayValue !== 'number'

    return (
      <Wrapper
        ref={ref}
        $color={color}
        $clickable={!!onClick}
        className={className}
        data-game-component="health-metric-card"
        data-severity={severity}
        data-size={size}
      >
        <GameMetricCard
          value={showValueAsString ? displayValue : numericForCard}
          label={label}
          size={size}
          icon={icon}
          glowColor={color}
          suffix={!showValueAsString && !hidePercentSuffix ? '%' : undefined}
          animated={!showValueAsString}
          tooltip={tooltip}
          onClick={onClick}
          agentId={agentId}
          agentName={agentName}
        />
        <PillRow>
          <StatusPill
            severity={severity}
            label={severityLabel}
            size="xs"
            variant="soft"
            disableTooltip={!!tooltip}
          />
        </PillRow>
        {sparkline && sparkline.length >= 2 && (
          <SparklineRow>
            <SparklineLabel>Recent trend</SparklineLabel>
            <GameTooltip
              title={`${sparkline.length} samples · latest ${Math.round(
                sparkline[sparkline.length - 1],
              )}`}
            >
              <span>
                <Sparkline values={sparkline} color={color} />
              </span>
            </GameTooltip>
          </SparklineRow>
        )}
      </Wrapper>
    )
  },
)

export default HealthMetricCard
