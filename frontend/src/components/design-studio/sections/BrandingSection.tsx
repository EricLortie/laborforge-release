/**
 * Branding Section Controls
 *
 * Allows users to:
 * - Upload/manage logo with AI generation
 * - Upload/manage cover photo with AI generation
 * - Set brand palette colors
 * - Edit AI generation prompts
 */

import React, { useRef, useState, useEffect, useMemo } from 'react'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  IconButton,
  TextField,
  Typography,
  styled
} from '@mui/material'
import AIIcon from '@mui/icons-material/AutoAwesome'
import UploadIcon from '@mui/icons-material/CloudUpload'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import ImageIcon from '@mui/icons-material/Image'
import PaletteIcon from '@mui/icons-material/Palette'
import RefreshIcon from '@mui/icons-material/Refresh'
import { useParams } from 'react-router-dom'
import { api } from '../../../api'
import { useEcosystem } from '../../EcosystemProvider'
import { useSettings } from '../../../contexts/SettingsContext'
import { useDesignStudio } from '../DesignStudioContext'
import BrandingPromptEditor from '../../settings/BrandingPromptEditor'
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

const ImageUploadArea = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $hasImage?: boolean }>(({ $hasImage }) => ({
  position: 'relative',
  width: '100%',
  aspectRatio: $hasImage ? 'auto' : '16 / 9',
  minHeight: 100,
  borderRadius: '8px',
  border: '2px dashed var(--game-border-medium)',
  background: 'var(--game-surface-dark)',
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  cursor: 'pointer',
  overflow: 'hidden',
  transition: 'all 0.2s ease',

  '&:hover': {
    borderColor: 'var(--game-primary)',
    background: 'var(--game-surface-medium)',
  },
}))

const UploadPlaceholder = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  gap: '8px',
  padding: '16px',
  textAlign: 'center',
})

const PreviewImage = styled('img')({
  width: '100%',
  height: 'auto',
  maxHeight: '150px',
  objectFit: 'contain',
})

const ImageOverlay = styled(Box)({
  position: 'absolute',
  inset: 0,
  background: 'rgba(0, 0, 0, 0.6)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  gap: '8px',
  opacity: 0,
  transition: 'opacity 0.2s ease',

  '&:hover': {
    opacity: 1,
  },
})

const ColorPaletteContainer = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  gap: '12px',
})

const ColorRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
})

const ColorLabel = styled(Typography)({
  fontSize: '0.8rem',
  color: 'var(--game-text-secondary)',
  width: '80px',
  flexShrink: 0,
})

const ColorInput = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  flex: 1,
})

