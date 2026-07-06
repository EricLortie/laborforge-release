/**
 * AI Generation Section Controls
 *
 * Allows users to:
 * - Configure style guide for AI-generated content
 * - Set default image generation parameters
 * - Configure content moderation settings
 */

import React from 'react'
import {
  Box,
  FormControlLabel,
  MenuItem,
  Select,
  Switch,
  TextField,
  Typography,
  styled,
} from '@mui/material'
import AIIcon from '@mui/icons-material/AutoAwesome'
import ImageIcon from '@mui/icons-material/Image'
import ShieldIcon from '@mui/icons-material/Shield'
import { useDesignStudio } from '../DesignStudioContext'
import type { AspectRatio, StylePreset } from '../../../types/designStudio'
import { DEFAULT_AI_GENERATION } from '../../../types/designStudio'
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

const StyledTextField = styled(TextField)({
  '& .MuiOutlinedInput-root': {
    background: 'var(--game-surface-dark)',
    '& fieldset': {
      borderColor: 'var(--game-border-medium)',
    },
    '&:hover fieldset': {
      borderColor: 'var(--game-border-bright)',
    },
    '&.Mui-focused fieldset': {
      borderColor: 'var(--game-primary)',
    },
  },
  '& .MuiOutlinedInput-input': {
    fontSize: '0.85rem',
    color: 'var(--game-text-primary)',
  },
  '& .MuiInputLabel-root': {
    color: 'var(--game-text-muted)',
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

const InfoText = styled(Typography)({
  fontSize: '0.7rem',
  color: 'var(--game-text-muted)',
  fontStyle: 'italic',
  marginTop: '4px',
})

const AspectRatioPreview = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $ratio: AspectRatio }>(({ $ratio }) => {
  const ratioMap: Record<AspectRatio, { width: number; height: number }> = {
    '1:1': { width: 60, height: 60 },
    '16:9': { width: 80, height: 45 },
    '4:3': { width: 80, height: 60 },
    '9:16': { width: 34, height: 60 },
  }
  const { width, height } = ratioMap[$ratio]

  return {
    width,
    height,
    borderRadius: '4px',
    background: 'var(--game-surface-medium)',
    border: '2px solid var(--game-border-medium)',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    fontSize: '0.6rem',
    color: 'var(--game-text-muted)',
  }
})

const AspectRatioGrid = styled(Box)({
  display: 'flex',
  gap: '12px',
  flexWrap: 'wrap',
})

const AspectRatioOption = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $selected?: boolean }>(({ $selected }) => ({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  gap: '6px',
  padding: '8px',
  borderRadius: '8px',
  cursor: 'pointer',
  background: $selected ? 'var(--game-surface-medium)' : 'transparent',
  border: $selected ? '2px solid var(--game-primary)' : '2px solid transparent',
  transition: 'all 0.2s ease',

  '&:hover': {
    background: 'var(--game-surface-medium)',
  },
}))

// =============================================================================
// OPTIONS
// =============================================================================

const aspectRatios: { value: AspectRatio; label: string }[] = [
  { value: '1:1', label: 'Square' },
  { value: '16:9', label: 'Wide' },
  { value: '4:3', label: 'Standard' },
  { value: '9:16', label: 'Portrait' },
]

const stylePresets: { value: StylePreset; label: string; description: string }[] = [
  { value: 'photographic', label: 'Photographic', description: 'Realistic, photo-like images' },
  { value: 'artistic', label: 'Artistic', description: 'Painterly, artistic style' },
  { value: 'anime', label: 'Anime', description: 'Japanese animation style' },
  { value: 'digital-art', label: 'Digital Art', description: 'Modern digital illustration' },
]

// =============================================================================
// COMPONENT
// =============================================================================

export function AIGenerationSection() {
  const { draft, updateAIGeneration } = useDesignStudio()

  // Apply defensive fallbacks for incomplete data from API
  const aiGeneration = draft.ai_generation || {}
  const style_guide = aiGeneration.style_guide || DEFAULT_AI_GENERATION.style_guide
  const image_defaults = {
    aspect_ratio: aiGeneration.image_defaults?.aspect_ratio || DEFAULT_AI_GENERATION.image_defaults.aspect_ratio,
    style_preset: aiGeneration.image_defaults?.style_preset || DEFAULT_AI_GENERATION.image_defaults.style_preset,
  }
  const content_moderation = {
    family_friendly: aiGeneration.content_moderation?.family_friendly ?? DEFAULT_AI_GENERATION.content_moderation.family_friendly,
    allow_artistic_nudity: aiGeneration.content_moderation?.allow_artistic_nudity ?? DEFAULT_AI_GENERATION.content_moderation.allow_artistic_nudity,
  }

  const handleStyleGuideChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    updateAIGeneration({ style_guide: e.target.value })
  }

  const handleAspectRatioChange = (value: AspectRatio) => {
    updateAIGeneration({
      image_defaults: {
        ...image_defaults,
        aspect_ratio: value,
      },
    })
  }

  const handleStylePresetChange = (value: StylePreset) => {
    updateAIGeneration({
      image_defaults: {
        ...image_defaults,
        style_preset: value,
      },
    })
  }

  const handleModerationToggle = (key: keyof typeof content_moderation) => (
    event: React.ChangeEvent<HTMLInputElement>
  ) => {
    updateAIGeneration({
      content_moderation: {
        ...content_moderation,
        [key]: event.target.checked,
      },
    })
  }

  return (
    <SectionContainer>
      {/* Style Guide */}
      <Box>
        <SubsectionTitle>
          <AIIcon sx={{ fontSize: 16 }} />
          Style Guide
        </SubsectionTitle>
        <ControlGroup>
          <StyledTextField
            multiline
            rows={4}
            fullWidth
            placeholder="Describe the visual style for AI-generated content...

Example: Use a modern, minimalist aesthetic with clean lines. Prefer cool blue tones and avoid overly complex or cluttered compositions. Images should feel professional and approachable."
            value={style_guide}
            onChange={handleStyleGuideChange}
          />
          <InfoText>
            This guide will be used when generating images, avatars, and other visual content for this ecosystem.
          </InfoText>
        </ControlGroup>
      </Box>

      {/* Image Defaults */}
      <Box>
        <SubsectionTitle>
          <ImageIcon sx={{ fontSize: 16 }} />
          Image Defaults
        </SubsectionTitle>
        <ControlGroup>
          <Box>
            <ControlLabel sx={{ mb: 1 }}>Default Aspect Ratio</ControlLabel>
            <AspectRatioGrid>
              {aspectRatios.map((opt) => (
                <AspectRatioOption
                  key={opt.value}
                  $selected={image_defaults.aspect_ratio === opt.value}
                  onClick={() => handleAspectRatioChange(opt.value)}
                >
                  <AspectRatioPreview $ratio={opt.value}>
                    {opt.value}
                  </AspectRatioPreview>
                  <Typography sx={{ fontSize: '0.7rem', color: 'var(--game-text-muted)' }}>
                    {opt.label}
                  </Typography>
                </AspectRatioOption>
              ))}
            </AspectRatioGrid>
          </Box>

          <ControlRow>
            <ControlLabel>Style Preset</ControlLabel>
            <StyledSelect
              size="small"
              value={image_defaults.style_preset}
              onChange={(e) => handleStylePresetChange(e.target.value as StylePreset)}
            >
              {stylePresets.map((opt) => (
                <MenuItem key={opt.value} value={opt.value}>
                  <Box>
                    <Typography sx={{ fontSize: '0.85rem' }}>{opt.label}</Typography>
                    <Typography sx={{ fontSize: '0.65rem', color: 'text.secondary' }}>
                      {opt.description}
                    </Typography>
                  </Box>
                </MenuItem>
              ))}
            </StyledSelect>
          </ControlRow>
        </ControlGroup>
      </Box>

      {/* Content Moderation */}
      <Box>
        <SubsectionTitle>
          <ShieldIcon sx={{ fontSize: 16 }} />
          Content Moderation
        </SubsectionTitle>
        <ControlGroup>
          <ControlRow>
            <ControlLabel>Family Friendly Mode</ControlLabel>
            <StyledSwitch
              checked={content_moderation.family_friendly}
              onChange={handleModerationToggle('family_friendly')}
              size="small"
            />
          </ControlRow>
          <InfoText>
            When enabled, AI will only generate content suitable for all ages.
          </InfoText>

          <ControlRow>
            <ControlLabel>Allow Artistic Nudity</ControlLabel>
            <StyledSwitch
              checked={content_moderation.allow_artistic_nudity}
              onChange={handleModerationToggle('allow_artistic_nudity')}
              size="small"
              disabled={content_moderation.family_friendly}
            />
          </ControlRow>
          <InfoText>
            Permits tasteful artistic nudity in generated content (disabled when Family Friendly is on).
          </InfoText>
        </ControlGroup>
      </Box>
    </SectionContainer>
  )
}

export default AIGenerationSection
