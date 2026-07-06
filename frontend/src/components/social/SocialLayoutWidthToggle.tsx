import React from 'react'
import WideIcon from '@mui/icons-material/ViewDay'
import NarrowIcon from '@mui/icons-material/ViewWeek'
import {
  Box,
  ToggleButton,
  ToggleButtonGroup,
  Typography
} from '@mui/material'
import type { SocialLayoutWidth } from './useSocialLayoutPreference'
import { GameTooltip } from '../game'

export function SocialLayoutWidthToggle({
  value,
  onChange,
  size = 'small',
  label = 'Layout',
}: {
  value: SocialLayoutWidth
  onChange: (next: SocialLayoutWidth) => void
  size?: 'small' | 'medium'
  label?: string
}) {
  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
      <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700 }}>
        {label}
      </Typography>
      <ToggleButtonGroup
        size={size}
        exclusive
        value={value}
        onChange={(_, v) => {
          if (v === 'narrow' || v === 'wide') onChange(v)
        }}
      >
        <ToggleButton value="narrow" sx={{ px: 1.25 }}>
          <GameTooltip title="Narrow (feed)">
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
              <NarrowIcon fontSize="small" />
              <Typography variant="caption" sx={{ fontWeight: 700 }}>
                Narrow
              </Typography>
            </Box>
          </GameTooltip>
        </ToggleButton>
        <ToggleButton value="wide" sx={{ px: 1.25 }}>
          <GameTooltip title="Wide">
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
              <WideIcon fontSize="small" />
              <Typography variant="caption" sx={{ fontWeight: 700 }}>
                Wide
              </Typography>
            </Box>
          </GameTooltip>
        </ToggleButton>
      </ToggleButtonGroup>
    </Box>
  )
}

