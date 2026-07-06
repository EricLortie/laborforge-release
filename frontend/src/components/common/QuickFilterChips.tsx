import React from 'react'
import ClearIcon from '@mui/icons-material/Clear'
import {
  Box,
  SxProps,
  Theme,
  Typography
} from '@mui/material'
import type { QuickFilterPreset } from './discoveryConstants'
import { GameChip, GameTooltip } from '../game'
/**
 * QuickFilterChips
 *
 * Quick filter toggle chips for discovery pages.
 * Provides fast access to common filter presets with visual feedback.
 *
 * Features:
 * - Toggle chips for quick filtering
 * - Multi-select support
 * - Active state indication with glow effect
 * - Keyboard navigation
 * - Clear all option
 * - Animated transitions
 */

// =============================================================================
// TYPES
// =============================================================================

export interface QuickFilterChipsProps {
  /** Available filter presets */
  filters: QuickFilterPreset[]
  /** Currently active filter keys */
  activeFilters: string[]
  /** Callback when filter is toggled */
  onToggle: (key: string) => void
  /** Callback to clear all filters */
  onClearAll?: () => void
  /** Allow multiple filters at once */
  multiSelect?: boolean
  /** Label text */
  label?: string
  /** Show clear all button */
  showClearAll?: boolean
  /** Size variant */
  size?: 'small' | 'medium'
  /** Additional styling */
  sx?: SxProps<Theme>
}

// =============================================================================
// COMPONENT
// =============================================================================

export function QuickFilterChips({
  filters,
  activeFilters,
  onToggle,
  onClearAll,
  multiSelect = true,
  label,
  showClearAll = true,
  size = 'small',
  sx,
}: QuickFilterChipsProps) {
  const hasActiveFilters = activeFilters.length > 0

  const handleChipClick = (key: string) => {
    onToggle(key)
  }

  const handleClearAll = () => {
    if (onClearAll) {
      onClearAll()
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent, key: string) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      handleChipClick(key)
    }
  }

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 1,
        flexWrap: 'wrap',
        ...sx,
      }}
      role="group"
      aria-label={label || 'Quick filters'}
    >
      {/* Label */}
      {label && (
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            fontWeight: 500,
            mr: 0.5,
          }}
        >
          {label}:
        </Typography>
      )}

      {/* Filter Chips */}
      {filters.map((filter) => {
        const isActive = activeFilters.includes(filter.key)

        return (
          <GameTooltip
            key={filter.key}
            title={filter.description || filter.label}
            arrow
            enterDelay={500}
          >
            <GameChip
              label={filter.label}
              size={size}
              onClick={() => handleChipClick(filter.key)}
              onKeyDown={(e) => handleKeyDown(e, filter.key)}
              tabIndex={0}
              aria-pressed={isActive}
              sx={{
                cursor: 'pointer',
                transition: 'all 0.2s ease-in-out',
                ...(isActive
                  ? {
                      bgcolor: 'rgba(0, 240, 255, 0.2)',
                      color: 'var(--game-primary)',
                      borderColor: 'var(--game-primary)',
                      boxShadow: '0 0 8px var(--game-primary-glow)',
                      '&:hover': {
                        bgcolor: 'rgba(0, 240, 255, 0.3)',
                      },
                    }
                  : {
                      bgcolor: 'var(--game-surface-medium)',
                      color: 'var(--game-text-secondary)',
                      borderColor: 'var(--game-border-subtle)',
                      '&:hover': {
                        bgcolor: 'var(--game-surface-dark)',
                        color: 'var(--game-text-primary)',
                        borderColor: 'var(--game-border-medium)',
                      },
                    }),
                '&:focus-visible': {
                  outline: '2px solid var(--game-primary)',
                  outlineOffset: 2,
                },
              }}
              variant="outlined"
            />
          </GameTooltip>
        )
      })}

      {/* Clear All Button */}
      {showClearAll && hasActiveFilters && onClearAll && (
        <GameChip
          label="Clear"
          size={size}
          onClick={handleClearAll}
          onDelete={handleClearAll}
          deleteIcon={<ClearIcon sx={{ fontSize: 16 }} />}
          sx={{
            bgcolor: 'transparent',
            color: 'var(--game-text-muted)',
            borderColor: 'transparent',
            '&:hover': {
              bgcolor: 'rgba(255, 255, 255, 0.05)',
              color: 'var(--game-text-secondary)',
            },
            '& .MuiChip-deleteIcon': {
              color: 'inherit',
            },
          }}
          variant="outlined"
        />
      )}
    </Box>
  )
}

// =============================================================================
// SIMPLE VARIANT - For basic on/off toggles
// =============================================================================

export interface FilterToggleProps {
  /** Filter key */
  filterKey: string
  /** Display label */
  label: string
  /** Description for tooltip */
  description?: string
  /** Icon element */
  icon?: React.ReactNode
  /** Is filter active */
  active: boolean
  /** Toggle callback */
  onToggle: () => void
  /** Size variant */
  size?: 'small' | 'medium'
}

/**
 * FilterToggle - Single filter toggle chip
 */
export function FilterToggle({
  filterKey,
  label,
  description,
  icon,
  active,
  onToggle,
  size = 'small',
}: FilterToggleProps) {
  const content = (
    <GameChip
      label={label}
      icon={icon ? <>{icon}</> : undefined}
      size={size}
      onClick={onToggle}
      aria-pressed={active}
      sx={{
        cursor: 'pointer',
        transition: 'all 0.2s ease-in-out',
        ...(active
          ? {
              bgcolor: 'rgba(0, 240, 255, 0.2)',
              color: 'var(--game-primary)',
              borderColor: 'var(--game-primary)',
              boxShadow: '0 0 8px var(--game-primary-glow)',
              '& .MuiChip-icon': {
                color: 'var(--game-primary)',
              },
            }
          : {
              bgcolor: 'var(--game-surface-medium)',
              color: 'var(--game-text-secondary)',
              borderColor: 'var(--game-border-subtle)',
              '& .MuiChip-icon': {
                color: 'var(--game-text-muted)',
              },
            }),
        '&:hover': {
          bgcolor: active ? 'rgba(0, 240, 255, 0.3)' : 'var(--game-surface-dark)',
        },
        '&:focus-visible': {
          outline: '2px solid var(--game-primary)',
          outlineOffset: 2,
        },
      }}
      variant="outlined"
    />
  )

  if (description) {
    return (
      <GameTooltip title={description} arrow>
        {content}
      </GameTooltip>
    )
  }

  return content
}

export default QuickFilterChips
