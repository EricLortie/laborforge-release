/**
 * Agent Visuals Section Controls
 *
 * Allows users to:
 * - Configure default avatar settings
 * - Set avatar border styles
 * - Toggle status indicators
 * - Enable/disable agent self-design
 */

import React from 'react'
import {
  Box,
  FormControl,
  FormControlLabel,
  MenuItem,
  Select,
  Slider,
  Switch,
  Typography,
  styled,
} from '@mui/material'
import SparkleIcon from '@mui/icons-material/AutoAwesome'
import BorderIcon from '@mui/icons-material/BorderStyle'
import FaceIcon from '@mui/icons-material/Face'
import VisibilityIcon from '@mui/icons-material/Visibility'
import { useDesignStudio } from '../DesignStudioContext'
import type {
  AvatarType,
  AvatarGenerationStyle,
  PlaceholderEffect,
  AvatarBorderStyle,
} from '../../../types/designStudio'
import { DEFAULT_AGENT_VISUALS } from '../../../types/designStudio'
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

const SliderContainer = styled(Box)({
  padding: '0 8px',
})

const ColorSelect = styled(Box)({
  display: 'flex',
  gap: '8px',
})

const ColorOption = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $color: string; $selected?: boolean }>(
  ({ $color, $selected }) => ({
    width: '28px',
    height: '28px',
    borderRadius: '6px',
    cursor: 'pointer',
    background: $color === 'primary' ? 'var(--game-primary)' :
                $color === 'secondary' ? 'var(--game-secondary)' : $color,
    border: $selected ? '2px solid white' : '2px solid transparent',
    boxShadow: $selected ? '0 0 10px var(--game-primary)' : 'none',
    transition: 'all 0.2s ease',

    '&:hover': {
      transform: 'scale(1.1)',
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

const avatarTypes: { value: AvatarType; label: string }[] = [
  { value: 'image', label: 'Static Image' },
  { value: 'sprite', label: 'Animated Sprite' },
  { value: 'wireframe', label: 'Wireframe' },
  { value: 'live2d', label: 'Live2D' },
]

const generationStyles: { value: AvatarGenerationStyle; label: string }[] = [
  { value: 'anime', label: 'Anime' },
  { value: 'realistic', label: 'Realistic' },
  { value: 'pixel', label: 'Pixel Art' },
  { value: 'abstract', label: 'Abstract' },
  { value: 'corporate', label: 'Corporate' },
]

const placeholderEffects: { value: PlaceholderEffect; label: string }[] = [
  { value: 'shimmer', label: 'Shimmer' },
  { value: 'pulse', label: 'Pulse' },
  { value: 'glow', label: 'Glow' },
  { value: 'fade', label: 'Fade' },
  { value: 'static', label: 'Static' },
  { value: 'wireframe', label: 'Wireframe' },
]

const borderStyles: { value: AvatarBorderStyle; label: string }[] = [
  { value: 'none', label: 'None' },
  { value: 'solid', label: 'Solid' },
  { value: 'glow', label: 'Glow' },
  { value: 'animated', label: 'Animated' },
]

const borderColors = [
  { value: 'primary', label: 'Primary' },
  { value: 'secondary', label: 'Secondary' },
  { value: '#ff6b6b', label: 'Red' },
  { value: '#4ecdc4', label: 'Teal' },
  { value: '#ffe66d', label: 'Yellow' },
  { value: '#95e1d3', label: 'Mint' },
]

// =============================================================================
// COMPONENT
// =============================================================================

export function AgentVisualsSection() {
  const { draft, updateAgentVisuals } = useDesignStudio()

  // Apply defensive fallbacks for incomplete data from API
  const agentVisuals = draft.agent_visuals || {}
  const default_avatar = {
    type: agentVisuals.default_avatar?.type || DEFAULT_AGENT_VISUALS.default_avatar.type,
    generation_style: agentVisuals.default_avatar?.generation_style || DEFAULT_AGENT_VISUALS.default_avatar.generation_style,
    placeholder_effect: agentVisuals.default_avatar?.placeholder_effect || DEFAULT_AGENT_VISUALS.default_avatar.placeholder_effect,
  }
  const avatar_border = {
    style: agentVisuals.avatar_border?.style || DEFAULT_AGENT_VISUALS.avatar_border.style,
    color: agentVisuals.avatar_border?.color || DEFAULT_AGENT_VISUALS.avatar_border.color,
    width: agentVisuals.avatar_border?.width ?? DEFAULT_AGENT_VISUALS.avatar_border.width,
  }
  const status_indicators = {
    show_online: agentVisuals.status_indicators?.show_online ?? DEFAULT_AGENT_VISUALS.status_indicators.show_online,
    show_typing: agentVisuals.status_indicators?.show_typing ?? DEFAULT_AGENT_VISUALS.status_indicators.show_typing,
    show_activity: agentVisuals.status_indicators?.show_activity ?? DEFAULT_AGENT_VISUALS.status_indicators.show_activity,
  }
  const self_design = {
    enabled: agentVisuals.self_design?.enabled ?? DEFAULT_AGENT_VISUALS.self_design.enabled,
    require_approval: agentVisuals.self_design?.require_approval ?? DEFAULT_AGENT_VISUALS.self_design.require_approval,
  }

  const handleAvatarTypeChange = (value: AvatarType) => {
    updateAgentVisuals({
      default_avatar: {
        ...default_avatar,
        type: value,
      },
    })
  }

  const handleGenerationStyleChange = (value: AvatarGenerationStyle) => {
    updateAgentVisuals({
      default_avatar: {
        ...default_avatar,
        generation_style: value,
      },
    })
  }

  const handlePlaceholderEffectChange = (value: PlaceholderEffect) => {
    updateAgentVisuals({
      default_avatar: {
        ...default_avatar,
        placeholder_effect: value,
      },
    })
  }

  const handleBorderStyleChange = (value: AvatarBorderStyle) => {
    updateAgentVisuals({
      avatar_border: {
        ...avatar_border,
        style: value,
      },
    })
  }

  const handleBorderColorChange = (value: string) => {
    updateAgentVisuals({
      avatar_border: {
        ...avatar_border,
        color: value,
      },
    })
  }

  const handleBorderWidthChange = (_: Event, value: number | number[]) => {
    updateAgentVisuals({
      avatar_border: {
        ...avatar_border,
        width: value as number,
      },
    })
  }

  const handleStatusToggle = (key: keyof typeof status_indicators) => (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    updateAgentVisuals({
      status_indicators: {
        ...status_indicators,
        [key]: event.target.checked,
      },
    })
  }

  const handleSelfDesignToggle = (key: keyof typeof self_design) => (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    updateAgentVisuals({
      self_design: {
        ...self_design,
        [key]: event.target.checked,
      },
    })
  }

  return (
    <SectionContainer>
      {/* Default Avatar Settings */}
      <Box>
        <SubsectionTitle>
          <FaceIcon sx={{ fontSize: 16 }} />
          Default Avatar
        </SubsectionTitle>
        <ControlGroup>
          <ControlRow>
            <ControlLabel>Avatar Type</ControlLabel>
            <StyledSelect
              size="small"
              value={default_avatar.type}
              onChange={(e) => handleAvatarTypeChange(e.target.value as AvatarType)}
            >
              {avatarTypes.map((opt) => (
                <MenuItem key={opt.value} value={opt.value}>
                  {opt.label}
                </MenuItem>
              ))}
            </StyledSelect>
          </ControlRow>

          <ControlRow>
            <ControlLabel>Generation Style</ControlLabel>
            <StyledSelect
              size="small"
              value={default_avatar.generation_style}
              onChange={(e) => handleGenerationStyleChange(e.target.value as AvatarGenerationStyle)}
            >
              {generationStyles.map((opt) => (
                <MenuItem key={opt.value} value={opt.value}>
                  {opt.label}
                </MenuItem>
              ))}
            </StyledSelect>
          </ControlRow>

          <ControlRow>
            <ControlLabel>Placeholder Effect</ControlLabel>
            <StyledSelect
              size="small"
              value={default_avatar.placeholder_effect}
              onChange={(e) => handlePlaceholderEffectChange(e.target.value as PlaceholderEffect)}
            >
              {placeholderEffects.map((opt) => (
                <MenuItem key={opt.value} value={opt.value}>
                  {opt.label}
                </MenuItem>
              ))}
            </StyledSelect>
          </ControlRow>
        </ControlGroup>
      </Box>

      {/* Avatar Border */}
      <Box>
        <SubsectionTitle>
          <BorderIcon sx={{ fontSize: 16 }} />
          Avatar Border
        </SubsectionTitle>
        <ControlGroup>
          <ControlRow>
            <ControlLabel>Border Style</ControlLabel>
            <StyledSelect
              size="small"
              value={avatar_border.style}
              onChange={(e) => handleBorderStyleChange(e.target.value as AvatarBorderStyle)}
            >
              {borderStyles.map((opt) => (
                <MenuItem key={opt.value} value={opt.value}>
                  {opt.label}
                </MenuItem>
              ))}
            </StyledSelect>
          </ControlRow>

          {avatar_border.style !== 'none' && (
            <>
              <Box>
                <ControlLabel sx={{ mb: 1 }}>Border Color</ControlLabel>
                <ColorSelect>
                  {borderColors.map((opt) => (
                    <ColorOption
                      key={opt.value}
                      $color={opt.value}
                      $selected={avatar_border.color === opt.value}
                      onClick={() => handleBorderColorChange(opt.value)}
                      title={opt.label}
                    />
                  ))}
                </ColorSelect>
              </Box>

              <Box>
                <ControlLabel>Border Width: {avatar_border.width}px</ControlLabel>
                <SliderContainer>
                  <Slider
                    value={avatar_border.width}
                    onChange={handleBorderWidthChange}
                    min={1}
                    max={6}
                    step={1}
                    marks
                    sx={{
                      color: 'var(--game-primary)',
                    }}
                  />
                </SliderContainer>
              </Box>
            </>
          )}
        </ControlGroup>
      </Box>

      {/* Status Indicators */}
      <Box>
        <SubsectionTitle>
          <VisibilityIcon sx={{ fontSize: 16 }} />
          Status Indicators
        </SubsectionTitle>
        <ControlGroup>
          <ControlRow>
            <ControlLabel>Show Online Status</ControlLabel>
            <StyledSwitch
              checked={status_indicators.show_online}
              onChange={handleStatusToggle('show_online')}
              size="small"
            />
          </ControlRow>

          <ControlRow>
            <ControlLabel>Show Typing Indicator</ControlLabel>
            <StyledSwitch
              checked={status_indicators.show_typing}
              onChange={handleStatusToggle('show_typing')}
              size="small"
            />
          </ControlRow>

          <ControlRow>
            <ControlLabel>Show Activity Status</ControlLabel>
            <StyledSwitch
              checked={status_indicators.show_activity}
              onChange={handleStatusToggle('show_activity')}
              size="small"
            />
          </ControlRow>
        </ControlGroup>
      </Box>

      {/* Self-Design Settings */}
      <Box>
        <SubsectionTitle>
          <SparkleIcon sx={{ fontSize: 16 }} />
          Agent Self-Design
        </SubsectionTitle>
        <ControlGroup>
          <ControlRow>
            <ControlLabel>Allow Self-Design</ControlLabel>
            <StyledSwitch
              checked={self_design.enabled}
              onChange={handleSelfDesignToggle('enabled')}
              size="small"
            />
          </ControlRow>
          <InfoText>
            When enabled, agents can modify their own avatars and visual appearance.
          </InfoText>

          {self_design.enabled && (
            <ControlRow>
              <ControlLabel>Require Approval</ControlLabel>
              <StyledSwitch
                checked={self_design.require_approval}
                onChange={handleSelfDesignToggle('require_approval')}
                size="small"
              />
            </ControlRow>
          )}
        </ControlGroup>
      </Box>
    </SectionContainer>
  )
}

export default AgentVisualsSection
