import React from 'react'
import { Box } from '@mui/material'
import { CardStatsBar, type StatItem } from '../shared'
import { discoveryCardStickyFooterSx } from './discoveryCatalogTile'
import { WORKFLOW_CARD_TOKENS } from '../cardThemeTokens'

export interface DiscoveryCardStatFooterProps {
  items: StatItem[]
  variant?: 'compact' | 'expanded' | 'dense'
  gap?: number
  iconSize?: number
  borderTop?: string
}

/**
 * Stats strip pinned to the card bottom.
 */
export function DiscoveryCardStatFooter({
  items,
  variant = 'compact',
  gap = 2,
  iconSize = 14,
  borderTop = WORKFLOW_CARD_TOKENS.statsBorder,
}: DiscoveryCardStatFooterProps) {
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap,
        py: 1,
        borderTop,
        ...discoveryCardStickyFooterSx,
      }}
    >
      <CardStatsBar items={items} variant={variant} gap={gap} iconSize={iconSize} />
    </Box>
  )
}
