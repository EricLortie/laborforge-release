import React, { forwardRef } from 'react'
import SearchIcon from '@mui/icons-material/Search'
import { InputAdornment, TextField, TextFieldProps, styled } from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameTextField Component
 *
 * A video game-styled text input with glow effects, custom borders, and themed typography.
 * Designed for consistency with the game UI theme system.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameTextFieldVariant = 'default' | 'search' | 'outlined'
export type GameTextFieldSize = 'sm' | 'md' | 'lg'

export interface GameTextFieldProps extends Omit<TextFieldProps, 'variant' | 'size'> {
  /** Visual variant */
  gameVariant?: GameTextFieldVariant
  /** Size preset */
  gameSize?: GameTextFieldSize
  /** Custom glow color (defaults to primary) */
  glowColor?: string
  /** Whether to show search icon (only for search variant) */
  showSearchIcon?: boolean
}

// =============================================================================
// STYLED COMPONENT
// =============================================================================

interface StyledTextFieldProps {
  $gameVariant: GameTextFieldVariant
  $gameSize: GameTextFieldSize
  $glowColor: string
}

const StyledTextField = styled(TextField, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledTextFieldProps>(({ $gameVariant, $gameSize, $glowColor }) => {
  const sizeMap = {
    sm: {
      fontSize: '0.8125rem',
      padding: '6px 12px',
      labelSize: '0.7rem',
    },
    md: {
      fontSize: '0.875rem',
      padding: '10px 14px',
      labelSize: '0.75rem',
    },
    lg: {
      fontSize: '1rem',
      padding: '14px 16px',
      labelSize: '0.8rem',
    },
  }

  const size = sizeMap[$gameSize]

  return {
    '& .MuiOutlinedInput-root': {
      fontFamily: 'var(--game-font-body)',
      fontSize: size.fontSize,
      color: 'var(--game-text-primary)',
      backgroundColor: 'var(--game-surface-medium)',
      borderRadius: 'var(--game-radius-sm)',
      transition: 'all var(--game-transition-fast) ease',

      '& fieldset': {
        borderColor: 'var(--game-border-medium)',
        borderWidth: '1px',
        transition: 'all var(--game-transition-fast) ease',
      },

      '&:hover fieldset': {
        borderColor: $glowColor,
      },

      '&.Mui-focused fieldset': {
        borderColor: $glowColor,
        borderWidth: '1px',
        boxShadow: `0 0 12px ${$glowColor}40, 0 0 4px ${$glowColor}60`,
      },

      '&.Mui-disabled': {
        backgroundColor: 'var(--game-surface-dark)',
        '& fieldset': {
          borderColor: 'var(--game-border-subtle)',
        },
      },

      '& .MuiOutlinedInput-input': {
        padding: size.padding,
        '&::placeholder': {
          color: 'var(--game-text-muted)',
          opacity: 1,
        },
      },

      // Search icon styling
      '& .MuiInputAdornment-root': {
        color: 'var(--game-text-muted)',
        transition: 'color var(--game-transition-fast) ease',
      },

      '&:hover .MuiInputAdornment-root, &.Mui-focused .MuiInputAdornment-root': {
        color: $glowColor,
      },
    },

    // Label styling
    '& .MuiInputLabel-root': {
      fontFamily: 'var(--game-font-heading)',
      fontSize: size.labelSize,
      letterSpacing: '0.05em',
      textTransform: 'uppercase',
      color: 'var(--game-text-secondary)',

      '&.Mui-focused': {
        color: $glowColor,
      },

      '&.Mui-disabled': {
        color: 'var(--game-text-muted)',
      },
    },

    // Helper text styling
    '& .MuiFormHelperText-root': {
      fontFamily: 'var(--game-font-body)',
      fontSize: '0.75rem',
      color: 'var(--game-text-muted)',
      marginTop: '4px',

      '&.Mui-error': {
        color: 'var(--game-danger)',
      },
    },
  }
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GameTextField = forwardRef<HTMLDivElement, GameTextFieldProps>(
  function GameTextField(
    {
      gameVariant = 'default',
      gameSize = 'md',
      glowColor = 'var(--game-primary)',
      showSearchIcon = true,
      InputProps,
      ...props
    },
    ref
  ) {
    // Add search icon for search variant
    const enhancedInputProps =
      gameVariant === 'search' && showSearchIcon
        ? {
            ...InputProps,
            startAdornment: InputProps?.startAdornment ?? (
              <InputAdornment position="start">
                <SearchIcon fontSize="small" />
              </InputAdornment>
            ),
          }
        : InputProps

    return (
      <StyledTextField
        ref={ref}
        $gameVariant={gameVariant}
        $gameSize={gameSize}
        $glowColor={glowColor}
        variant="outlined"
        size="small"
        InputProps={enhancedInputProps}
        {...props}
      />
    )
  }
)

export default GameTextField
