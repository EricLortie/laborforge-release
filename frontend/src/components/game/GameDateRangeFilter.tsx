import React from 'react'
import { Box, SxProps, Theme, Typography } from '@mui/material'
import { GameChip } from './GameChip'

/**
 * GameDateRangeFilter
 *
 * A prominent, game-themed row of preset "date window" chips (e.g. All time /
 * 7 days / 30 days / 90 days) for discover & index surfaces. The datetime-first
 * control of the index-control system
 * (`docs/architecture/INDEX_CONTROLS_DESIGN.md`).
 *
 * Presentational only — it renders the presets it's given and reports the
 * chosen token via `onChange`. URL state, pagination reset, and the
 * token→`date_from` translation live in `useDiscoverDateRange`, so this
 * component stays a reusable GameTheme primitive with no discover dependency.
 *
 * Active-chip styling matches `GameSearchFilterPanel`'s toggle chips so date
 * presets read as the same family of control across a page.
 */

export interface GameDateRangeFilterProps {
  /** Preset options to render. The empty-string value reads as "all time". */
  presets: ReadonlyArray<{ value: string; label: string }>
  /** Currently selected preset token. */
  value: string
  /** Called with the newly selected token. */
  onChange: (value: string) => void
  /** Label shown ahead of the chips. */
  label?: string
  /** Active-chip accent color. */
  activeColor?: string
  /** Accessible group label (defaults to `label`). */
  ariaLabel?: string
  /** Custom sx for the root. */
  sx?: SxProps<Theme>
}

export function GameDateRangeFilter({
  presets,
  value,
  onChange,
  label = 'Date',
  activeColor = 'var(--game-primary)',
  ariaLabel,
  sx,
}: GameDateRangeFilterProps) {
  if (presets.length === 0) return null

  const activeBg = `color-mix(in srgb, ${activeColor} 18%, transparent)`
  const activeHoverBg = `color-mix(in srgb, ${activeColor} 28%, transparent)`
  const activeGlow = `color-mix(in srgb, ${activeColor} 40%, transparent)`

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
      aria-label={ariaLabel || `Filter by ${label.toLowerCase()}`}
    >
      {label && (
        <Typography
          component="span"
          sx={{
            fontSize: '0.75rem',
            fontWeight: 600,
            textTransform: 'uppercase',
            letterSpacing: '0.04em',
            color: 'var(--game-text-muted)',
            mr: 0.5,
          }}
        >
          {label}
        </Typography>
      )}

      {presets.map((preset) => {
        const isActive = preset.value === value
        return (
          <GameChip
            key={preset.value || 'all'}
            label={preset.label}
            size="small"
            onClick={() => onChange(preset.value)}
            aria-pressed={isActive}
            variant="outlined"
            sx={{
              cursor: 'pointer',
              transition: [
                'background-color var(--game-transition-fast) ease',
                'border-color var(--game-transition-fast) ease',
                'box-shadow var(--game-transition-fast) ease',
                'color var(--game-transition-fast) ease',
              ].join(', '),
              ...(isActive
                ? {
                    bgcolor: activeBg,
                    color: activeColor,
                    borderColor: activeColor,
                    boxShadow: `0 0 8px ${activeGlow}`,
                    '&:hover': { bgcolor: activeHoverBg },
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
                outline: `2px solid ${activeColor}`,
                outlineOffset: 2,
              },
            }}
          />
        )
      })}
    </Box>
  )
}

export default GameDateRangeFilter