const ColorPreview = styled('input')({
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

const HexInput = styled(TextField)({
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
    fontFamily: 'monospace',
    fontSize: '0.85rem',
    padding: '8px 12px',
    color: 'var(--game-text-primary)',
  },
})

const ActionButton = styled(IconButton)({
  color: 'var(--game-text-secondary)',
  background: 'var(--game-surface-medium)',
  border: '1px solid var(--game-border-subtle)',
  '&:hover': {
    color: 'var(--game-primary)',
    background: 'var(--game-surface-light)',
  },
})

const StyledButton = styled(Button)({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.7rem',
  fontWeight: 600,
  letterSpacing: '0.05em',
  textTransform: 'uppercase',
  padding: '6px 12px',
  minWidth: 'auto',
})

const ButtonRow = styled(Box)({
  display: 'flex',
  gap: '8px',
  flexWrap: 'wrap',
  marginTop: '12px',
})

const HiddenInput = styled('input')({
  display: 'none',
})

const GeneratingOverlay = styled(Box)({
  position: 'absolute',
  inset: 0,
  background: 'rgba(0, 0, 0, 0.7)',
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  gap: '12px',
  zIndex: 10,
})

// Default values for fallback
const DEFAULT_COLORS = {
  primary: '#7dcfff',
  secondary: '#bb9af7',
  accent: '#9ece6a',
}

// =============================================================================
// COMPONENT
// =============================================================================

export function BrandingSection() {
  const { draft, updateBranding } = useDesignStudio()
  const { id: ecosystemId, name: ecosystemName, description: ecosystemDescription, refreshEcosystem } = useEcosystem()
  const { capabilityModels } = useSettings()

  const logoInputRef = useRef<HTMLInputElement>(null)
  const coverInputRef = useRef<HTMLInputElement>(null)

  // Apply defensive fallbacks for incomplete data from API
  const branding = draft.branding || {}
  const logo_url = branding.logo_url || null
  const cover_photo_url = branding.cover_photo_url || null
  const rawPalette = branding.brand_palette

  // Ensure brand_palette has all required values with fallbacks
  const brand_palette = {
    primary: rawPalette?.primary || DEFAULT_COLORS.primary,
    secondary: rawPalette?.secondary || DEFAULT_COLORS.secondary,
    accent: rawPalette?.accent || DEFAULT_COLORS.accent,
  }

  // AI generation state
  const [logoGenerating, setLogoGenerating] = useState(false)
  const [coverPhotoGenerating, setCoverPhotoGenerating] = useState(false)
  const [logoError, setLogoError] = useState<string | null>(null)
  const [coverPhotoError, setCoverPhotoError] = useState<string | null>(null)
  const [logoExecutionId, setLogoExecutionId] = useState<number | null>(null)
  const [coverPhotoExecutionId, setCoverPhotoExecutionId] = useState<number | null>(null)

  // Prompt editor state
  const [promptEditorType, setPromptEditorType] = useState<'logo' | 'cover_photo' | null>(null)

  // Derive image generation availability from capability models
  const imageGenerationAvailable = useMemo(() => {
    const imageGenModel = capabilityModels?.image_generation
    return imageGenModel &&
           imageGenModel !== 'none' &&
           !imageGenModel.includes('disabled')
  }, [capabilityModels])

  const handleLogoClick = () => {
    logoInputRef.current?.click()
  }

  const handleCoverClick = () => {
    coverInputRef.current?.click()
  }

  const handleLogoChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) {
      // For now, create a local URL preview
      // In production, this would upload to the server
      const url = URL.createObjectURL(file)
      updateBranding({ logo_url: url })
    }
  }

  const handleCoverChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (file) {
      const url = URL.createObjectURL(file)
      updateBranding({ cover_photo_url: url })
    }
  }

  const handleRemoveLogo = () => {
    updateBranding({ logo_url: null })
  }

  const handleRemoveCover = () => {
    updateBranding({ cover_photo_url: null })
  }

  // AI Generation handlers
  const handleGenerateLogo = async () => {
    if (!ecosystemId) return

    const initialLogoUrl = logo_url
    setLogoGenerating(true)
    setLogoError(null)
    setLogoExecutionId(null)

    try {
      const response = await api.post(`/api/ecosystems/${ecosystemId}/generate-branding`, {
        image_type: 'logo'
      })

      if (response.data.success) {
        const executionId = response.data.execution_id
        setLogoExecutionId(executionId)

        // Poll execution status
        let attempts = 0
        const maxAttempts = 30 // 60 seconds total (2s * 30)
        const pollInterval = setInterval(async () => {
          attempts++

          try {
            if (executionId) {
              const statusResponse = await api.get(
                `/api/ecosystems/${ecosystemId}/generate-branding/${executionId}/status`
              )

              const status = statusResponse.data.status

              if (status === 'failed') {
                clearInterval(pollInterval)
                setLogoGenerating(false)
                const errorMsg = statusResponse.data.error_message || 'Logo generation failed'
                setLogoError(errorMsg)
                return
              }

              if (status === 'completed') {
                // Execution completed, refresh ecosystem to get new URL
                clearInterval(pollInterval)
                setLogoGenerating(false)
                await refreshEcosystem()
                return
              }
            }
          } catch (error) {
            console.error('[Logo] Error polling:', error)
          }

          if (attempts >= maxAttempts) {
            clearInterval(pollInterval)
            setLogoGenerating(false)
            setLogoError('Generation is taking longer than expected. Please refresh.')
          }
        }, 2000)
      }
    } catch (error: any) {
      console.error('Error generating logo:', error)
      const errorMsg = error.response?.data?.detail || 'Failed to generate logo'
      setLogoError(errorMsg)
      setLogoGenerating(false)
    }
  }

  const handleGenerateCoverPhoto = async () => {
    if (!ecosystemId) return

    setCoverPhotoGenerating(true)
    setCoverPhotoError(null)
    setCoverPhotoExecutionId(null)

    try {
      const response = await api.post(`/api/ecosystems/${ecosystemId}/generate-branding`, {
        image_type: 'cover_photo'
      })

      if (response.data.success) {
        const executionId = response.data.execution_id
        setCoverPhotoExecutionId(executionId)

        // Poll execution status
        let attempts = 0
        const maxAttempts = 30
        const pollInterval = setInterval(async () => {
          attempts++

          try {
            if (executionId) {
              const statusResponse = await api.get(
                `/api/ecosystems/${ecosystemId}/generate-branding/${executionId}/status`
              )

              const status = statusResponse.data.status

              if (status === 'failed') {
                clearInterval(pollInterval)
                setCoverPhotoGenerating(false)
                const errorMsg = statusResponse.data.error_message || 'Cover photo generation failed'
                setCoverPhotoError(errorMsg)
                return
              }

              if (status === 'completed') {
                clearInterval(pollInterval)
                setCoverPhotoGenerating(false)
                await refreshEcosystem()
                return
              }
            }
          } catch (error) {
            console.error('[CoverPhoto] Error polling:', error)
          }

          if (attempts >= maxAttempts) {
            clearInterval(pollInterval)
            setCoverPhotoGenerating(false)
            setCoverPhotoError('Generation is taking longer than expected. Please refresh.')
          }
        }, 2000)
      }
    } catch (error: any) {
      console.error('Error generating cover photo:', error)
      const errorMsg = error.response?.data?.detail || 'Failed to generate cover photo'
      setCoverPhotoError(errorMsg)
      setCoverPhotoGenerating(false)
    }
  }

  const handleColorChange = (colorKey: 'primary' | 'secondary' | 'accent') => (
    e: React.ChangeEvent<HTMLInputElement>
  ) => {
    const value = e.target.value
    updateBranding({
      brand_palette: {
        ...brand_palette,
        [colorKey]: value,
      },
    })
  }

  const handleHexInputChange = (colorKey: 'primary' | 'secondary' | 'accent') => (
    e: React.ChangeEvent<HTMLInputElement>
  ) => {
    let value = e.target.value
    // Ensure it starts with #
    if (!value.startsWith('#')) {
      value = '#' + value
    }
    // Only update if it's a valid hex color
    if (/^#[0-9A-Fa-f]{0,6}$/.test(value)) {
      updateBranding({
        brand_palette: {
          ...brand_palette,
          [colorKey]: value,
        },
      })
    }
  }

  return (
    <SectionContainer>
      {/* Logo Upload */}
      <Box>
        <SubsectionTitle>Logo</SubsectionTitle>

        {/* Error Alert */}
        {logoError && (
          <Alert
            severity="error"
            sx={{ mb: 2, fontSize: '0.8rem' }}
            onClose={() => setLogoError(null)}
          >
            <strong>Generation Failed:</strong> {logoError}
            {logoExecutionId && (
              <Typography variant="caption" display="block" sx={{ mt: 0.5 }}>
                Execution ID: {logoExecutionId}
              </Typography>
            )}
          </Alert>
        )}

        <ImageUploadArea onClick={handleLogoClick} $hasImage={!!logo_url}>
          {logoGenerating && (
            <GeneratingOverlay>
              <CircularProgress size={32} sx={{ color: 'var(--game-primary)' }} />
              <Typography sx={{ fontSize: '0.8rem', color: 'var(--game-text-primary)' }}>
                Generating logo...
              </Typography>
            </GeneratingOverlay>
          )}
          {logo_url ? (
            <>
              <PreviewImage src={logo_url} alt="Logo preview" />
              <ImageOverlay>
                <GameTooltip title="Replace">
                  <ActionButton size="small">
                    <RefreshIcon fontSize="small" />
                  </ActionButton>
                </GameTooltip>
                <GameTooltip title="Remove">
                  <ActionButton
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation()
                      handleRemoveLogo()
                    }}
                  >
                    <DeleteIcon fontSize="small" />
                  </ActionButton>
                </GameTooltip>
              </ImageOverlay>
            </>
          ) : (
            <UploadPlaceholder>
              <ImageIcon sx={{ fontSize: 32, color: 'var(--game-text-muted)' }} />
              <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                Click to upload logo
              </Typography>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', opacity: 0.7 }}>
                Recommended: 200x200px
              </Typography>
            </UploadPlaceholder>
          )}
        </ImageUploadArea>

        <ButtonRow>
          <GameTooltip title={
            !imageGenerationAvailable
              ? "Configure an image generation model first"
              : "Generate logo using AI"
          }>
            <span>
              <StyledButton
                variant="contained"
                size="small"
                color={logoError ? "error" : "primary"}
                onClick={(e) => {
                  e.stopPropagation()
                  handleGenerateLogo()
                }}
                disabled={logoGenerating || !imageGenerationAvailable}
                startIcon={<AIIcon sx={{ fontSize: 14 }} />}
                sx={{
                  background: logoError
                    ? 'var(--game-danger)'
                    : 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-primary-dim) 100%)',
                  color: '#0a0a0f',
                }}
              >
                {logoGenerating ? 'Generating...' : logoError ? 'Retry' : 'AI Generate'}
              </StyledButton>
            </span>
          </GameTooltip>
          <GameTooltip title="Edit AI prompt">
            <IconButton
              size="small"
              onClick={() => setPromptEditorType('logo')}
              sx={{
                color: 'var(--game-text-muted)',
                '&:hover': { color: 'var(--game-primary)' }
              }}
            >
              <EditIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        </ButtonRow>

        <HiddenInput
          ref={logoInputRef}
          type="file"
          accept="image/png,image/jpeg,image/svg+xml"
          onChange={handleLogoChange}
        />
      </Box>

      {/* Cover Photo Upload */}
      <Box>
        <SubsectionTitle>Cover Photo</SubsectionTitle>

        {/* Error Alert */}
        {coverPhotoError && (
          <Alert
            severity="error"
            sx={{ mb: 2, fontSize: '0.8rem' }}
            onClose={() => setCoverPhotoError(null)}
          >
            <strong>Generation Failed:</strong> {coverPhotoError}
            {coverPhotoExecutionId && (
              <Typography variant="caption" display="block" sx={{ mt: 0.5 }}>
                Execution ID: {coverPhotoExecutionId}
              </Typography>
            )}
          </Alert>
        )}

        <ImageUploadArea onClick={handleCoverClick} $hasImage={!!cover_photo_url}>
          {coverPhotoGenerating && (
            <GeneratingOverlay>
              <CircularProgress size={32} sx={{ color: 'var(--game-primary)' }} />
              <Typography sx={{ fontSize: '0.8rem', color: 'var(--game-text-primary)' }}>
                Generating cover photo...
              </Typography>
            </GeneratingOverlay>
          )}
          {cover_photo_url ? (
            <>
              <PreviewImage src={cover_photo_url} alt="Cover preview" />
              <ImageOverlay>
                <GameTooltip title="Replace">
                  <ActionButton size="small">
                    <RefreshIcon fontSize="small" />
                  </ActionButton>
                </GameTooltip>
                <GameTooltip title="Remove">
                  <ActionButton
                    size="small"
                    onClick={(e) => {
                      e.stopPropagation()
                      handleRemoveCover()
                    }}
                  >
                    <DeleteIcon fontSize="small" />
                  </ActionButton>
                </GameTooltip>
              </ImageOverlay>
            </>
          ) : (
            <UploadPlaceholder>
              <ImageIcon sx={{ fontSize: 32, color: 'var(--game-text-muted)' }} />
              <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                Click to upload cover photo
              </Typography>
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', opacity: 0.7 }}>
                Recommended: 1200x400px
              </Typography>
            </UploadPlaceholder>
          )}
        </ImageUploadArea>

        <ButtonRow>
          <GameTooltip title={
            !imageGenerationAvailable
              ? "Configure an image generation model first"
              : "Generate cover photo using AI"
          }>
            <span>
              <StyledButton
                variant="contained"
                size="small"
                color={coverPhotoError ? "error" : "primary"}
                onClick={(e) => {
                  e.stopPropagation()
                  handleGenerateCoverPhoto()
                }}
                disabled={coverPhotoGenerating || !imageGenerationAvailable}
                startIcon={<AIIcon sx={{ fontSize: 14 }} />}
                sx={{
                  background: coverPhotoError
                    ? 'var(--game-danger)'
                    : 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-primary-dim) 100%)',
                  color: '#0a0a0f',
                }}
              >
                {coverPhotoGenerating ? 'Generating...' : coverPhotoError ? 'Retry' : 'AI Generate'}
              </StyledButton>
            </span>
          </GameTooltip>
          <GameTooltip title="Edit AI prompt">
            <IconButton
              size="small"
              onClick={() => setPromptEditorType('cover_photo')}
              sx={{
                color: 'var(--game-text-muted)',
                '&:hover': { color: 'var(--game-primary)' }
              }}
            >
              <EditIcon fontSize="small" />
            </IconButton>
          </GameTooltip>
        </ButtonRow>

        <HiddenInput
          ref={coverInputRef}
          type="file"
          accept="image/png,image/jpeg"
          onChange={handleCoverChange}
        />
      </Box>

      {/* Brand Palette */}
      <Box>
        <SubsectionTitle>Brand Palette</SubsectionTitle>
        <ColorPaletteContainer>
          <ColorRow>
            <ColorLabel>Primary</ColorLabel>
            <ColorInput>
              <ColorPreview
                type="color"
                value={brand_palette.primary}
                onChange={handleColorChange('primary')}
              />
              <HexInput
                size="small"
                value={brand_palette.primary.toUpperCase()}
                onChange={handleHexInputChange('primary')}
                inputProps={{ maxLength: 7 }}
                sx={{ width: '110px' }}
              />
            </ColorInput>
          </ColorRow>

          <ColorRow>
            <ColorLabel>Secondary</ColorLabel>
            <ColorInput>
              <ColorPreview
                type="color"
                value={brand_palette.secondary}
                onChange={handleColorChange('secondary')}
              />
              <HexInput
                size="small"
                value={brand_palette.secondary.toUpperCase()}
                onChange={handleHexInputChange('secondary')}
                inputProps={{ maxLength: 7 }}
                sx={{ width: '110px' }}
              />
            </ColorInput>
          </ColorRow>

          <ColorRow>
            <ColorLabel>Accent</ColorLabel>
            <ColorInput>
              <ColorPreview
                type="color"
                value={brand_palette.accent}
                onChange={handleColorChange('accent')}
              />
              <HexInput
                size="small"
                value={brand_palette.accent.toUpperCase()}
                onChange={handleHexInputChange('accent')}
                inputProps={{ maxLength: 7 }}
                sx={{ width: '110px' }}
              />
            </ColorInput>
          </ColorRow>
        </ColorPaletteContainer>
      </Box>

      {/* Prompt Editor Dialog */}
      {promptEditorType && ecosystemId && (
        <BrandingPromptEditor
          open={!!promptEditorType}
          onClose={() => setPromptEditorType(null)}
          imageType={promptEditorType}
          ecosystemId={ecosystemId}
          ecosystemName={ecosystemName || ''}
          ecosystemDescription={ecosystemDescription || ''}
          onSave={() => setPromptEditorType(null)}
        />
      )}
    </SectionContainer>
  )
}

export default BrandingSection
