/**
 * Theme Section Controls
 *
 * Allows users to:
 * - Select from preset themes
 * - Customize individual colors
 * - Adjust visual effects
 */

import React, { useState } from 'react'
import {
  Box,
  FormControlLabel,
  Grid,
  Slider,
  Switch,
  Typography,
  styled
} from '@mui/material'
import CheckIcon from '@mui/icons-material/Check'
import { useDesignStudio } from '../DesignStudioContext'
import { getAllPresets, presetCategories, getPreset, defaultPreset } from '../../game/theme/presets'
import { DEFAULT_THEME } from '../../../types/designStudio'
import { shouldForwardTransientProp } from '../../../utils/styled'
import { GameTooltip } from '../../game'

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const SectionContainer = styled(Box)({
  padding: '16px',
  display: 'flex',
  flexDirection: 'column',
  gap: '24px',
})

const SubsectionTitle = styled(Typography)({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.75rem',
  fontWeight: 600,
  letterSpacing: '0.1em',
  textTransform: 'uppercase',
  color: 'var(--game-text-muted)',
  marginBottom: '12px',
})

const PresetGrid = styled(Box)({
  display: 'grid',
  gridTemplateColumns: 'repeat(2, 1fr)',
  gap: '8px',
})

const PresetCard = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $selected?: boolean; $primaryColor: string; $secondaryColor: string }>(
  ({ $selected, $primaryColor, $secondaryColor }) => ({
    position: 'relative',
    padding: '12px',
    borderRadius: '8px',
    cursor: 'pointer',
    background: 'var(--game-surface-dark)',
    border: $selected
      ? `2px solid ${$primaryColor}`
      : '2px solid var(--game-border-subtle)',
    transition: 'all 0.2s ease',
    overflow: 'hidden',

    '&::before': {
      content: '""',
      position: 'absolute',
      top: 0,
      left: 0,
      right: 0,
      height: '4px',
      background: `linear-gradient(90deg, ${$primaryColor} 0%, ${$secondaryColor} 100%)`,
    },

    '&:hover': {
      borderColor: $primaryColor,
      background: 'var(--game-surface-medium)',
    },

    ...($selected && {
      boxShadow: `0 0 20px ${$primaryColor}40`,
    }),
  })
)

const PresetName = styled(Typography)({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.8rem',
  fontWeight: 600,
  color: 'var(--game-text-primary)',
  marginTop: '8px',
})

const PresetDescription = styled(Typography)({
  fontSize: '0.7rem',
  color: 'var(--game-text-muted)',
  marginTop: '4px',
  lineHeight: 1.3,
  display: '-webkit-box',
  WebkitLineClamp: 2,
  WebkitBoxOrient: 'vertical',
  overflow: 'hidden',
})

const ColorSwatches = styled(Box)({
  display: 'flex',
  gap: '4px',
  marginTop: '8px',
})

const ColorSwatch = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $color: string }>(({ $color }) => ({
  width: '16px',
  height: '16px',
  borderRadius: '4px',
  background: $color,
  border: '1px solid rgba(255,255,255,0.1)',
}))

const SelectedBadge = styled(Box)({
  position: 'absolute',
  top: '8px',
  right: '8px',
  width: '20px',
  height: '20px',
  borderRadius: '50%',
  background: 'var(--game-primary)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  color: '#000',
})

const EffectsContainer = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '12px',
})

const EffectRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
})

const EffectLabel = styled(Typography)({
  fontSize: '0.8rem',
  color: 'var(--game-text-secondary)',
})

const CategoryHeader = styled(Typography)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.65rem',
  fontWeight: 500,
  letterSpacing: '0.08em',
  textTransform: 'uppercase',
  color: 'var(--game-text-muted)',
  marginTop: '12px',
  marginBottom: '8px',
  paddingBottom: '4px',
  borderBottom: '1px solid var(--game-border-subtle)',
})

const SliderContainer = styled(Box)({
  padding: '0 8px',
})

const StyledSwitch = styled(Switch)({
  '& .MuiSwitch-switchBase.Mui-checked': {
    color: 'var(--game-primary)',
    '& + .MuiSwitch-track': {
      backgroundColor: 'var(--game-primary)',
      opacity: 0.5,
    },
  },
  '& .MuiSwitch-track': {
    backgroundColor: 'var(--game-border-medium)',
  },
})

// =============================================================================
// COMPONENT
// =============================================================================

