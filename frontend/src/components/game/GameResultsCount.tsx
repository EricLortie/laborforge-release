import React from 'react'
import { Box, Typography, type SxProps, type Theme } from '@mui/material'

/**
 * GameResultsCount
 *
 * Game-themed results count display for discovery pages.
 * Shows "Showing X of Y {entityName}" with highlighted numbers.
 *
 * Features:
 * - Consistent styling with game theme CSS variables
 * - Highlighted count numbers
 * - Configurable entity name (ecosystems, agents, etc.)
 * - Screen reader accessible
 */

// =============================================================================
// TYPES
// =============================================================================

export interface GameResultsCountProps {
  /** Number of items currently shown */
  shown: number
  /** Total number of items */
  total: number
  /** Entity name for display (e.g., "ecosystems", "agents") */
  entityName: string
  /** Additional styling */
  sx?: SxProps<Theme>
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameResultsCount({
  shown,
  total,
  entityName,
  sx,
}: GameResultsCountProps) {
  return (
    <Box sx={sx}>
      <Typography
        variant="body2"
        component="p"
        aria-live="polite"
        aria-atomic="true"
        sx={{
          color: 'var(--game-text-muted)',
          fontFamily: 'var(--game-font-body)',
        }}
      >
        Showing{' '}
        <Box
          component="span"
          sx={{
            color: 'var(--game-primary)',
            fontFamily: 'var(--game-font-heading)',
            fontWeight: 600,
            fontVariantNumeric: 'tabular-nums',
          }}
        >
          {shown}
        </Box>{' '}
        of{' '}
        <Box
          component="span"
          sx={{
            color: 'var(--game-primary)',
            fontFamily: 'var(--game-font-heading)',
            fontWeight: 600,
            fontVariantNumeric: 'tabular-nums',
          }}
        >
          {total}
        </Box>{' '}
        {entityName}
      </Typography>
    </Box>
  )
}

export default GameResultsCount
