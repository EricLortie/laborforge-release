import React, { forwardRef } from 'react'
import BlockIcon from '@mui/icons-material/Block'
import HealthyIcon from '@mui/icons-material/CheckCircle'
import UnknownIcon from '@mui/icons-material/HelpOutline'
import DisabledIcon from '@mui/icons-material/PauseCircle'
import DegradedIcon from '@mui/icons-material/Warning'
import { Box, styled } from '@mui/material'
import { motion } from 'framer-motion'
import { GameTooltip } from '.'
import { shouldForwardTransientProp } from '../../utils/styled'

/**
 * StatusPill — canonical lifecycle severity pill (Phase 6.6).
 *
 * One vocabulary, one component, one source of truth for "what state is
 * this entity in?" UI. Replaces the three competing pill-ish patterns
 * (StatusBriefArtifact, VectorStatusBadge, HealthChip / EntityBadges
 * HealthBadge) in the followup integration pass — this PR is the primitive
 * only; existing call sites are NOT migrated here. See Phase 6.7.
 *
 * Severity vocabulary mirrors the backend ``LifecycleState`` enum at
 * ``modules/lifecycle/states.py`` — when adding a new state to one, add
 * it to the other. The frontend renames ``ACTIVE`` → ``healthy`` for UI
 * clarity (operators say "healthy", code says "active") but the semantics
 * are identical.
 *
 * Mirrors the GameBadge size/variant API so it composes cleanly with the
 * rest of the game library.
 */

// =============================================================================
// TYPES
// =============================================================================

/**
 * Frontend rendering of the backend ``LifecycleState`` enum.
 *
 * Backend ``ACTIVE`` ↔ frontend ``healthy`` (UI clarity); all other states
 * map 1:1. See ``modules/lifecycle/states.py``.
 */
export type StatusPillSeverity =
  | 'healthy'
  | 'degraded'
  | 'blocked'
  | 'disabled'
  | 'unknown'

export type StatusPillSize = 'xs' | 'sm' | 'md' | 'lg'
export type StatusPillVariant = 'filled' | 'outlined' | 'soft' | 'glow'

export interface StatusPillProps {
  /** Severity — drives color, icon, and default label */
  severity: StatusPillSeverity
  /** Override the default label (e.g. "Provider degraded" instead of "Degraded") */
  label?: string
  /** Optional tooltip text — defaults to a state-appropriate description */
  tooltip?: string
  /** Disable the default tooltip (e.g. when wrapping in a custom one) */
  disableTooltip?: boolean
  /** Size variant */
  size?: StatusPillSize
  /** Visual variant */
  variant?: StatusPillVariant
  /** Pulsing animation (use for actively-degrading transitions) */
  pulse?: boolean
  /** Hide the leading icon */
  hideIcon?: boolean
  /** Custom icon (overrides severity default) */
  icon?: React.ReactNode
  /** Click handler — makes the pill interactive */
  onClick?: () => void
  /** Additional className */
  className?: string

  // Agent accessibility props
  agentId?: string
  agentName?: string
}

// =============================================================================
// SEVERITY CONFIG
// =============================================================================

interface SeverityConfig {
  /** Default human-facing label */
  label: string
  /** Default tooltip description */
  tooltip: string
  /** CSS variable for the base color */
  color: string
  /** CSS variable for the glow color */
  glow: string
  /** CSS variable for the dim color (used in some variants) */
  dim: string
  /** Default icon */
  icon: React.ComponentType<{ fontSize?: 'inherit' }>
  /** Whether the filled variant uses dark text (light backgrounds) or light */
  prefersDarkText: boolean
}

const severityConfig: Record<StatusPillSeverity, SeverityConfig> = {
  healthy: {
    label: 'Healthy',
    tooltip: 'Operational, no known issues',
    color: 'var(--game-success)',
    glow: 'var(--game-success-glow)',
    dim: 'var(--game-success-dim)',
    icon: HealthyIcon,
    prefersDarkText: true,
  },
  degraded: {
    label: 'Degraded',
    tooltip: 'Operating with reduced capacity — auto-recovery expected',
    color: 'var(--game-degraded)',
    glow: 'var(--game-degraded-glow)',
    dim: 'var(--game-degraded-dim)',
    icon: DegradedIcon,
    prefersDarkText: true,
  },
  blocked: {
    label: 'Blocked',
    tooltip:
      'Cannot operate due to a structural issue — operator action required',
    color: 'var(--game-danger)',
    glow: 'var(--game-danger-glow)',
    dim: 'var(--game-danger-dim)',
    icon: BlockIcon,
    prefersDarkText: false,
  },
  disabled: {
    label: 'Disabled',
    tooltip: 'Intentionally turned off',
    color: 'var(--game-disabled)',
    glow: 'var(--game-disabled-glow)',
    dim: 'var(--game-disabled-dim)',
    icon: DisabledIcon,
    prefersDarkText: false,
  },
  unknown: {
    label: 'Unknown',
    tooltip:
      'State could not be determined yet (no probe / catalog not synced)',
    color: 'var(--game-unknown)',
    glow: 'var(--game-unknown-glow)',
    dim: 'var(--game-unknown-dim)',
    icon: UnknownIcon,
    prefersDarkText: false,
  },
}

