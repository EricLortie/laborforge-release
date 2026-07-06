import React, { forwardRef } from 'react'
import {
  Tooltip,
  TooltipProps as MuiTooltipProps,
  tooltipClasses,
  styled,
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'

export type GameTooltipColor =
  | 'default'
  | 'primary'
  | 'success'
  | 'danger'
  | 'warning'
  | 'info'

export interface GameTooltipProps extends Omit<MuiTooltipProps, 'color'> {
  color?: GameTooltipColor
  /** Override accent color with any CSS value (e.g. brand override) */
  accentColor?: string
  /** Hide the arrow (default: true = arrow shown) */
  hideArrow?: boolean

  // Agent accessibility props
  agentId?: string
  agentContext?: Record<string, string>
}

const colorTokens: Record<GameTooltipColor, string> = {
  default: 'var(--game-border-bright, rgba(255,255,255,0.2))',
  primary: 'var(--game-primary, #00f0ff)',
  success: 'var(--game-success, #00ff88)',
  danger: 'var(--game-danger, #ff3366)',
  warning: 'var(--game-warning, #ffaa00)',
  info: 'var(--game-info, #00aaff)',
}

interface StyledTooltipInnerProps {
  $accent: string
}

/**
 * Inner styled wrapper. Tooltip uses a portal so we apply styles via
 * componentsProps.tooltip — this matches MUI's recommended pattern and
 * keeps the popper positioned correctly.
 */
const StyledTooltip = styled(
  ({ className, ...props }: MuiTooltipProps) => (
    <Tooltip {...props} classes={{ popper: className }} />
  ),
  {
    shouldForwardProp: shouldForwardTransientProp,
  },
)<StyledTooltipInnerProps>(({ $accent }) => ({
  [`& .${tooltipClasses.tooltip}`]: {
    background: 'var(--game-surface-dark, rgba(10, 14, 26, 0.95))',
    backdropFilter: 'blur(var(--game-blur-medium, 12px))',
    WebkitBackdropFilter: 'blur(var(--game-blur-medium, 12px))',
    color: 'var(--game-text-primary, #f5f7ff)',
    border: `1px solid ${$accent}`,
    borderRadius: 'var(--game-radius-sm)',
    fontFamily: 'var(--game-font-body)',
    fontSize: '0.75rem',
    fontWeight: 500,
    padding: '6px 10px',
    boxShadow: `0 4px 16px rgba(0, 0, 0, 0.4), 0 0 8px ${$accent}40`,
    maxWidth: 280,
    lineHeight: 1.4,
  },
  [`& .${tooltipClasses.arrow}`]: {
    color: $accent,
    '&::before': {
      background: 'var(--game-surface-dark, rgba(10, 14, 26, 0.95))',
      border: `1px solid ${$accent}`,
    },
  },
}))

/**
 * GameTooltip — themed wrapper around MUI Tooltip.
 *
 * Default color uses --game-border-bright; pass `color="primary"` (or any
 * semantic variant) for accents. Tooltips honor backdrop blur from the
 * active preset, so e.g. the `minimal` preset gets a flat background.
 */
export const GameTooltip = forwardRef<HTMLDivElement, GameTooltipProps>(
  function GameTooltip(
    {
      color = 'default',
      accentColor,
      hideArrow = false,
      arrow,
      agentId,
      agentContext,
      children,
      ...props
    },
    _ref,
  ) {
    const accent = accentColor || colorTokens[color]

    // Forward agent attrs to the trigger element by cloning if it's a single
    // React element. If consumers pass a fragment or string we skip silently.
    const augmentedChildren = (() => {
      if (!React.isValidElement(children)) return children
      if (!agentId && !agentContext) return children
      const agentAttrs: Record<string, string> = {
        'data-game-tooltip-target': 'true',
        ...(agentId && { 'data-agent-id': agentId }),
        ...Object.fromEntries(
          Object.entries(agentContext || {}).map(([k, v]) => [
            `data-agent-${k}`,
            v,
          ]),
        ),
      }
      return React.cloneElement(
        children as React.ReactElement,
        agentAttrs as Record<string, unknown>,
      )
    })()

    return (
      <StyledTooltip
        $accent={accent}
        arrow={!hideArrow && arrow !== false}
        {...props}
      >
        {augmentedChildren as React.ReactElement}
      </StyledTooltip>
    )
  },
)

export default GameTooltip
