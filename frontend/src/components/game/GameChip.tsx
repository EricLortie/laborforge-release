import React, { forwardRef } from 'react'
import { Chip, ChipProps as MuiChipProps, styled } from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'

export type GameChipColor =
  | 'default'
  | 'primary'
  | 'secondary'
  | 'success'
  | 'danger'
  | 'warning'
  | 'info'
  /** MUI-compat alias for `danger` */
  | 'error'

export type GameChipVariant = 'filled' | 'outlined' | 'soft'
export type GameChipSize = 'sm' | 'md' | 'small' | 'medium'

export interface GameChipProps
  extends Omit<MuiChipProps, 'color' | 'variant' | 'size'> {
  color?: GameChipColor
  variant?: GameChipVariant
  size?: GameChipSize
  /** Override glow color with any CSS color value */
  glowColor?: string
  /** Show outer glow (filled/soft only) */
  glow?: boolean
  /**
   * Suppress hover transitions and the lift-on-hover transform. Pair with
   * the OS-level `prefers-reduced-motion` baseline shipped in
   * GlobalGameStyles (PR #592) for fine-grained, component-level control.
   */
  disableAnimations?: boolean

  // Agent accessibility props
  agentId?: string
  agentAction?: string
  agentContext?: Record<string, string>
}

interface ColorTokens {
  base: string
  dim: string
  glow: string
  text: string
}

const colorTokens: Record<GameChipColor, ColorTokens> = {
  default: {
    base: 'var(--game-text-muted, #9ca3af)',
    dim: 'var(--game-text-secondary, rgba(255,255,255,0.7))',
    glow: 'rgba(255, 255, 255, 0.25)',
    text: 'var(--game-text-primary, #f5f7ff)',
  },
  primary: {
    base: 'var(--game-primary, #00f0ff)',
    dim: 'var(--game-primary-dim, #00c4d4)',
    glow: 'var(--game-primary-glow, rgba(0, 240, 255, 0.4))',
    text: '#0a0a0f',
  },
  secondary: {
    base: 'var(--game-secondary, #ff00ff)',
    dim: 'var(--game-secondary-dim, #cc00cc)',
    glow: 'var(--game-secondary-glow, rgba(255, 0, 255, 0.4))',
    text: '#0a0a0f',
  },
  success: {
    base: 'var(--game-success, #00ff88)',
    dim: 'var(--game-success-dim, #00cc66)',
    glow: 'var(--game-success-glow, rgba(0, 255, 136, 0.4))',
    text: '#0a0a0f',
  },
  danger: {
    base: 'var(--game-danger, #ff3366)',
    dim: 'var(--game-danger-dim, #cc2255)',
    glow: 'var(--game-danger-glow, rgba(255, 51, 102, 0.4))',
    text: '#ffffff',
  },
  warning: {
    base: 'var(--game-warning, #ffaa00)',
    dim: 'var(--game-warning-dim, #cc8800)',
    glow: 'var(--game-warning-glow, rgba(255, 170, 0, 0.4))',
    text: '#0a0a0f',
  },
  info: {
    base: 'var(--game-info, #00aaff)',
    dim: 'var(--game-info-dim, #0088cc)',
    glow: 'var(--game-info-glow, rgba(0, 170, 255, 0.4))',
    text: '#ffffff',
  },
}

const sizeConfig = {
  sm: { height: '20px', fontSize: '0.7rem', paddingX: '8px', iconSize: '12px' },
  md: { height: '26px', fontSize: '0.8rem', paddingX: '10px', iconSize: '16px' },
}

// Normalize MUI-compat aliases to canonical Game tokens
const normalizeColor = (c: GameChipColor): keyof typeof colorTokens =>
  c === 'error' ? 'danger' : c
const normalizeSize = (s: GameChipSize): keyof typeof sizeConfig =>
  s === 'small' ? 'sm' : s === 'medium' ? 'md' : s

interface StyledChipProps {
  $color: GameChipColor
  $chipVariant: GameChipVariant
  $size: GameChipSize
  $glow: boolean
  $glowColor?: string
  $disableAnimations: boolean
}

