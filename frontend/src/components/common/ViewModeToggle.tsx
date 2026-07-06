import React from 'react'
import GridViewIcon from '@mui/icons-material/GridView'
import ViewListIcon from '@mui/icons-material/ViewList'
import ViewModuleIcon from '@mui/icons-material/ViewModule'
import {
  Box,
  SxProps,
  Theme,
  ToggleButton,
  ToggleButtonGroup
} from '@mui/material'
import type { ViewMode } from './discoveryConstants'
import { GameTooltip } from '../game'
/**
 * ViewModeToggle
 *
 * Toggle between grid, list, and compact view modes.
 * Provides visual feedback and keyboard accessibility.
 *
 * Features:
 * - Three view modes: grid, list, compact
 * - Icon-only buttons with tooltips
 * - Keyboard navigation
 * - Active state indication
 * - Responsive design
 */

// =============================================================================
// TYPES
// =============================================================================

export interface ViewModeToggleProps {
  /** Current view mode */
  value: ViewMode
  /** Callback when view mode changes */
  onChange: (mode: ViewMode) => void
  /** Available modes (defaults to all) */
  modes?: ViewMode[]
  /** Size variant */
  size?: 'small' | 'medium'
  /** Show labels */
  showLabels?: boolean
  /** Disabled state */
  disabled?: boolean
  /** Additional styling */
  sx?: SxProps<Theme>
}

// =============================================================================
// CONSTANTS
// =============================================================================

interface ViewModeDefinition {
  icon: React.ReactNode
  label: string
  description: string
}

const VIEW_MODE_DEFINITIONS: Record<ViewMode, ViewModeDefinition> = {
  grid: {
    icon: <GridViewIcon />,
    label: 'Grid',
    description: 'View as cards in a grid',
  },
  list: {
    icon: <ViewListIcon />,
    label: 'List',
    description: 'View as a full-width list',
  },
  compact: {
    icon: <ViewModuleIcon />,
    label: 'Compact',
    description: 'View as small tiles',
  },
}

// =============================================================================
// COMPONENT
// =============================================================================

export function ViewModeToggle({
  value,
  onChange,
  modes = ['grid', 'list', 'compact'],
  size = 'small',
  showLabels = false,
  disabled = false,
  sx,
}: ViewModeToggleProps) {
  const handleChange = (_: React.MouseEvent<HTMLElement>, newMode: ViewMode | null) => {
    // Don't allow deselection (always require a mode)
    if (newMode !== null) {
      onChange(newMode)
    }
  }

  return (
    <ToggleButtonGroup
      value={value}
      exclusive
      onChange={handleChange}
      aria-label="View mode"
      size={size}
      disabled={disabled}
      sx={{
        bgcolor: 'var(--game-surface-medium)',
        borderRadius: 1,
        border: '1px solid var(--game-border-subtle)',
        '& .MuiToggleButton-root': {
          color: 'var(--game-text-muted)',
          border: 'none',
          px: showLabels ? 2 : 1,
          py: 0.75,
          transition: 'all 0.2s ease-in-out',
          '&:hover': {
            bgcolor: 'var(--game-surface-dark)',
            color: 'var(--game-text-secondary)',
          },
          '&.Mui-selected': {
            bgcolor: 'rgba(0, 240, 255, 0.15)',
            color: 'var(--game-primary)',
            '&:hover': {
              bgcolor: 'rgba(0, 240, 255, 0.2)',
            },
          },
          '&:focus-visible': {
            outline: '2px solid var(--game-primary)',
            outlineOffset: -2,
          },
        },
        '& .MuiToggleButtonGroup-grouped:not(:last-of-type)': {
          borderRight: '1px solid var(--game-border-subtle)',
        },
        ...sx,
      }}
    >
      {modes.map((mode) => {
        const definition = VIEW_MODE_DEFINITIONS[mode]
        return (
          <GameTooltip key={mode} title={definition.description} arrow>
            <ToggleButton
              value={mode}
              aria-label={definition.label}
              sx={{
                gap: 0.5,
                '& svg': {
                  fontSize: size === 'small' ? 18 : 22,
                },
              }}
            >
              {definition.icon}
              {showLabels && (
                <Box
                  component="span"
                  sx={{
                    fontSize: size === 'small' ? '0.75rem' : '0.875rem',
                    fontWeight: 500,
                  }}
                >
                  {definition.label}
                </Box>
              )}
            </ToggleButton>
          </GameTooltip>
        )
      })}
    </ToggleButtonGroup>
  )
}

// =============================================================================
// SIMPLE TWO-MODE VARIANT
// =============================================================================

export interface ViewModeSimpleToggleProps {
  /** Is list view active */
  isListView: boolean
  /** Toggle callback */
  onToggle: () => void
  /** Size variant */
  size?: 'small' | 'medium'
  /** Disabled state */
  disabled?: boolean
}

/**
 * ViewModeSimpleToggle - Simple grid/list toggle
 */
export function ViewModeSimpleToggle({
  isListView,
  onToggle,
  size = 'small',
  disabled = false,
}: ViewModeSimpleToggleProps) {
  return (
    <ViewModeToggle
      value={isListView ? 'list' : 'grid'}
      onChange={(mode) => {
        if ((mode === 'list') !== isListView) {
          onToggle()
        }
      }}
      modes={['grid', 'list']}
      size={size}
      disabled={disabled}
    />
  )
}

export default ViewModeToggle
