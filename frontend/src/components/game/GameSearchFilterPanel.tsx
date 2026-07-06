import React from 'react'
import {
  Box,
  Grid,
  SxProps,
  Theme
} from '@mui/material'
import { GameCard } from './GameCard'
import { GameSelect, GameSelectOption } from './GameSelect'
import { GameTextField } from './GameTextField'
import { GameChip, GameTooltip } from '.'
/**
 * GameSearchFilterPanel Component
 *
 * A game-themed search and filter panel that combines GameTextField and GameSelect
 * in a responsive grid layout with GameCard wrapper.
 *
 * This is the game-styled equivalent of SearchFilterPanel for pages using the game UI theme.
 *
 * Features:
 * - Search text field
 * - Dropdown filter selects
 * - Toggle chips for quick filters (e.g., "My Content", "Featured")
 */

// =============================================================================
// TYPES
// =============================================================================

/**
 * Filter configuration for the panel
 */
export interface GameFilterConfig {
  /** Unique key for the filter */
  key: string
  /** Label shown in the dropdown */
  label: string
  /** Current value */
  value: string
  /** Available options */
  options: GameSelectOption[]
  /** Change handler */
  onChange: (value: string) => void
  /** Grid column width (xs: 12, sm: 6, md: varies) */
  width?: { xs?: number; sm?: number; md?: number }
}

/**
 * Toggle configuration for quick filter chips
 */
export interface GameToggleConfig {
  /** Unique key for the toggle */
  key: string
  /** Label shown on the chip */
  label: string
  /** Description for tooltip */
  description?: string
  /** Icon to show on the chip */
  icon?: React.ReactNode
  /** Whether the toggle is active */
  active: boolean
  /** Toggle handler */
  onToggle: () => void
  /** Only show when user is authenticated */
  requiresAuth?: boolean
  /** Custom active color */
  activeColor?: string
}

/**
 * GameSearchFilterPanel props
 */
export interface GameSearchFilterPanelProps {
  /** Search field placeholder */
  searchPlaceholder?: string
  /** Current search value */
  searchValue?: string
  /** Search change handler */
  onSearchChange?: (value: string) => void
  /** Whether to show the search field */
  showSearch?: boolean
  /** Filter configurations */
  filters?: GameFilterConfig[]
  /** Toggle chip configurations */
  toggles?: GameToggleConfig[]
  /** Whether to wrap in GameCard */
  wrapped?: boolean
  /** Card padding size */
  cardSize?: 'sm' | 'md' | 'lg'
  /** Custom glow color */
  glowColor?: string
  /** Custom sx for the root */
  sx?: SxProps<Theme>
  /** Aria label for the search field */
  searchAriaLabel?: string
  /** Show corner accents on card */
  cornerAccents?: boolean
  /** Whether user is authenticated (for showing auth-required toggles) */
  isAuthenticated?: boolean
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameSearchFilterPanel({
  searchPlaceholder = 'Search...',
  searchValue = '',
  onSearchChange,
  showSearch = true,
  filters = [],
  toggles = [],
  wrapped = true,
  cardSize = 'md',
  glowColor = 'var(--game-primary)',
  sx,
  searchAriaLabel,
  cornerAccents = false,
  isAuthenticated = false,
}: GameSearchFilterPanelProps) {
  const handleSearchChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    onSearchChange?.(event.target.value)
  }

  // Filter toggles based on auth requirement
  const visibleToggles = toggles.filter(
    (toggle) => !toggle.requiresAuth || isAuthenticated
  )

  // Drop filters that offer no real choice — a dropdown whose only entry is an
  // "All X" placeholder (<= 1 option) can never narrow anything, so it's noise.
  const visibleFilters = filters.filter((filter) => (filter.options?.length ?? 0) > 1)
  const hasSearch = showSearch && Boolean(onSearchChange)

  // Render nothing when no usable control remains (e.g. an ecosystem with no
  // categories collapses its lone category filter away) — avoids an empty card.
  if (!hasSearch && visibleFilters.length === 0 && visibleToggles.length === 0) {
    return null
  }

  // Calculate search field width based on number of (usable) filters
  const getSearchWidth = () => {
    if (visibleFilters.length === 0) return { xs: 12 }
    if (visibleFilters.length === 1) return { xs: 12, md: 8 }
    if (visibleFilters.length === 2) return { xs: 12, md: 6 }
    return { xs: 12, md: 4 }
  }

