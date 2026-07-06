import React from 'react'
import { Box, Typography } from '@mui/material'

export type DiscoveryCardEyebrowVariant = 'caption' | 'overline' | 'scope'

export interface DiscoveryCardEyebrowProps {
  label: string
  icon?: React.ReactNode
  variant?: DiscoveryCardEyebrowVariant
}

const VARIANT_SX = {
  caption: {
    fontWeight: 600,
    color: 'var(--game-text-muted)',
    fontSize: '0.72rem',
    letterSpacing: '0.06em',
  },
  overline: {
    fontWeight: 600,
    lineHeight: 1,
    color: 'var(--game-text-muted)',
    letterSpacing: '0.08em',
    fontSize: '0.6rem',
  },
  scope: {
    fontWeight: 600,
    color: 'var(--game-text-muted)',
    fontSize: '0.72rem',
    letterSpacing: '0.06em',
  },
} as const

/**
 * Single-line context above the card title (ecosystem name, scope, category context).
 */
export function DiscoveryCardEyebrow({
  label,
  icon,
  variant = 'caption',
}: DiscoveryCardEyebrowProps) {
  const typoVariant = variant === 'overline' ? 'overline' : 'caption'
  return (
    <Box
      sx={{
        px: 2,
        pt: variant === 'overline' ? 0 : 1.5,
        pb: variant === 'overline' ? 0.5 : 0,
        display: 'flex',
        alignItems: 'center',
        gap: 0.5,
      }}
    >
      {icon}
      <Typography variant={typoVariant} sx={VARIANT_SX[variant]}>
        {label}
      </Typography>
    </Box>
  )
}
