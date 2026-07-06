import React from 'react'
import TableIcon from '@mui/icons-material/TableRows'
import FeedIcon from '@mui/icons-material/ViewStream'
import { Box } from '@mui/material'
import { GameChip, GameTooltip } from '../../../game'
import type { ActivityViewMode } from '../hooks/useActivityViewMode'
/**
 * ActivityViewToggle Component
 *
 * Segmented control for switching between Feed and Table view modes.
 */

export interface ActivityViewToggleProps {
  viewMode: ActivityViewMode
  onViewModeChange: (mode: ActivityViewMode) => void
}

const ACTIVE_COLOR = 'var(--game-primary)'

function toggleChipSx(active: boolean) {
  const activeBg = `color-mix(in srgb, ${ACTIVE_COLOR} 18%, transparent)`
  const activeHoverBg = `color-mix(in srgb, ${ACTIVE_COLOR} 28%, transparent)`
  const activeGlow = `color-mix(in srgb, ${ACTIVE_COLOR} 40%, transparent)`

  return {
    cursor: 'pointer',
    transition: [
      'background-color var(--game-transition-fast) ease',
      'border-color var(--game-transition-fast) ease',
      'box-shadow var(--game-transition-fast) ease',
      'color var(--game-transition-fast) ease',
    ].join(', '),
    ...(active
      ? {
          bgcolor: activeBg,
          color: ACTIVE_COLOR,
          borderColor: ACTIVE_COLOR,
          boxShadow: `0 0 8px ${activeGlow}`,
          '& .MuiChip-icon': { color: ACTIVE_COLOR },
          '&:hover': { bgcolor: activeHoverBg },
        }
      : {
          bgcolor: 'var(--game-surface-medium)',
          color: 'var(--game-text-secondary)',
          borderColor: 'var(--game-border-subtle)',
          '& .MuiChip-icon': { color: 'var(--game-text-muted)' },
          '&:hover': {
            bgcolor: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
          },
        }),
  }
}

export function ActivityViewToggle({
  viewMode,
  onViewModeChange,
}: ActivityViewToggleProps) {
  return (
    <Box
      role="group"
      aria-label="Activity view mode"
      sx={{
        display: 'flex',
        gap: 0.75,
        bgcolor: 'var(--game-surface-dark)',
        border: '1px solid var(--game-border-subtle)',
        borderRadius: 1,
        p: 0.5,
      }}
    >
      <GameTooltip title="Feed View">
        <GameChip
          size="small"
          icon={<FeedIcon sx={{ fontSize: 18 }} />}
          label="Feed"
          onClick={() => onViewModeChange('feed')}
          aria-pressed={viewMode === 'feed'}
          aria-label="Feed view"
          sx={{
            ...toggleChipSx(viewMode === 'feed'),
            '& .MuiChip-label': { display: 'none' },
          }}
        />
      </GameTooltip>
      <GameTooltip title="Table View">
        <GameChip
          size="small"
          icon={<TableIcon sx={{ fontSize: 18 }} />}
          label="Table"
          onClick={() => onViewModeChange('table')}
          aria-pressed={viewMode === 'table'}
          aria-label="Table view"
          sx={{
            ...toggleChipSx(viewMode === 'table'),
            '& .MuiChip-label': { display: 'none' },
          }}
        />
      </GameTooltip>
    </Box>
  )
}

export default ActivityViewToggle