const StyledChip = styled(Chip, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledChipProps>(({ $color, $chipVariant, $size, $glow, $glowColor, $disableAnimations }) => {
  const tokens = colorTokens[normalizeColor($color)]
  const sz = sizeConfig[normalizeSize($size)]
  const effectiveGlow = $glowColor || tokens.glow

  const variantStyle = (() => {
    if ($chipVariant === 'outlined') {
      return {
        background: 'transparent',
        color: $color === 'default' ? tokens.text : tokens.base,
        border: `1px solid ${tokens.base}`,
      }
    }
    if ($chipVariant === 'soft') {
      return {
        background: tokens.glow,
        color: $color === 'default' ? tokens.text : tokens.base,
        border: '1px solid transparent',
      }
    }
    // filled
    return {
      background: `linear-gradient(135deg, ${tokens.base} 0%, ${tokens.dim} 100%)`,
      color: tokens.text,
      border: `1px solid ${tokens.base}`,
    }
  })()

  return {
    height: sz.height,
    fontSize: sz.fontSize,
    fontFamily: 'var(--game-font-body)',
    fontWeight: 600,
    letterSpacing: '0.02em',
    borderRadius: 'var(--game-radius-sm)',
    transition: 'all var(--game-transition-fast) ease',
    ...variantStyle,
    ...($glow && $chipVariant !== 'outlined' && {
      boxShadow: `0 0 8px ${effectiveGlow}, 0 0 16px ${effectiveGlow}`,
    }),

    '& .MuiChip-label': {
      padding: `0 ${sz.paddingX}`,
    },

    '& .MuiChip-icon, & .MuiChip-avatar': {
      fontSize: sz.iconSize,
      width: sz.iconSize,
      height: sz.iconSize,
      marginLeft: sz.paddingX,
      marginRight: '-4px',
      color: $chipVariant === 'filled' ? tokens.text : tokens.base,
    },

    '& .MuiChip-deleteIcon': {
      fontSize: sz.iconSize,
      width: sz.iconSize,
      height: sz.iconSize,
      marginRight: sz.paddingX,
      marginLeft: '-4px',
      color: $chipVariant === 'filled' ? tokens.text : tokens.base,
      opacity: 0.7,
      transition: 'opacity var(--game-transition-fast) ease',
      '&:hover': {
        opacity: 1,
        color: $chipVariant === 'filled' ? tokens.text : tokens.base,
      },
    },

    ...($disableAnimations && {
      transition: 'none',
    }),

    '&.MuiChip-clickable:hover': {
      ...(!$disableAnimations && { transform: 'translateY(-1px)' }),
      ...($chipVariant === 'outlined' && {
        background: tokens.glow,
      }),
      ...($chipVariant === 'soft' && {
        background: tokens.glow,
        filter: 'brightness(1.15)',
      }),
      ...($chipVariant === 'filled' && {
        filter: 'brightness(1.1)',
      }),
    },

    // Keyboard focus ring — sighted keyboard users need a visible
    // affordance for the focus position. Mirrors the GameButton pattern
    // (2px outline + soft outer glow) so the focus treatment is
    // consistent across interactive game-theme primitives.
    '&.MuiChip-clickable:focus-visible, &[tabindex]:focus-visible': {
      outline: '2px solid var(--game-primary)',
      outlineOffset: '2px',
      boxShadow: '0 0 12px color-mix(in srgb, var(--game-primary) 40%, transparent)',
    },

    '&.Mui-disabled': {
      opacity: 0.5,
      pointerEvents: 'none',
    },
  }
})

/**
 * GameChip — first-class chip primitive.
 *
 * Replaces raw `<Chip>` usage with a CSS-var-driven, ecosystem-themable
 * variant. Three visual modes (filled, outlined, soft) cover most needs;
 * the seven semantic colors map to the same tokens as the rest of the
 * Game library so brand overrides flow through.
 */
export const GameChip = forwardRef<HTMLDivElement, GameChipProps>(function GameChip(
  {
    color = 'default',
    variant = 'soft',
    size = 'md',
    glow = false,
    glowColor,
    disableAnimations = false,
    agentId,
    agentAction,
    agentContext,
    ...props
  },
  ref,
) {
  const agentDataAttrs: Record<string, string | undefined> = {
    'data-game-component': 'chip',
    'data-color': normalizeColor(color),
    'data-variant': variant,
    'data-size': normalizeSize(size),
    ...(agentId && { 'data-agent-id': agentId }),
    ...(agentAction && { 'data-agent-action': agentAction }),
    ...Object.fromEntries(
      Object.entries(agentContext || {}).map(([k, v]) => [`data-agent-${k}`, v]),
    ),
  }

  return (
    <StyledChip
      ref={ref}
      $color={color}
      $chipVariant={variant}
      $size={size}
      $glow={glow}
      $glowColor={glowColor}
      $disableAnimations={disableAnimations}
      {...agentDataAttrs}
      {...props}
    />
  )
})

export default GameChip
