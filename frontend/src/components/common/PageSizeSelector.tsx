import React from 'react'
import KeyboardArrowDownIcon from '@mui/icons-material/KeyboardArrowDown'
import {
  Box,
  FormControl,
  InputBase,
  MenuItem,
  Select,
  SxProps,
  Theme,
  Typography
} from '@mui/material'
import { styled } from '@mui/material/styles'
import { PAGE_SIZE_OPTIONS } from './discoveryConstants'
import type { PageSizeOption } from './discoveryConstants'
/**
 * PageSizeSelector
 *
 * Dropdown selector for results per page.
 * Integrates with pagination controls for complete pagination UX.
 *
 * Features:
 * - Dropdown selection with common page sizes
 * - Descriptive labels
 * - Keyboard accessible
 * - Compact and full variants
 */



// =============================================================================
// TYPES
// =============================================================================

export interface PageSizeSelectorProps {
  /** Current page size */
  value: number
  /** Available page size options */
  options?: PageSizeOption[]
  /** Callback when page size changes */
  onChange: (size: number) => void
  /** Variant - compact (just dropdown) or full (with label) */
  variant?: 'compact' | 'full'
  /** Label text */
  label?: string
  /** Disabled state */
  disabled?: boolean
  /** Additional styling */
  sx?: SxProps<Theme>
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const StyledSelect = styled(Select)(({ theme }) => ({
  '& .MuiSelect-select': {
    padding: '6px 32px 6px 12px',
    fontSize: '0.8rem',
    color: 'var(--game-text-secondary)',
    backgroundColor: 'var(--game-surface-medium)',
    borderRadius: 4,
    border: '1px solid var(--game-border-subtle)',
    transition: 'all 0.2s ease-in-out',
    '&:hover': {
      borderColor: 'var(--game-border-medium)',
    },
    '&:focus': {
      borderColor: 'var(--game-primary)',
      boxShadow: '0 0 0 2px rgba(0, 240, 255, 0.2)',
    },
  },
  '& .MuiSelect-icon': {
    color: 'var(--game-text-muted)',
    right: 8,
  },
  '& .MuiOutlinedInput-notchedOutline': {
    border: 'none',
  },
}))

const StyledMenuItem = styled(MenuItem)({
  fontSize: '0.8rem',
  color: 'var(--game-text-secondary)',
  '&:hover': {
    backgroundColor: 'rgba(0, 240, 255, 0.1)',
  },
  '&.Mui-selected': {
    backgroundColor: 'rgba(0, 240, 255, 0.15)',
    color: 'var(--game-primary)',
    '&:hover': {
      backgroundColor: 'rgba(0, 240, 255, 0.2)',
    },
  },
})

// =============================================================================
// COMPONENT
// =============================================================================

export function PageSizeSelector({
  value,
  options = PAGE_SIZE_OPTIONS,
  onChange,
  variant = 'full',
  label = 'Show',
  disabled = false,
  sx,
}: PageSizeSelectorProps) {
  const handleChange = (event: any) => {
    onChange(Number(event.target.value))
  }

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        ...sx,
      }}
    >
      {/* Label (full variant only) */}
      {variant === 'full' && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-muted)',
            fontSize: '0.8rem',
            whiteSpace: 'nowrap',
          }}
        >
          {label}
        </Typography>
      )}

      {/* Select */}
      <FormControl size="small" disabled={disabled}>
        <StyledSelect
          value={value}
          onChange={handleChange}
          IconComponent={KeyboardArrowDownIcon}
          MenuProps={{
            PaperProps: {
              sx: {
                bgcolor: 'var(--game-surface-dark)',
                border: '1px solid var(--game-border-medium)',
                mt: 0.5,
              },
            },
          }}
          inputProps={{
            'aria-label': 'Results per page',
          }}
        >
          {options.map((option) => (
            <StyledMenuItem key={option.value} value={option.value}>
              {option.label}
            </StyledMenuItem>
          ))}
        </StyledSelect>
      </FormControl>

      {/* Per page label (full variant only) */}
      {variant === 'full' && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-muted)',
            fontSize: '0.8rem',
            whiteSpace: 'nowrap',
          }}
        >
          per page
        </Typography>
      )}
    </Box>
  )
}

// =============================================================================
// INLINE VARIANT
// =============================================================================

export interface PageSizeInlineProps {
  /** Current page size */
  value: number
  /** Available options */
  options?: number[]
  /** Callback when changed */
  onChange: (size: number) => void
  /** Additional styling */
  sx?: SxProps<Theme>
}

/**
 * PageSizeInline - Button-style page size selector
 */
export function PageSizeInline({
  value,
  options = [12, 24, 48],
  onChange,
  sx,
}: PageSizeInlineProps) {
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 0.5,
        bgcolor: 'var(--game-surface-medium)',
        borderRadius: 1,
        border: '1px solid var(--game-border-subtle)',
        p: 0.25,
        ...sx,
      }}
      role="group"
      aria-label="Results per page"
    >
      {options.map((size) => (
        <Box
          key={size}
          component="button"
          onClick={() => onChange(size)}
          aria-pressed={value === size}
          sx={{
            px: 1,
            py: 0.5,
            fontSize: '0.75rem',
            fontWeight: 500,
            border: 'none',
            borderRadius: 0.5,
            cursor: 'pointer',
            transition: 'all 0.2s ease-in-out',
            bgcolor: value === size ? 'rgba(0, 240, 255, 0.15)' : 'transparent',
            color: value === size ? 'var(--game-primary)' : 'var(--game-text-muted)',
            '&:hover': {
              bgcolor: value === size ? 'rgba(0, 240, 255, 0.2)' : 'var(--game-surface-dark)',
              color: value === size ? 'var(--game-primary)' : 'var(--game-text-secondary)',
            },
            '&:focus-visible': {
              outline: '2px solid var(--game-primary)',
              outlineOffset: -2,
            },
          }}
        >
          {size}
        </Box>
      ))}
    </Box>
  )
}

export default PageSizeSelector
