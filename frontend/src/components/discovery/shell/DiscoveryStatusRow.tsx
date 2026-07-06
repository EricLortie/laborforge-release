import React from 'react'
import { Box, Typography, type SxProps, type Theme } from '@mui/material'
import { GameTooltip } from '../../game'
import type { DiscoveryStatusTone } from './types'

const TONE_COLOR: Record<DiscoveryStatusTone, string> = {
  success: 'color-mix(in srgb, var(--game-success) 88%, var(--game-text-primary) 12%)',
  warning: 'var(--game-warning)',
  danger: 'var(--game-danger)',
  muted: 'var(--game-text-muted)',
}

export interface DiscoveryStatusRowProps {
  /** Single-line status label */
  label: string
  tone?: DiscoveryStatusTone
  /** Fixed row height for grid alignment */
  minHeight?: number
  /** Optional native tooltip (e.g. health_reason) */
  tooltip?: string
  sx?: SxProps<Theme>
}

/**
 * Single-line discovery status strip (no panel chrome).
 * Uses game CSS variables so ecosystem / admin theme overrides apply.
 */
export function DiscoveryStatusRow({
  label,
  tone = 'muted',
  minHeight = 32,
  tooltip,
  sx,
}: DiscoveryStatusRowProps) {
  const text = (
    <Typography
      variant="caption"
      sx={{
        color: TONE_COLOR[tone],
        fontWeight: 600,
        fontSize: '0.7rem',
      }}
    >
      {label}
    </Typography>
  )

  return (
    <Box
      sx={{
        px: 2,
        py: 0.75,
        minHeight,
        display: 'flex',
        alignItems: 'center',
        ...sx,
      }}
    >
      {tooltip ? (
        <GameTooltip title={tooltip} arrow placement="top">
          <Box component="span" sx={{ display: 'inline-flex', alignItems: 'center' }}>
            {text}
          </Box>
        </GameTooltip>
      ) : (
        text
      )}
    </Box>
  )
}
