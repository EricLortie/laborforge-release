import React from 'react'
import { Box, Typography } from '@mui/material'
import { GameChip } from '../../../game'
import type { TimeGroupKey } from '../utils/timeGrouping'
/**
 * ActivityTimeGroup Component
 *
 * Section header for time-grouped activity items (Today, Yesterday, etc.).
 */

export interface ActivityTimeGroupProps {
  groupKey: TimeGroupKey
  label: string
  count: number
}

export function ActivityTimeGroup({ groupKey, label, count }: ActivityTimeGroupProps) {
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 2,
        py: 1.5,
        px: 0.5,
      }}
      data-time-group={groupKey}
    >
      {/* Left line */}
      <Box
        sx={{
          flex: 1,
          height: '1px',
          background: 'linear-gradient(90deg, transparent, var(--game-border-medium))',
        }}
      />

      {/* Label and count */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        <Typography
          variant="subtitle2"
          sx={{
            color: 'var(--game-text-secondary)',
            fontFamily: 'var(--game-font-heading)',
            fontWeight: 600,
            letterSpacing: '0.05em',
            textTransform: 'uppercase',
            fontSize: '0.75rem',
          }}
        >
          {label}
        </Typography>
        <GameChip
          label={count}
          size="small"
          sx={{
            height: 20,
            minWidth: 28,
            fontSize: '0.7rem',
            fontWeight: 700,
            bgcolor: 'color-mix(in srgb, var(--game-primary) %, transparent)',
            color: 'var(--game-primary)',
            border: '1px solid var(--game-primary-dim)',
            '& .MuiChip-label': {
              px: 0.75,
            },
          }}
        />
      </Box>

      {/* Right line */}
      <Box
        sx={{
          flex: 1,
          height: '1px',
          background: 'linear-gradient(90deg, var(--game-border-medium), transparent)',
        }}
      />
    </Box>
  )
}

export default ActivityTimeGroup
