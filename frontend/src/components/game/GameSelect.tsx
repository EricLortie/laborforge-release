import React from 'react'
import {
  FormControl,
  FormControlProps,
  InputLabel,
  MenuItem,
  Select,
  SelectChangeEvent,
  SelectProps,
  styled
} from '@mui/material'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameSelect Component
 *
 * A video game-styled select dropdown with glow effects, custom borders, and themed typography.
 * Designed for consistency with the game UI theme system.
 */



// =============================================================================
// TYPES
// =============================================================================

export type GameSelectSize = 'sm' | 'md' | 'lg'

export interface GameSelectOption {
  value: string
  label: string
  disabled?: boolean
}

export interface GameSelectProps {
  /** Unique identifier */
  id?: string
  /** Label text */
  label?: string
  /** Current value */
  value: string
  /** Available options */
  options: GameSelectOption[]
  /** Change handler */
  onChange: (value: string) => void
  /** Size preset */
  gameSize?: GameSelectSize
  /** Custom glow color (defaults to primary) */
  glowColor?: string
  /** Whether the select is disabled */
  disabled?: boolean
  /** Whether the field is required */
  required?: boolean
  /** Error state */
  error?: boolean
  /** Helper text */
  helperText?: string
  /** Full width */
  fullWidth?: boolean
  /** Additional FormControl props */
  formControlProps?: Omit<FormControlProps, 'size' | 'fullWidth' | 'disabled' | 'error' | 'required'>
  /** Additional Select props */
  selectProps?: Omit<SelectProps, 'value' | 'onChange' | 'label' | 'labelId'>
  /** Aria label for accessibility */
  ariaLabel?: string
  /**
   * Suppress hover/focus transitions. Pair with the OS-level
   * `prefers-reduced-motion` baseline (GlobalGameStyles, PR #592)
   * for fine-grained, component-level control.
   */
  disableAnimations?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledFormControlProps {
  $gameSize: GameSelectSize
  $glowColor: string
  $disableAnimations: boolean
}

const StyledFormControl = styled(FormControl, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledFormControlProps>(({ $gameSize, $glowColor, $disableAnimations }) => {
  const sizeMap = {
    sm: {
      fontSize: '0.8125rem',
      labelSize: '0.7rem',
    },
    md: {
      fontSize: '0.875rem',
      labelSize: '0.75rem',
    },
    lg: {
      fontSize: '1rem',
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
      transition: $disableAnimations ? 'none' : 'all var(--game-transition-fast) ease',

      '& fieldset': {
        borderColor: 'var(--game-border-medium)',
        borderWidth: '1px',
        transition: $disableAnimations ? 'none' : 'all var(--game-transition-fast) ease',
      },

      '&:hover fieldset': {
        borderColor: $glowColor,
      },

      '&.Mui-focused fieldset': {
        borderColor: $glowColor,
        borderWidth: '1px',
        boxShadow: `0 0 12px ${$glowColor}40, 0 0 4px ${$glowColor}60`,
      },

      // Keyboard focus outline — Mui-focused fires for both pointer and
      // keyboard, but only keyboard navigation needs the high-contrast
      // 2px outline. focus-visible is the modern accessor for that.
      '&:has(.MuiInputBase-input:focus-visible) fieldset': {
        outline: `2px solid ${$glowColor}`,
        outlineOffset: '2px',
      },

      '&.Mui-disabled': {
        backgroundColor: 'var(--game-surface-dark)',
        '& fieldset': {
          borderColor: 'var(--game-border-subtle)',
        },
      },

      // Dropdown icon
      '& .MuiSelect-icon': {
        color: 'var(--game-text-muted)',
        transition: $disableAnimations
          ? 'none'
          : 'color var(--game-transition-fast) ease, transform var(--game-transition-fast) ease',
      },

      '&:hover .MuiSelect-icon': {
        color: $glowColor,
      },

      '&.Mui-focused .MuiSelect-icon': {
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

    // Error state
    '&.Mui-error': {
      '& .MuiOutlinedInput-root': {
        '& fieldset': {
          borderColor: 'var(--game-danger)',
        },
        '&:hover fieldset': {
          borderColor: 'var(--game-danger)',
        },
        '&.Mui-focused fieldset': {
          borderColor: 'var(--game-danger)',
          boxShadow: '0 0 12px var(--game-danger-glow), 0 0 4px var(--game-danger-glow)',
        },
      },
      '& .MuiInputLabel-root': {
        color: 'var(--game-danger)',
      },
    },

    // Helper text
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

// Styled menu for dropdown options.
// disableScrollLock: true ensures the menu closes on outside click (avoids soft-lock when body scroll lock interferes).
export const gameSelectMenuProps = {
  disableScrollLock: true,
  PaperProps: {
    sx: {
      backgroundColor: 'var(--game-surface-dark)',
      border: '1px solid var(--game-border-medium)',
      borderRadius: 'var(--game-radius-sm)',
      boxShadow: '0 8px 32px rgba(0, 0, 0, 0.5), 0 0 20px var(--game-primary-glow)',
      backdropFilter: 'blur(var(--game-blur-medium))',
      mt: 0.5,

      '& .MuiMenuItem-root': {
        fontFamily: 'var(--game-font-body)',
        fontSize: '0.875rem',
        color: 'var(--game-text-primary)',
        padding: '10px 16px',
        // Plain transition — `gameSelectMenuProps` is a module-level
        // constant, NOT a styled() callback, so `$disableAnimations` is
        // out of scope here. Referencing it threw a ReferenceError at
        // module load, blocking the entire bundle from initializing
        // (regression from 53b9696bf). The OS-level
        // `prefers-reduced-motion` rule in GlobalGameStyles (PR #592)
        // still collapses this to 0 ms when the user has reduced motion
        // enabled, so accessibility is preserved.
        transition: 'all var(--game-transition-fast) ease',

        '&:hover': {
          backgroundColor: 'var(--game-surface-light)',
          color: 'var(--game-primary)',
        },

        '&.Mui-selected': {
          backgroundColor: 'var(--game-primary-glow)',
          color: 'var(--game-primary)',

          '&:hover': {
            backgroundColor: 'var(--game-primary-glow)',
            filter: 'brightness(1.1)',
          },
        },

        '&.Mui-disabled': {
          color: 'var(--game-text-muted)',
          opacity: 0.5,
        },
      },
    },
  },
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameSelect({
  id,
  label,
  value,
  options,
  onChange,
  gameSize = 'md',
  glowColor = 'var(--game-primary)',
  disabled = false,
  required = false,
  error = false,
  fullWidth = true,
  formControlProps,
  selectProps,
  ariaLabel,
  disableAnimations = false,
}: GameSelectProps) {
  const labelId = id ? `${id}-label` : label ? `${label.replace(/\s+/g, '-').toLowerCase()}-label` : undefined

  const handleChange = (event: SelectChangeEvent) => {
    onChange(event.target.value)
  }

  return (
    <StyledFormControl
      $gameSize={gameSize}
      $glowColor={glowColor}
      $disableAnimations={disableAnimations}
      size="small"
      fullWidth={fullWidth}
      disabled={disabled}
      required={required}
      error={error}
      {...formControlProps}
    >
      {label && <InputLabel id={labelId}>{label}</InputLabel>}
      <Select
        labelId={labelId}
        id={id}
        value={value}
        onChange={handleChange}
        label={label}
        MenuProps={gameSelectMenuProps}
        inputProps={{
          'aria-label': ariaLabel || (label ? `Select ${label}` : 'Select option'),
        }}
        {...selectProps}
      >
        {options.map((option) => (
          <MenuItem key={option.value} value={option.value} disabled={option.disabled}>
            {option.label}
          </MenuItem>
        ))}
      </Select>
    </StyledFormControl>
  )
}

export default GameSelect
