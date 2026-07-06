import React, { forwardRef } from 'react'
import {
  Box,
  FormControlLabel,
  FormControlLabelProps,
  Switch,
  SwitchProps,
  Typography,
  styled
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameSwitch Component
 *
 * A video game-styled toggle switch for boolean settings.
 * Features glow effects, smooth animations, and game-themed colors.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameSwitchSize = 'sm' | 'md' | 'lg'

export interface GameSwitchProps extends Omit<SwitchProps, 'size'> {
  /** Size variant */
  size?: GameSwitchSize
  /** Label text */
  label?: string
  /** Helper text below label */
  helperText?: string
  /** Label placement */
  labelPlacement?: FormControlLabelProps['labelPlacement']
  /** Custom glow color when active */
  glowColor?: string
  /** Whether the switch is in error state */
  error?: boolean
  /**
   * Suppress thumb-slide and track-color transitions. Pair with the
   * OS-level `prefers-reduced-motion` baseline (GlobalGameStyles,
   * PR #592) for fine-grained, component-level control.
   */
  disableAnimations?: boolean

  // Agent accessibility props
  agentId?: string
  agentName?: string
  agentAction?: string
}

// =============================================================================
// SIZE CONFIG
// =============================================================================

const sizeConfig = {
  sm: {
    width: 36,
    height: 20,
    thumb: 16,
    translate: 16,
  },
  md: {
    width: 44,
    height: 24,
    thumb: 20,
    translate: 20,
  },
  lg: {
    width: 56,
    height: 30,
    thumb: 26,
    translate: 26,
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledSwitchProps {
  $disableAnimations: boolean
  $size: GameSwitchSize
  $glowColor: string
  $error: boolean
}

const StyledSwitch = styled(Switch, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledSwitchProps>(({ $size, $glowColor, $error, $disableAnimations }) => {
  const config = sizeConfig[$size]
  const activeColor = $error ? 'var(--game-danger)' : $glowColor

  return {
    width: config.width,
    height: config.height,
    padding: 0,

    '& .MuiSwitch-switchBase': {
      padding: 2,
      transitionDuration: '200ms',

      '&.Mui-checked': {
        transform: `translateX(${config.translate}px)`,
        color: '#fff',

        '& + .MuiSwitch-track': {
          backgroundColor: activeColor,
          opacity: 1,
          border: `1px solid ${activeColor}`,
          boxShadow: `
            0 0 12px ${activeColor}60,
            inset 0 0 8px ${activeColor}40
          `,
        },

        '& .MuiSwitch-thumb': {
          boxShadow: `0 0 8px ${activeColor}`,
        },
      },

      // Mui-focusVisible is MUI's legacy keyboard-focus class; modern
      // browsers expose `:focus-visible` which is what a11y tooling
      // (Lighthouse, axe) checks for. Mirror the thumb-glow treatment
      // so both pathways light up; native :focus-visible takes
      // precedence on modern browsers.
      '&.Mui-focusVisible .MuiSwitch-thumb, &:has(input:focus-visible) .MuiSwitch-thumb': {
        boxShadow: `0 0 0 3px ${activeColor}40`,
      },
      '&:has(input:focus-visible)': {
        outline: `2px solid ${activeColor}`,
        outlineOffset: '2px',
        borderRadius: config.height / 2,
      },

      '&.Mui-disabled': {
        '& .MuiSwitch-thumb': {
          backgroundColor: 'rgba(255, 255, 255, 0.3)',
        },
        '& + .MuiSwitch-track': {
          opacity: 0.3,
        },
      },
    },

    '& .MuiSwitch-thumb': {
      boxSizing: 'border-box',
      width: config.thumb,
      height: config.thumb,
      backgroundColor: 'rgba(255, 255, 255, 0.9)',
      boxShadow: '0 2px 4px rgba(0, 0, 0, 0.3)',
      transition: $disableAnimations ? 'none' : 'all var(--game-transition-fast) ease',
    },

    '& .MuiSwitch-track': {
      borderRadius: config.height / 2,
      backgroundColor: 'rgba(255, 255, 255, 0.1)',
      border: '1px solid rgba(255, 255, 255, 0.2)',
      opacity: 1,
      transition: $disableAnimations ? 'none' : 'all var(--game-transition-fast) ease',
    },

    '&:hover .MuiSwitch-track': {
      backgroundColor: 'rgba(255, 255, 255, 0.15)',
      borderColor: 'rgba(255, 255, 255, 0.3)',
    },
  }
})

const LabelWrapper = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '2px',
})

const LabelText = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.9rem',
  color: 'var(--game-text-primary)',
  fontWeight: 500,
})

const HelperText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $error?: boolean }>(({ $error }) => ({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.75rem',
  color: $error ? 'var(--game-danger)' : 'var(--game-text-muted)',
}))

const StyledFormControlLabel = styled(FormControlLabel)({
  marginLeft: 0,
  marginRight: 0,
  gap: '12px',

  '& .MuiFormControlLabel-label': {
    marginLeft: 0,
  },
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GameSwitch = forwardRef<HTMLButtonElement, GameSwitchProps>(
  function GameSwitch(
    {
      size = 'md',
      label,
      helperText,
      labelPlacement = 'end',
      glowColor = 'var(--game-primary)',
      error = false,
      disabled,
      disableAnimations = false,
      agentId,
      agentName,
      agentAction,
      ...props
    },
    ref
  ) {
    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'switch',
      'data-size': size,
      'data-error': error ? 'true' : 'false',
      'data-disabled': disabled ? 'true' : 'false',
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
      ...(agentAction && { 'data-agent-action': agentAction }),
    }

    const switchElement = (
      <StyledSwitch
        ref={ref}
        $size={size}
        $glowColor={glowColor}
        $error={error}
        $disableAnimations={disableAnimations}
        disabled={disabled}
        {...agentDataAttrs}
        {...props}
      />
    )

    if (!label && !helperText) {
      return switchElement
    }

    const labelContent = (
      <LabelWrapper>
        {label && <LabelText>{label}</LabelText>}
        {helperText && <HelperText $error={error}>{helperText}</HelperText>}
      </LabelWrapper>
    )

    return (
      <StyledFormControlLabel
        control={switchElement}
        label={labelContent}
        labelPlacement={labelPlacement}
        disabled={disabled}
      />
    )
  }
)

export default GameSwitch
