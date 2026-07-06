import React, { useCallback, useEffect, useRef, useState } from 'react'
import SearchIcon from '@mui/icons-material/Search'
import {
  Autocomplete,
  Box,
  CircularProgress,
  InputAdornment,
  Paper,
  TextField,
  Typography
} from '@mui/material'
/**
 * AsyncSearchAutocomplete Component
 *
 * Reusable async autocomplete for searching large datasets.
 * Debounces user input and fetches results from a backend API.
 * Designed for scalability (tens of thousands of items).
 *
 * Features:
 * - Debounced search (300ms default)
 * - Backend-powered search with pagination
 * - Game theme styling
 * - Shows recent/popular items when input is empty
 * - Loading and error states
 * - Keyboard navigation
 *
 * Usage:
 * ```tsx
 * <AsyncSearchAutocomplete
 *   value={selectedEcosystem}
 *   onChange={setSelectedEcosystem}
 *   searchFn={async (query) => {
 *     const res = await api.get('/api/public/ecosystems', { params: { search: query, limit: 20 } })
 *     return res.data.ecosystems.map(e => ({ id: e.slug, label: e.name, secondary: `${e.agent_count} agents` }))
 *   }}
 *   placeholder="Search ecosystems..."
 *   label="Ecosystem"
 * />
 * ```
 */



export interface SearchOption {
  /** Unique identifier for the option */
  id: string
  /** Primary display label */
  label: string
  /** Optional secondary text (e.g., count, description) */
  secondary?: string
  /** Optional icon element */
  icon?: React.ReactNode
  /** Optional metadata for custom rendering */
  meta?: Record<string, any>
}

export interface AsyncSearchAutocompleteProps {
  /** Current selected value (option id) */
  value: string
  /** Callback when value changes */
  onChange: (value: string) => void
  /**
   * Async function to search for options.
   * Called with the search query, returns array of options.
   * Should handle empty query to return default/popular items.
   */
  searchFn: (query: string) => Promise<SearchOption[]>
  /** Placeholder text */
  placeholder?: string
  /** Label for the input */
  label?: string
  /** Debounce delay in ms (default: 300) */
  debounceMs?: number
  /** Minimum characters before search (default: 0) */
  minChars?: number
  /** Whether the input is disabled */
  disabled?: boolean
  /** Size variant */
  size?: 'small' | 'medium'
  /** Custom "no results" message */
  noResultsText?: string
  /** Custom loading text */
  loadingText?: string
  /** Whether to show the "All" option (default: true) */
  showAllOption?: boolean
  /** Label for the "All" option */
  allOptionLabel?: string
  /** Whether to use compact styling */
  compact?: boolean
}

// Debounce hook
function useDebounce<T>(value: T, delay: number): T {
  const [debouncedValue, setDebouncedValue] = useState(value)

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedValue(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])

  return debouncedValue
}

