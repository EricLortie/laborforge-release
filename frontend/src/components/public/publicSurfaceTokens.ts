/**
 * Tokens for public (non-tenant-workspace) surfaces outside the discover catalogue template.
 * Keeps dense / dashboard-style game cards aligned for future customize / theme hooks.
 */

import type { SxProps, Theme } from '@mui/material'

/** Dense status / metrics blocks: ~theme.spacing(2) via GameCard `sm`. */
export const PUBLIC_STATUS_DENSE_GAME_CARD_SIZE = 'sm' as const

/** Small KPI tiles (signal row): slightly tighter than default `sm` card padding. */
export const publicStatusSignalCardInnerSx: SxProps<Theme> = {
  p: 1.5,
}
