import React from 'react'
import type { SxProps, Theme } from '@mui/material'
import { GameCard, type GameCardProps } from '../../game'
import { DISCOVERY_CARD_TOKENS } from '../cardThemeTokens'
import {
  discoveryCatalogTileContentStretchSx,
  GAME_CARD_CONTENT_SELECTOR,
} from './discoveryCatalogTile'

export interface DiscoveryCardShellProps extends GameCardProps {
  /** Glow color used for hover lift shadow (e.g. from getCardConfig) */
  hoverGlow: string
  /** Slightly rounder corners on xs when true */
  isMobile?: boolean
}

/**
 * Opinionated `GameCard` wrapper for discovery: column flex, full height,
 * shared hover motion + transition token.
 */
export function DiscoveryCardShell({
  hoverGlow,
  isMobile = false,
  interactive = true,
  sx,
  children,
  ...gameCardProps
}: DiscoveryCardShellProps) {
  const hoverSx = interactive
    ? {
        '&:hover': {
          transform: 'translateY(-4px)',
          boxShadow: `0 0 20px ${hoverGlow}`,
        },
      }
    : {}

  const mergedSx: SxProps<Theme> = [
    {
      height: '100%',
      display: 'flex',
      flexDirection: 'column',
      ...(interactive ? { cursor: 'pointer' as const } : {}),
      overflow: 'hidden',
      borderRadius: isMobile ? 3 : 2,
      transition: DISCOVERY_CARD_TOKENS.transitionNormal,
      [GAME_CARD_CONTENT_SELECTOR]: discoveryCatalogTileContentStretchSx,
      ...hoverSx,
    },
    ...(Array.isArray(sx) ? sx : sx != null ? [sx] : []),
  ]

  return (
    <GameCard interactive={interactive} sx={mergedSx} {...gameCardProps}>
      {children}
    </GameCard>
  )
}
