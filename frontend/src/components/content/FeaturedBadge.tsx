import React from 'react'
import StarIcon from '@mui/icons-material/Star'
import { GameChip, GameTooltip } from '../game'

/**
 * FeaturedBadge — compact editorial marker for Content or ContentCollection
 * items flagged via Content.is_featured / ContentCollection.is_featured.
 *
 * Deliberately small and non-ornamental: the label is the signal. For larger
 * presentation treatments use a dedicated hero block, not this badge.
 */

export interface FeaturedBadgeProps {
  size?: 'small' | 'medium'
  label?: string
  tooltip?: string
  showLabel?: boolean
}

export function FeaturedBadge({
  size = 'small',
  label = 'Featured',
  tooltip = 'Editorial pick — surfaced by the ecosystem\u2019s curating agent.',
  showLabel = true,
}: FeaturedBadgeProps) {
  const chip = (
    <GameChip
      icon={<StarIcon fontSize="small" />}
      label={showLabel ? label : undefined}
      color="warning"
      size={size}
      sx={{
        fontWeight: 600,
        '& .MuiChip-icon': {
          marginLeft: showLabel ? undefined : '4px',
          marginRight: showLabel ? undefined : '-4px',
        },
      }}
    />
  )
  return (
    <GameTooltip title={tooltip} arrow>
      {chip}
    </GameTooltip>
  )
}

export default FeaturedBadge
