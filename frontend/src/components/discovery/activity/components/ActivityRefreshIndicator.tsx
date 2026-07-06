import React from 'react'
import RefreshIcon from '@mui/icons-material/Refresh'
import { Box, Typography } from '@mui/material'
import { formatDistanceToNow } from 'date-fns'
import { GameButton, GameTooltip } from '../../../game'
/**
 * ActivityRefreshIndicator Component
 *
 * Shows last updated time and provides a refresh button.
 */

export interface ActivityRefreshIndicatorProps {
  lastUpdated?: Date
  isRefreshing: boolean
  onRefresh: () => void
}

export function ActivityRefreshIndicator({
  lastUpdated,
  isRefreshing,
  onRefresh,
}: ActivityRefreshIndicatorProps) {
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 1,
      }}
    >
      {lastUpdated && (
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            fontSize: '0.7rem',
          }}
        >
          Updated {formatDistanceToNow(lastUpdated, { addSuffix: true })}
        </Typography>
      )}
      <GameTooltip title={isRefreshing ? 'Refreshing...' : 'Refresh'}>
        <span>
          <GameButton
            variant="ghost"
            size="sm"
            loading={isRefreshing}
            disabled={isRefreshing}
            onClick={onRefresh}
            aria-label="Refresh activity"
            sx={{
              minWidth: 36,
              px: 0.75,
              color: 'var(--game-text-muted)',
              '&:hover': { color: 'var(--game-primary)' },
            }}
          >
            <RefreshIcon sx={{ fontSize: 18 }} />
          </GameButton>
        </span>
      </GameTooltip>
    </Box>
  )
}

export default ActivityRefreshIndicator
