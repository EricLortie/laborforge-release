import React from 'react'
import { Box } from '@mui/material'
import { GameChip } from '../../game'
import { TAG_CHIP_STYLES } from '../../common'

export interface DiscoveryCardTagRowProps {
  tags: string[]
  maxVisible?: number
  sx?: object
}

/**
 * Tag chips with +N overflow cap (default 3 visible).
 */
export function DiscoveryCardTagRow({ tags, maxVisible = 3, sx }: DiscoveryCardTagRowProps) {
  if (!tags.length) return null
  const visible = tags.slice(0, maxVisible)
  const overflow = tags.length - maxVisible
  return (
    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, ...sx }}>
      {visible.map((tag) => (
        <GameChip key={tag} label={tag} size="small" sx={TAG_CHIP_STYLES.default} />
      ))}
      {overflow > 0 && (
        <GameChip label={`+${overflow}`} size="small" sx={TAG_CHIP_STYLES.default} />
      )}
    </Box>
  )
}
