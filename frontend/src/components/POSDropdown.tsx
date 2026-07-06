import React from 'react'
import {
  Box,
  FormControl,
  InputLabel,
  MenuItem,
  Select,
  SelectChangeEvent,
  Typography
} from '@mui/material'


interface POSDropdownProps {
  label: string
  value: string
  onChange: (value: string) => void
  options: Array<{ value: string; label: string }>
  fullWidth?: boolean
  variant?: 'standard' | 'compact'
}

/**
 * POS-style dropdown with larger touch targets and clear visual hierarchy.
 * Designed for easy interaction by both humans and AI agents.
 * 
 * @param variant - 'standard' (48px, default) or 'compact' (36px, for navigation)
 */
export default function POSDropdown({ 
  label, 
  value, 
  onChange, 
  options,
  fullWidth = false,
  variant = 'standard'
}: POSDropdownProps) {
  const handleChange = (event: SelectChangeEvent) => {
    onChange(event.target.value)
  }

  const isCompact = variant === 'compact'

  return (
    <FormControl 
      fullWidth={fullWidth}
      sx={{
        // When used in responsive layouts, fullWidth dropdowns must be allowed to shrink
        // (otherwise fixed minWidth forces overflow/overlap in header grids).
        minWidth: fullWidth ? 0 : (isCompact ? 150 : 180),
        width: fullWidth ? '100%' : undefined,
      }}
    >
      <InputLabel 
        sx={{ 
          fontSize: isCompact ? '0.8125rem' : '0.875rem',
          fontWeight: 500
        }}
      >
        {label}
      </InputLabel>
      <Select
        value={value}
        label={label}
        onChange={handleChange}
        sx={{
          minHeight: isCompact ? 36 : 48,
          '& .MuiSelect-select': {
            py: isCompact ? 1 : 1.5,
            px: isCompact ? 1.5 : 2,
            fontSize: isCompact ? '0.875rem' : '1rem',
            fontWeight: 500
          },
          '& .MuiOutlinedInput-notchedOutline': {
            borderWidth: 2
          },
          '&:hover .MuiOutlinedInput-notchedOutline': {
            borderWidth: 2
          },
          '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
            borderWidth: 2
          }
        }}
        MenuProps={{
          PaperProps: {
            sx: {
              mt: 1,
              '& .MuiMenuItem-root': {
                py: isCompact ? 1 : 1.5,
                px: isCompact ? 1.5 : 2,
                fontSize: isCompact ? '0.875rem' : '1rem',
                minHeight: isCompact ? 36 : 48,
                '&:hover': {
                  backgroundColor: 'action.hover'
                },
                '&.Mui-selected': {
                  backgroundColor: 'action.selected',
                  fontWeight: 600,
                  '&:hover': {
                    backgroundColor: 'action.selected'
                  }
                }
              }
            }
          }
        }}
      >
        {options.map((option) => (
          <MenuItem key={option.value} value={option.value}>
            {option.label}
          </MenuItem>
        ))}
      </Select>
    </FormControl>
  )
}

