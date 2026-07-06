import React from 'react'
import { Box } from '@mui/material'
import { GameButton } from '../../game'
import { discoveryCardStickyFooterSx } from './discoveryCatalogTile'

export interface DiscoveryCardActionStripProps {
  label: string
  onClick?: (e: React.MouseEvent) => void
  variant?: 'primary' | 'secondary'
  startIcon?: React.ReactNode
  agentId?: string
  agentAction?: string
  fullWidth?: boolean
}

/**
 * Single full-width CTA pinned to the card bottom (Read, View Room, etc.).
 */
export function DiscoveryCardActionStrip({
  label,
  onClick,
  variant = 'primary',
  startIcon,
  agentId,
  agentAction,
  fullWidth = true,
}: DiscoveryCardActionStripProps) {
  return (
    <Box sx={{ px: 2, pb: 2, pt: 0.5, ...discoveryCardStickyFooterSx }}>
      <GameButton
        variant={variant}
        size="sm"
        fullWidth={fullWidth}
        startIcon={startIcon}
        onClick={onClick}
        agentId={agentId}
        agentAction={agentAction}
      >
        {label}
      </GameButton>
    </Box>
  )
}
