import React, { forwardRef } from 'react'
import CheckBoxIcon from '@mui/icons-material/CheckBox'
import CheckBoxOutlineBlankIcon from '@mui/icons-material/CheckBoxOutlineBlank'
import IndeterminateIcon from '@mui/icons-material/IndeterminateCheckBox'
import {
  Box,
  Checkbox,
  CheckboxProps,
  FormControlLabel,
  FormControlLabelProps,
  Typography,
  styled
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameCheckbox Component
 *
 * A video game-styled checkbox for boolean selections.
 * Features glow effects, custom icons, and game-themed colors.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameCheckboxSize = 'sm' | 'md' | 'lg'

export interface GameCheckboxProps extends Omit<CheckboxProps, 'size'> {
  /** Size variant */
  size?: GameCheckboxSize
  /** Label text */
  label?: string
  /** Helper text below label */
  helperText?: string
  /** Label placement */
  labelPlacement?: FormControlLabelProps['labelPlacement']
  /** Custom glow color when checked */
  glowColor?: string
  /** Whether the checkbox is in error state */
  error?: boolean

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
    iconSize: 18,
    labelSize: '0.85rem',
    helperSize: '0.7rem',
  },
  md: {
    iconSize: 22,
    labelSize: '0.9rem',
    helperSize: '0.75rem',
  },
  lg: {
    iconSize: 28,
    labelSize: '1rem',
    helperSize: '0.8rem',
  },
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledCheckboxProps {
  $size: GameCheckboxSize
  $glowColor: string
  $error: boolean
}

const StyledCheckbox = styled(Checkbox, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledCheckboxProps>(({ $size, $glowColor, $error }) => {
  const config = sizeConfig[$size]
  const activeColor = $error ? 'var(--game-danger)' : $glowColor

  return {
    padding: '6px',
    color: 'rgba(255, 255, 255, 0.3)',
    transition: 'all var(--game-transition-fast) ease',

    '& svg': {
      fontSize: config.iconSize,
    },

    '&:hover': {
      color: 'rgba(255, 255, 255, 0.5)',
      backgroundColor: 'rgba(255, 255, 255, 0.05)',
    },

    '&.Mui-checked': {
      color: activeColor,

      '& svg': {
        filter: `drop-shadow(0 0 4px ${activeColor}60)`,
      },
    },

    '&.MuiCheckbox-indeterminate': {
      color: activeColor,

      '& svg': {
        filter: `drop-shadow(0 0 4px ${activeColor}60)`,
      },
    },

    '&.Mui-disabled': {
      color: 'rgba(255, 255, 255, 0.15)',

      '&.Mui-checked': {
        color: 'rgba(255, 255, 255, 0.2)',
      },
    },

    // Mui-focusVisible handles the soft background tint on legacy MUI
    // focus pathways; `:has(input:focus-visible)` adds the modern
    // outline ring so sighted keyboard users get a visible focus
    // indicator (background tint alone is below the WCAG 3:1 ratio).
    '&.Mui-focusVisible': {
      backgroundColor: `${activeColor}15`,
    },
    '&:has(input:focus-visible)': {
      outline: `2px solid ${activeColor}`,
      outlineOffset: '2px',
      borderRadius: 4,
    },
  }
})

const LabelWrapper = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '2px',
})

const LabelText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameCheckboxSize }>(({ $size }) => {
  const config = sizeConfig[$size]
  return {
    fontFamily: 'var(--game-font-body)',
    fontSize: config.labelSize,
    color: 'var(--game-text-primary)',
    fontWeight: 500,
  }
})

const HelperText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: GameCheckboxSize; $error?: boolean }>(
  ({ $size, $error }) => {
    const config = sizeConfig[$size]
    return {
      fontFamily: 'var(--game-font-body)',
      fontSize: config.helperSize,
      color: $error ? 'var(--game-danger)' : 'var(--game-text-muted)',
    }
  }
)

const StyledFormControlLabel = styled(FormControlLabel)({
  marginLeft: 0,
  marginRight: 0,
  gap: '8px',

  '& .MuiFormControlLabel-label': {
    marginLeft: 0,
  },
})

// =============================================================================
// CUSTOM ICONS
// =============================================================================

const GameCheckedIcon = styled(CheckBoxIcon, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(({ $glowColor }) => ({
  borderRadius: '4px',
  background: `linear-gradient(135deg, ${$glowColor}20, transparent)`,
}))

const GameUncheckedIcon = styled(CheckBoxOutlineBlankIcon)({
  borderRadius: '4px',
  background: 'rgba(0, 0, 0, 0.2)',
})

const GameIndeterminateIcon = styled(IndeterminateIcon, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glowColor: string }>(
  ({ $glowColor }) => ({
    borderRadius: '4px',
    background: `linear-gradient(135deg, ${$glowColor}20, transparent)`,
  })
)

// =============================================================================
// COMPONENT
// =============================================================================

export const GameCheckbox = forwardRef<HTMLButtonElement, GameCheckboxProps>(
  function GameCheckbox(
    {
      size = 'md',
      label,
      helperText,
      labelPlacement = 'end',
      glowColor = 'var(--game-primary)',
      error = false,
      disabled,
      agentId,
      agentName,
      agentAction,
      ...props
    },
    ref
  ) {
    const agentDataAttrs: Record<string, string | undefined> = {
      'data-game-component': 'checkbox',
      'data-size': size,
      'data-error': error ? 'true' : 'false',
      'data-disabled': disabled ? 'true' : 'false',
      ...(agentId && { 'data-agent-id': agentId }),
      ...(agentName && { 'data-agent-name': agentName }),
      ...(agentAction && { 'data-agent-action': agentAction }),
    }

    const checkboxElement = (
      <StyledCheckbox
        ref={ref}
        $size={size}
        $glowColor={glowColor}
        $error={error}
        disabled={disabled}
        icon={<GameUncheckedIcon />}
        checkedIcon={<GameCheckedIcon $glowColor={glowColor} />}
        indeterminateIcon={<GameIndeterminateIcon $glowColor={glowColor} />}
        {...agentDataAttrs}
        {...props}
      />
    )

    if (!label && !helperText) {
      return checkboxElement
    }

    const labelContent = (
      <LabelWrapper>
        {label && <LabelText $size={size}>{label}</LabelText>}
        {helperText && (
          <HelperText $size={size} $error={error}>
            {helperText}
          </HelperText>
        )}
      </LabelWrapper>
    )

    return (
      <StyledFormControlLabel
        control={checkboxElement}
        label={labelContent}
        labelPlacement={labelPlacement}
        disabled={disabled}
      />
    )
  }
)

export default GameCheckbox
