import React from 'react'
import { Typography } from '@mui/material'

export interface DiscoveryCardDescriptionProps {
  text: string
  lineClamp?: number
  title?: string
  emptyFallback?: string
}

/**
 * Standard clamped description block for catalogue cards.
 */
export function DiscoveryCardDescription({
  text,
  lineClamp = 3,
  title,
  emptyFallback = 'No description available',
}: DiscoveryCardDescriptionProps) {
  const display = text?.trim() || emptyFallback
  return (
    <Typography
      variant="body2"
      title={title ?? (text?.trim() || undefined)}
      sx={{
        color: 'var(--game-text-secondary)',
        fontFamily: 'var(--game-font-body)',
        lineHeight: 1.55,
        fontSize: '0.85rem',
        overflow: 'hidden',
        textOverflow: 'ellipsis',
        display: '-webkit-box',
        WebkitLineClamp: lineClamp,
        WebkitBoxOrient: 'vertical',
      }}
    >
      {display}
    </Typography>
  )
}