  // Calculate default filter width
  const getDefaultFilterWidth = () => {
    if (!showSearch && visibleFilters.length === 1) return { xs: 12 }
    if (!showSearch && visibleFilters.length === 2) return { xs: 12, sm: 6 }
    if (visibleFilters.length === 1) return { xs: 12, sm: 6, md: 6 }
    if (visibleFilters.length === 2) return { xs: 12, sm: 6, md: 3 }
    return { xs: 12, sm: 6, md: 3 }
  }

  const content = (
    <Box>
      <Grid container spacing={2} alignItems="center">
        {/* Search Field */}
        {showSearch && onSearchChange && (
          <Grid item {...getSearchWidth()}>
            <GameTextField
              fullWidth
              gameVariant="search"
              placeholder={searchPlaceholder}
              value={searchValue}
              onChange={handleSearchChange}
              glowColor={glowColor}
              inputProps={{
                'aria-label': searchAriaLabel || searchPlaceholder.replace('...', ''),
              }}
            />
          </Grid>
        )}

        {/* Filter Dropdowns (single-option filters are dropped above) */}
        {visibleFilters.map((filter) => {
          const width = filter.width || getDefaultFilterWidth()
          return (
            <Grid item key={filter.key} {...width}>
              <GameSelect
                id={`filter-${filter.key}`}
                label={filter.label}
                value={filter.value}
                options={filter.options}
                onChange={filter.onChange}
                glowColor={glowColor}
                ariaLabel={`Filter by ${filter.label}`}
              />
            </Grid>
          )
        })}
      </Grid>

      {/* Toggle Chips */}
      {visibleToggles.length > 0 && (
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1,
            flexWrap: 'wrap',
            mt: 2,
            pt: 2,
            borderTop: '1px solid var(--game-border-subtle)',
          }}
          role="group"
          aria-label="Quick filters"
        >
          {visibleToggles.map((toggle) => {
            const activeColor = toggle.activeColor || 'var(--game-primary)'
            const activeBg = `color-mix(in srgb, ${activeColor} 18%, transparent)`
            const activeHoverBg = `color-mix(in srgb, ${activeColor} 28%, transparent)`
            const activeGlow = `color-mix(in srgb, ${activeColor} 40%, transparent)`

            const chip = (
              <GameChip
                key={toggle.key}
                label={toggle.label}
                icon={toggle.icon ? <>{toggle.icon}</> : undefined}
                size="small"
                onClick={toggle.onToggle}
                aria-pressed={toggle.active}
                sx={{
                  cursor: 'pointer',
                  transition: [
                    'background-color var(--game-transition-fast) ease',
                    'border-color var(--game-transition-fast) ease',
                    'box-shadow var(--game-transition-fast) ease',
                    'color var(--game-transition-fast) ease',
                  ].join(', '),
                  ...(toggle.active
                    ? {
                        bgcolor: activeBg,
                        color: activeColor,
                        borderColor: activeColor,
                        boxShadow: `0 0 8px ${activeGlow}`,
                        '& .MuiChip-icon': {
                          color: activeColor,
                        },
                        '&:hover': {
                          bgcolor: activeHoverBg,
                        },
                      }
                    : {
                        bgcolor: 'var(--game-surface-medium)',
                        color: 'var(--game-text-secondary)',
                        borderColor: 'var(--game-border-subtle)',
                        '& .MuiChip-icon': {
                          color: 'var(--game-text-muted)',
                        },
                        '&:hover': {
                          bgcolor: 'var(--game-surface-dark)',
                          color: 'var(--game-text-primary)',
                          borderColor: 'var(--game-border-medium)',
                        },
                      }),
                  '&:focus-visible': {
                    outline: `2px solid ${activeColor}`,
                    outlineOffset: 2,
                  },
                }}
                variant="outlined"
              />
            )

            if (toggle.description) {
              return (
                <GameTooltip key={toggle.key} title={toggle.description} arrow enterDelay={500}>
                  {chip}
                </GameTooltip>
              )
            }

            return chip
          })}
        </Box>
      )}
    </Box>
  )

  if (wrapped) {
    return (
      <GameCard
        size={cardSize}
        glowColor={glowColor}
        cornerAccents={cornerAccents}
        disableAnimations
        sx={{ mb: 4, ...sx }}
      >
        {content}
      </GameCard>
    )
  }

  return <Box sx={sx}>{content}</Box>
}

export default GameSearchFilterPanel
