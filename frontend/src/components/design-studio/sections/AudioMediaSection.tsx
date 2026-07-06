/**
 * Audio & Media Section Controls
 *
 * Allows users to:
 * - Configure audio visualizer type
 * - Set visualizer colors
 * - Toggle audio effects
 */

import React from 'react'
import {
  Box,
  FormControlLabel,
  MenuItem,
  Select,
  Switch,
  Typography,
  styled,
} from '@mui/material'
import VisualizerIcon from '@mui/icons-material/GraphicEq'
import ColorIcon from '@mui/icons-material/Palette'
import EffectsIcon from '@mui/icons-material/Tune'
import { useDesignStudio } from '../DesignStudioContext'
import type { VisualizerType, VisualizerColorMode } from '../../../types/designStudio'
import { DEFAULT_AUDIO_VISUALIZER } from '../../../types/designStudio'
import { shouldForwardTransientProp } from '../../../utils/styled'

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
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
})

const ControlGroup = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '12px',
})

const ControlRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
})

const ControlLabel = styled(Typography)({
  fontSize: '0.8rem',
  color: 'var(--game-text-secondary)',
})

const StyledSelect = styled(Select)({
  minWidth: '140px',
  '& .MuiOutlinedInput-notchedOutline': {
    borderColor: 'var(--game-border-medium)',
  },
  '&:hover .MuiOutlinedInput-notchedOutline': {
    borderColor: 'var(--game-border-bright)',
  },
  '&.Mui-focused .MuiOutlinedInput-notchedOutline': {
    borderColor: 'var(--game-primary)',
  },
  '& .MuiSelect-select': {
    padding: '8px 12px',
    fontSize: '0.8rem',
    color: 'var(--game-text-primary)',
  },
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

const ColorRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
})

const ColorInput = styled('input')({
  width: '40px',
  height: '40px',
  padding: 0,
  border: '2px solid var(--game-border-medium)',
  borderRadius: '8px',
  cursor: 'pointer',
  background: 'transparent',

  '&::-webkit-color-swatch-wrapper': {
    padding: 0,
  },
  '&::-webkit-color-swatch': {
    border: 'none',
    borderRadius: '6px',
  },
})

const VisualizerPreview = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $type: VisualizerType; $startColor: string; $endColor?: string }>(
  ({ $type, $startColor, $endColor }) => ({
    width: '100%',
    height: '60px',
    borderRadius: '8px',
    background: 'var(--game-surface-dark)',
    border: '1px solid var(--game-border-subtle)',
    display: 'flex',
    alignItems: 'flex-end',
    justifyContent: 'center',
    gap: '3px',
    padding: '8px',
    overflow: 'hidden',

    // Simple bar visualization preview
    '& .bar': {
      width: '4px',
      background: $endColor
        ? `linear-gradient(to top, ${$startColor}, ${$endColor})`
        : $startColor,
      borderRadius: '2px',
      transition: 'height 0.1s ease',
    },
  })
)

const InfoText = styled(Typography)({
  fontSize: '0.7rem',
  color: 'var(--game-text-muted)',
  fontStyle: 'italic',
  marginTop: '4px',
})

// =============================================================================
// OPTIONS
// =============================================================================

const visualizerTypes: { value: VisualizerType; label: string; description: string }[] = [
  { value: 'bars', label: 'Bars', description: 'Classic frequency bars' },
  { value: 'waveform', label: 'Waveform', description: 'Audio waveform display' },
  { value: 'radial', label: 'Radial', description: 'Circular visualization' },
  { value: 'circular', label: 'Circular', description: 'Ring-based display' },
  { value: 'particles', label: 'Particles', description: 'Particle-based effects' },
]

const colorModes: { value: VisualizerColorMode; label: string }[] = [
  { value: 'solid', label: 'Solid Color' },
  { value: 'gradient', label: 'Gradient' },
  { value: 'rainbow', label: 'Rainbow' },
  { value: 'theme', label: 'Theme Colors' },
]

// =============================================================================
// COMPONENT
// =============================================================================