export function AsyncSearchAutocomplete({
  value,
  onChange,
  searchFn,
  placeholder = 'Search...',
  label,
  debounceMs = 300,
  minChars = 0,
  disabled = false,
  size = 'small',
  noResultsText = 'No results found',
  loadingText = 'Searching...',
  showAllOption = true,
  allOptionLabel = 'All',
  compact = false,
}: AsyncSearchAutocompleteProps) {
  const [inputValue, setInputValue] = useState('')
  const [options, setOptions] = useState<SearchOption[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [open, setOpen] = useState(false)

  // Track if component is mounted to avoid state updates after unmount
  const mountedRef = useRef(true)
  useEffect(() => {
    mountedRef.current = true
    return () => { mountedRef.current = false }
  }, [])

  const debouncedInput = useDebounce(inputValue, debounceMs)

  // Fetch options when debounced input changes
  useEffect(() => {
    // Skip if input is below minimum chars (unless empty for default results)
    if (debouncedInput.length > 0 && debouncedInput.length < minChars) {
      setOptions([])
      return
    }

    const fetchOptions = async () => {
      setLoading(true)
      setError(null)

      try {
        const results = await searchFn(debouncedInput)
        if (mountedRef.current) {
          setOptions(results)
        }
      } catch (err) {
        if (mountedRef.current) {
          setError('Failed to load results')
          setOptions([])
        }
      } finally {
        if (mountedRef.current) {
          setLoading(false)
        }
      }
    }

    fetchOptions()
  }, [debouncedInput, minChars, searchFn])

  // Load initial options when dropdown opens
  useEffect(() => {
    if (open && options.length === 0 && !loading && inputValue === '') {
      const loadInitial = async () => {
        setLoading(true)
        try {
          const results = await searchFn('')
          if (mountedRef.current) {
            setOptions(results)
          }
        } catch {
          // Silently fail for initial load
        } finally {
          if (mountedRef.current) {
            setLoading(false)
          }
        }
      }
      loadInitial()
    }
  }, [open, options.length, loading, inputValue, searchFn])

  // Build options list with optional "All" option
  const displayOptions: SearchOption[] = showAllOption
    ? [{ id: '', label: allOptionLabel }, ...options]
    : options

  // Find the selected option
  const selectedOption = displayOptions.find(opt => opt.id === value) || null

  const handleChange = useCallback(
    (_: React.SyntheticEvent, newValue: SearchOption | null) => {
      onChange(newValue?.id || '')
    },
    [onChange]
  )

  return (
    <Autocomplete
      open={open}
      onOpen={() => setOpen(true)}
      onClose={() => setOpen(false)}
      value={selectedOption}
      onChange={handleChange}
      inputValue={inputValue}
      onInputChange={(_, newInput) => setInputValue(newInput)}
      options={displayOptions}
      loading={loading}
      disabled={disabled}
      size={size}
      getOptionLabel={(option) => option.label}
      isOptionEqualToValue={(option, val) => option.id === val.id}
      filterOptions={(x) => x} // Disable client-side filtering - backend handles it
      noOptionsText={error || noResultsText}
      loadingText={loadingText}
      PaperComponent={(props) => (
        <Paper
          {...props}
          sx={{
            bgcolor: 'var(--game-surface-dark)',
            border: '1px solid var(--game-border-medium)',
            '& .MuiAutocomplete-listbox': {
              bgcolor: 'var(--game-surface-dark)',
            },
            '& .MuiAutocomplete-option': {
              '&:hover': {
                bgcolor: 'var(--game-surface-medium)',
              },
              '&[aria-selected="true"]': {
                bgcolor: 'rgba(0, 240, 255, 0.15)',
              },
              '&.Mui-focused': {
                bgcolor: 'var(--game-surface-medium)',
              },
            },
          }}
        />
      )}
      renderInput={(params) => (
        <TextField
          {...params}
          label={label}
          placeholder={placeholder}
          sx={{
            minWidth: compact ? 140 : 160,
            '& .MuiOutlinedInput-root': {
              bgcolor: 'var(--game-surface-dark)',
              '& fieldset': {
                borderColor: 'var(--game-border-subtle)',
              },
              '&:hover fieldset': {
                borderColor: 'var(--game-border-medium)',
              },
              '&.Mui-focused fieldset': {
                borderColor: 'var(--game-primary)',
              },
            },
            '& .MuiInputBase-input': {
              color: 'var(--game-text-primary)',
            },
            '& .MuiInputLabel-root': {
              color: 'var(--game-text-secondary)',
            },
          }}
          InputProps={{
            ...params.InputProps,
            startAdornment: (
              <>
                <InputAdornment position="start">
                  <SearchIcon sx={{ color: 'var(--game-text-muted)', fontSize: 18 }} />
                </InputAdornment>
                {params.InputProps.startAdornment}
              </>
            ),
            endAdornment: (
              <>
                {loading && <CircularProgress color="inherit" size={16} />}
                {params.InputProps.endAdornment}
              </>
            ),
          }}
        />
      )}
      renderOption={(props, option) => (
        <Box
          component="li"
          {...props}
          key={option.id || '__all__'}
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1,
            py: 1,
            px: 1.5,
          }}
        >
          {option.icon && (
            <Box sx={{ color: 'var(--game-primary)', display: 'flex', alignItems: 'center' }}>
              {option.icon}
            </Box>
          )}
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography
              variant="body2"
              sx={{
                color: option.id === '' ? 'var(--game-text-muted)' : 'var(--game-text-primary)',
                fontWeight: option.id === '' ? 400 : 500,
              }}
            >
              {option.label}
            </Typography>
            {option.secondary && (
              <Typography
                variant="caption"
                sx={{ color: 'var(--game-text-muted)', display: 'block' }}
              >
                {option.secondary}
              </Typography>
            )}
          </Box>
        </Box>
      )}
      sx={{
        '& .MuiAutocomplete-popupIndicator': {
          color: 'var(--game-text-muted)',
        },
        '& .MuiAutocomplete-clearIndicator': {
          color: 'var(--game-text-muted)',
        },
      }}
    />
  )
}

export default AsyncSearchAutocomplete
