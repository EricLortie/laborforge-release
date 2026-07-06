import React from 'react'
import {
  Box,
  Stack,
  Typography
} from '@mui/material'
import type { ActivityTableParams } from '../../../../types/activity'
import { GameButton, GameDateRangeFilter, GameSelect } from '../../../game'
import {
  DATE_RANGE_PRESETS,
  presetForLowerBound,
  presetLowerBound,
} from '../../shared/dateRangePresets'
/**
 * ActivityFilters Component
 *
 * Filter controls for activity data: a prominent date-window control (preset
 * chips) over category + event-type selects. Time is the primary axis for an
 * activity feed, so the date range leads.
 */



export interface ActivityFiltersProps {
  params: ActivityTableParams
  availableCategories: string[]
  availableTypes: string[]
  hasActiveFilters: boolean
  total: number
  onFilterChange: (
    filter: Partial<
      Pick<ActivityTableParams, 'event_type' | 'category' | 'start_date' | 'end_date'>
    >
  ) => void
  onClearFilters: () => void
}

export function ActivityFilters({
  params,
  availableCategories,
  availableTypes,
  hasActiveFilters,
  total,
  onFilterChange,
  onClearFilters,
}: ActivityFiltersProps) {
  // Activity params are session-local (usePublicActivity uses useState, not the
  // URL), so the active preset can be derived from the applied start_date with
  // no day-boundary drift — start_date never outlives the session. A start_date
  // that matches no preset (a hand-set range) simply highlights nothing.
  const now = new Date()
  const activeRange = presetForLowerBound(params.start_date, now)

  const handleRangeChange = (token: string) => {
    // Preset windows are open-ended ("since N days ago"); clear any end bound.
    onFilterChange({
      start_date: presetLowerBound(token, now),
      end_date: undefined,
    })
  }

  return (
    <Stack spacing={1.5} sx={{ width: '100%' }}>
      {/* Date window — the primary axis for an activity feed. */}
      <GameDateRangeFilter
        label="Range"
        presets={DATE_RANGE_PRESETS}
        value={activeRange}
        onChange={handleRangeChange}
        ariaLabel="Filter activity by time range"
      />

      {/* Dimension filters + results count. */}
      <Stack
        direction={{ xs: 'column', sm: 'row' }}
        spacing={2}
        alignItems={{ xs: 'stretch', sm: 'center' }}
        sx={{ width: '100%' }}
      >
        {/* Category Filter */}
        <GameSelect
          label="Category"
          value={params.category || ''}
          onChange={(value) => onFilterChange({ category: value || undefined })}
          gameSize="sm"
          fullWidth
          formControlProps={{ sx: { minWidth: { xs: '100%', sm: 150 } } }}
          options={[
            { value: '', label: 'All' },
            ...availableCategories.map((cat) => ({
              value: cat,
              label: cat.charAt(0).toUpperCase() + cat.slice(1),
            })),
          ]}
        />

        {/* Event Type Filter */}
        <GameSelect
          label="Event Type"
          value={params.event_type || ''}
          onChange={(value) => onFilterChange({ event_type: value || undefined })}
          gameSize="sm"
          fullWidth
          formControlProps={{ sx: { minWidth: { xs: '100%', sm: 190 } } }}
          options={[
            { value: '', label: 'All' },
            ...availableTypes.map((type) => ({
              value: type,
              label: type.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()),
            })),
          ]}
        />

        {/* Clear Filters Button */}
        {hasActiveFilters && (
          <GameButton variant="ghost" size="sm" onClick={onClearFilters}>
            Clear
          </GameButton>
        )}

        {/* Spacer */}
        <Box sx={{ flex: 1 }} />

        {/* Results count */}
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            fontFamily: 'var(--game-font-heading)',
            textAlign: { xs: 'left', sm: 'right' },
          }}
        >
          {total} event{total !== 1 ? 's' : ''}
        </Typography>
      </Stack>
    </Stack>
  )
}

export default ActivityFilters