export function AudioMediaSection() {
  const { draft, updateAudioVisualizer } = useDesignStudio()

  // Apply defensive fallbacks for incomplete data from API
  const audioVisualizer = draft.audio_visualizer || {}
  const type = audioVisualizer.type || DEFAULT_AUDIO_VISUALIZER.type
  const colors = {
    mode: audioVisualizer.colors?.mode || DEFAULT_AUDIO_VISUALIZER.colors.mode,
    start: audioVisualizer.colors?.start || DEFAULT_AUDIO_VISUALIZER.colors.start,
    end: audioVisualizer.colors?.end || DEFAULT_AUDIO_VISUALIZER.colors.end,
  }
  const effects = {
    reactive_glow: audioVisualizer.effects?.reactive_glow ?? DEFAULT_AUDIO_VISUALIZER.effects.reactive_glow,
    beat_pulse: audioVisualizer.effects?.beat_pulse ?? DEFAULT_AUDIO_VISUALIZER.effects.beat_pulse,
    mirror_mode: audioVisualizer.effects?.mirror_mode ?? DEFAULT_AUDIO_VISUALIZER.effects.mirror_mode,
  }

  const handleTypeChange = (value: VisualizerType) => {
    updateAudioVisualizer({ type: value })
  }

  const handleColorModeChange = (value: VisualizerColorMode) => {
    updateAudioVisualizer({
      colors: {
        ...colors,
        mode: value,
      },
    })
  }

  const handleStartColorChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    updateAudioVisualizer({
      colors: {
        ...colors,
        start: e.target.value,
      },
    })
  }

  const handleEndColorChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    updateAudioVisualizer({
      colors: {
        ...colors,
        end: e.target.value,
      },
    })
  }

  const handleEffectToggle = (effect: keyof typeof effects) => (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    updateAudioVisualizer({
      effects: {
        ...effects,
        [effect]: event.target.checked,
      },
    })
  }

  // Generate preview bars
  const previewBars = Array.from({ length: 20 }, (_, i) => {
    const height = Math.sin(i * 0.5) * 20 + 25 + Math.random() * 10
    return <div key={i} className="bar" style={{ height: `${height}px` }} />
  })

  return (
    <SectionContainer>
      {/* Visualizer Type */}
      <Box>
        <SubsectionTitle>
          <VisualizerIcon sx={{ fontSize: 16 }} />
          Visualizer Type
        </SubsectionTitle>
        <ControlGroup>
          <StyledSelect
            size="small"
            value={type}
            onChange={(e) => handleTypeChange(e.target.value as VisualizerType)}
            fullWidth
          >
            {visualizerTypes.map((opt) => (
              <MenuItem key={opt.value} value={opt.value}>
                <Box>
                  <Typography sx={{ fontSize: '0.85rem' }}>{opt.label}</Typography>
                  <Typography sx={{ fontSize: '0.7rem', color: 'text.secondary' }}>
                    {opt.description}
                  </Typography>
                </Box>
              </MenuItem>
            ))}
          </StyledSelect>

          <VisualizerPreview
            $type={type}
            $startColor={colors.start}
            $endColor={colors.mode === 'gradient' ? colors.end : undefined}
          >
            {previewBars}
          </VisualizerPreview>
        </ControlGroup>
      </Box>

      {/* Color Settings */}
      <Box>
        <SubsectionTitle>
          <ColorIcon sx={{ fontSize: 16 }} />
          Colors
        </SubsectionTitle>
        <ControlGroup>
          <ControlRow>
            <ControlLabel>Color Mode</ControlLabel>
            <StyledSelect
              size="small"
              value={colors.mode}
              onChange={(e) => handleColorModeChange(e.target.value as VisualizerColorMode)}
            >
              {colorModes.map((opt) => (
                <MenuItem key={opt.value} value={opt.value}>
                  {opt.label}
                </MenuItem>
              ))}
            </StyledSelect>
          </ControlRow>

          {(colors.mode === 'solid' || colors.mode === 'gradient') && (
            <ColorRow>
              <Box>
                <ControlLabel sx={{ mb: 0.5 }}>
                  {colors.mode === 'gradient' ? 'Start Color' : 'Color'}
                </ControlLabel>
                <ColorInput
                  type="color"
                  value={colors.start}
                  onChange={handleStartColorChange}
                />
              </Box>

              {colors.mode === 'gradient' && (
                <Box>
                  <ControlLabel sx={{ mb: 0.5 }}>End Color</ControlLabel>
                  <ColorInput
                    type="color"
                    value={colors.end || colors.start}
                    onChange={handleEndColorChange}
                  />
                </Box>
              )}
            </ColorRow>
          )}

          {colors.mode === 'theme' && (
            <InfoText>Colors will automatically match the current theme preset.</InfoText>
          )}

          {colors.mode === 'rainbow' && (
            <InfoText>Colors will cycle through the full spectrum dynamically.</InfoText>
          )}
        </ControlGroup>
      </Box>

      {/* Effects */}
      <Box>
        <SubsectionTitle>
          <EffectsIcon sx={{ fontSize: 16 }} />
          Effects
        </SubsectionTitle>
        <ControlGroup>
          <ControlRow>
            <ControlLabel>Reactive Glow</ControlLabel>
            <StyledSwitch
              checked={effects.reactive_glow}
              onChange={handleEffectToggle('reactive_glow')}
              size="small"
            />
          </ControlRow>
          <InfoText>Adds a glow effect that responds to audio intensity.</InfoText>

          <ControlRow>
            <ControlLabel>Beat Pulse</ControlLabel>
            <StyledSwitch
              checked={effects.beat_pulse}
              onChange={handleEffectToggle('beat_pulse')}
              size="small"
            />
          </ControlRow>
          <InfoText>Pulses on beat detection for dynamic visuals.</InfoText>

          <ControlRow>
            <ControlLabel>Mirror Mode</ControlLabel>
            <StyledSwitch
              checked={effects.mirror_mode}
              onChange={handleEffectToggle('mirror_mode')}
              size="small"
            />
          </ControlRow>
          <InfoText>Creates a symmetrical mirrored visualization.</InfoText>
        </ControlGroup>
      </Box>
    </SectionContainer>
  )
}

export default AudioMediaSection