// =============================================================================
// SIZE CONFIG (mirrors GameBadge)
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
} as const

// =============================================================================
// STYLED COMPONENT
// =============================================================================

interface StyledPillProps {
  $size: StatusPillSize
  $variant: StatusPillVariant
  $color: string
  $glow: string
  $prefersDarkText: boolean
  $clickable: boolean
  $pulse: boolean
}

const StyledPill = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledPillProps>(
  ({ $size, $variant, $color, $glow, $prefersDarkText, $clickable, $pulse }) => {
    const config = sizeConfig[$size]

    const getBackground = () => {
      switch ($variant) {
        case 'filled':
          return $color
        case 'outlined':
          return 'transparent'
        case 'soft':
          return $glow
        case 'glow':
          return `linear-gradient(135deg, ${$glow}, transparent)`
        default:
          return $color
      }
    }

    const getBorder = () => {
      switch ($variant) {
        case 'filled':
          return `1px solid ${$color}`
        case 'outlined':
          return `1px solid ${$color}`
        case 'soft':
          return `1px solid ${$glow}`
        case 'glow':
          return `1px solid ${$color}`
        default:
          return 'none'
      }
    }

    const getTextColor = () => {
      if ($variant === 'filled') {
        return $prefersDarkText
          ? 'var(--game-surface-dark)'
          : 'var(--game-text-primary)'
      }
      return $color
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
      textTransform: 'uppercase',
      whiteSpace: 'nowrap',
      userSelect: 'none',
      lineHeight: 1.2,

      ...($variant === 'glow' && {
        boxShadow: `0 0 8px ${$glow}, inset 0 0 8px ${$glow}`,
      }),

      ...($pulse && {
        animation: 'statusPillPulse 2s ease-in-out infinite',
      }),

      ...($clickable && {
        '&:hover': {
          transform: 'translateY(-1px)',
          boxShadow: `0 4px 12px ${$glow}`,
          ...(($variant === 'outlined' || $variant === 'soft') && {
            background: $glow,
          }),
        },

        '&:active': {
          transform: 'translateY(0)',
        },
      }),

      '& svg': {
        fontSize: config.iconSize,
        flexShrink: 0,
      },

      '@keyframes statusPillPulse': {
        '0%, 100%': {
          opacity: 1,
          boxShadow: `0 0 8px ${$glow}`,
        },
        '50%': {
          opacity: 0.85,
          boxShadow: `0 0 16px ${$glow}`,
        },
      },
    }
  },
)

const IconWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: StatusPillSize }>(({ $size }) => {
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

export const StatusPill = forwardRef<HTMLDivElement, StatusPillProps>(
  function StatusPill(
    {
      severity,
      label,
      tooltip,
      disableTooltip = false,
      size = 'md',
      variant = 'soft',
      pulse = false,
      hideIcon = false,
      icon,
      onClick,
      className,
      agentId,
      agentName,
    },
    ref,
  ) {
    const config = severityConfig[severity]
    const displayLabel = label ?? config.label
    const tooltipText = tooltip ?? config.tooltip
    const SeverityIcon = config.icon

    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'status-pill',
      'data-severity': severity,
      'data-size': size,
      'data-variant': variant,
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
    }

    const pill = (
      <StyledPill
        ref={ref}
        $size={size}
        $variant={variant}
        $color={config.color}
        $glow={config.glow}
        $prefersDarkText={config.prefersDarkText}
        $clickable={!!onClick}
        $pulse={pulse}
        onClick={onClick}
        className={className}
        role={onClick ? 'button' : 'status'}
        aria-label={`${displayLabel}${tooltipText ? `: ${tooltipText}` : ''}`}
        tabIndex={onClick ? 0 : undefined}
        whileHover={onClick ? { scale: 1.02 } : undefined}
        whileTap={onClick ? { scale: 0.98 } : undefined}
        {...agentDataAttrs}
      >
        {!hideIcon && (
          <IconWrapper $size={size}>
            {icon ?? <SeverityIcon fontSize="inherit" />}
          </IconWrapper>
        )}
        {displayLabel}
      </StyledPill>
    )

    if (disableTooltip || !tooltipText) {
      return pill
    }

    return (
      <GameTooltip title={tooltipText} arrow>
        {pill}
      </GameTooltip>
    )
  },
)

export default StatusPill