export function ThemeSection() {
  const { draft, selectPreset, updateTheme } = useDesignStudio()

  // Apply defensive fallbacks for incomplete data from API
  const theme = draft.theme || {}
  const currentPreset = theme.preset || DEFAULT_THEME.preset

  // Get all presets organized by category
  const allPresets = getAllPresets()

  // Glow intensity mapping
  const glowIntensityMap: Record<string, number> = {
    low: 0,
    medium: 50,
    high: 100,
  }
  const glowIntensityReverse: Record<number, 'low' | 'medium' | 'high'> = {
    0: 'low',
    50: 'medium',
    100: 'high',
  }

  // Animation speed mapping
  const animationSpeedMap: Record<string, number> = {
    slow: 0,
    normal: 50,
    fast: 100,
  }
  const animationSpeedReverse: Record<number, 'slow' | 'normal' | 'fast'> = {
    0: 'slow',
    50: 'normal',
    100: 'fast',
  }

  // Get current effect values
  const currentPresetData = getPreset(currentPreset)
  const currentEffects = theme.effects || currentPresetData?.effects || {}

  const handleGlowChange = (_: Event, value: number | number[]) => {
    const intensity = glowIntensityReverse[value as number] || 'medium'
    updateTheme({
      effects: {
        ...currentEffects,
        glowIntensity: intensity,
      },
    })
  }

  const handleAnimationSpeedChange = (_: Event, value: number | number[]) => {
    const speed = animationSpeedReverse[value as number] || 'normal'
    updateTheme({
      effects: {
        ...currentEffects,
        animationSpeed: speed,
      },
    })
  }

  const handleEffectToggle = (effect: string) => (event: React.ChangeEvent<HTMLInputElement>) => {
    updateTheme({
      effects: {
        ...currentEffects,
        [effect]: event.target.checked,
      },
    })
  }

  return (
    <SectionContainer>
      {/* Preset Selection */}
      <Box>
        <SubsectionTitle>Theme Preset</SubsectionTitle>

        {Object.entries(presetCategories).map(([category, presetNames]) => (
          <Box key={category}>
            <CategoryHeader>{category}</CategoryHeader>
            <PresetGrid>
              {presetNames.map((name) => {
                const presetInfo = allPresets.find((p) => p.name === name)
                if (!presetInfo) return null
                const { preset, displayName, description } = presetInfo
                const isSelected = currentPreset === name

                return (
                  <GameTooltip
                    key={name}
                    title={description || displayName}
                    placement="top"
                    arrow
                  >
                    <PresetCard
                      $selected={isSelected}
                      $primaryColor={preset.colors.primary.base}
                      $secondaryColor={preset.colors.secondary.base}
                      onClick={() => selectPreset(name)}
                    >
                      {isSelected && (
                        <SelectedBadge>
                          <CheckIcon sx={{ fontSize: 14 }} />
                        </SelectedBadge>
                      )}

                      <ColorSwatches>
                        <ColorSwatch $color={preset.colors.primary.base} />
                        <ColorSwatch $color={preset.colors.secondary.base} />
                        <ColorSwatch $color={preset.colors.success.base} />
                        <ColorSwatch $color={preset.colors.danger.base} />
                      </ColorSwatches>

                      <PresetName>{displayName}</PresetName>
                    </PresetCard>
                  </GameTooltip>
                )
              })}
            </PresetGrid>
          </Box>
        ))}
      </Box>

      {/* Effects Controls */}
      <Box>
        <SubsectionTitle>Visual Effects</SubsectionTitle>
        <EffectsContainer>
          {/* Glow Intensity */}
          <Box>
            <EffectLabel>Glow Intensity</EffectLabel>
            <SliderContainer>
              <Slider
                value={glowIntensityMap[currentEffects.glowIntensity || 'high'] ?? 100}
                onChange={handleGlowChange}
                step={50}
                marks={[
                  { value: 0, label: 'Low' },
                  { value: 50, label: 'Medium' },
                  { value: 100, label: 'High' },
                ]}
                min={0}
                max={100}
                sx={{
                  color: 'var(--game-primary)',
                  '& .MuiSlider-markLabel': {
                    fontSize: '0.65rem',
                    color: 'var(--game-text-muted)',
                  },
                }}
              />
            </SliderContainer>
          </Box>

          {/* Animation Speed */}
          <Box>
            <EffectLabel>Animation Speed</EffectLabel>
            <SliderContainer>
              <Slider
                value={animationSpeedMap[currentEffects.animationSpeed || 'normal'] ?? 50}
                onChange={handleAnimationSpeedChange}
                step={50}
                marks={[
                  { value: 0, label: 'Slow' },
                  { value: 50, label: 'Normal' },
                  { value: 100, label: 'Fast' },
                ]}
                min={0}
                max={100}
                sx={{
                  color: 'var(--game-primary)',
                  '& .MuiSlider-markLabel': {
                    fontSize: '0.65rem',
                    color: 'var(--game-text-muted)',
                  },
                }}
              />
            </SliderContainer>
          </Box>

          {/* Toggle Effects */}
          <EffectRow>
            <EffectLabel>Backdrop Blur</EffectLabel>
            <StyledSwitch
              checked={currentEffects.enableBackdropBlur ?? true}
              onChange={handleEffectToggle('enableBackdropBlur')}
              size="small"
            />
          </EffectRow>

          <EffectRow>
            <EffectLabel>Animated Borders</EffectLabel>
            <StyledSwitch
              checked={currentEffects.enableAnimatedBorders ?? true}
              onChange={handleEffectToggle('enableAnimatedBorders')}
              size="small"
            />
          </EffectRow>

          <EffectRow>
            <EffectLabel>Scanline Effect</EffectLabel>
            <StyledSwitch
              checked={currentEffects.enableScanlines ?? false}
              onChange={handleEffectToggle('enableScanlines')}
              size="small"
            />
          </EffectRow>
        </EffectsContainer>
      </Box>
    </SectionContainer>
  )
}

export default ThemeSection
