import React from 'react'
import { Box, type BoxProps, type SxProps, type Theme } from '@mui/material'
import { DISCOVERY_CARD_TOKENS, ECOSYSTEM_CARD_TOKENS } from '../cardThemeTokens'

export type DiscoveryInsetPreset = 'surfaceMetrics' | 'primaryAgent'

const PRESET_SX: Record<DiscoveryInsetPreset, SxProps<Theme>> = {
  surfaceMetrics: {
    p: 1.25,
    mb: 1.25,
    borderRadius: 1.5,
    bgcolor: DISCOVERY_CARD_TOKENS.panelBg,
    border: `1px solid ${DISCOVERY_CARD_TOKENS.panelBorder}`,
  },
  primaryAgent: {
    p: 2,
    mt: 1,
    bgcolor: ECOSYSTEM_CARD_TOKENS.primaryAgentPanelBg,
    borderRadius: 2,
    border: `1px solid ${DISCOVERY_CARD_TOKENS.panelBorder}`,
  },
}

export interface DiscoveryInsetPanelProps extends BoxProps {
  preset: DiscoveryInsetPreset
}

/**
 * Bordered inset surfaces for discovery cards (metrics vs primary-agent blocks).
 * Styling comes from shared discovery / ecosystem tokens only.
 */
export function DiscoveryInsetPanel({ preset, sx, ...rest }: DiscoveryInsetPanelProps) {
  return <Box sx={[PRESET_SX[preset], ...(sx != null ? (Array.isArray(sx) ? sx : [sx]) : [])]} {...rest} />
}
