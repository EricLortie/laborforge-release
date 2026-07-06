/**
 * Design Studio Preview
 *
 * Preview container that shows live updates of theme changes.
 * Supports multiple preview modes via tabs:
 * - Page Preview: Full ecosystem page mockup
 * - Components: Grid of UI components
 * - Agent Card: Single agent card preview
 * - Audio: Audio visualizer preview
 */

import React, { useEffect, useRef } from 'react'
import AddIcon from '@mui/icons-material/Add'
import CheckIcon from '@mui/icons-material/Check'
import AudioIcon from '@mui/icons-material/GraphicEq'
import ComponentsIcon from '@mui/icons-material/GridView'
import InfoIcon from '@mui/icons-material/Info'
import AgentIcon from '@mui/icons-material/SmartToy'
import WarningIcon from '@mui/icons-material/Warning'
import PageIcon from '@mui/icons-material/Web'
import { Avatar, Box, Tab, Tabs, Typography, styled } from '@mui/material'
import type { PreviewTab } from '../../types/designStudio'
import { useDesignStudio } from './DesignStudioContext'
import { shouldForwardTransientProp } from '../../utils/styled'

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const PreviewContainer = styled(Box)({
  flex: 1,
  display: 'flex',
  flexDirection: 'column',
  background: 'var(--game-surface-dark)',
  overflow: 'hidden',
})

const PreviewHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '8px 16px',
  borderBottom: '1px solid var(--game-border-subtle)',
  background: 'var(--game-surface-medium)',
})

const StyledTabs = styled(Tabs)({
  minHeight: 40,

  '& .MuiTabs-indicator': {
    backgroundColor: 'var(--game-primary)',
    height: 2,
  },
})

const StyledTab = styled(Tab)({
  minHeight: 40,
  minWidth: 'auto',
  padding: '8px 16px',
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.75rem',
  fontWeight: 600,
  letterSpacing: '0.05em',
  textTransform: 'uppercase',
  color: 'var(--game-text-muted)',

  '&.Mui-selected': {
    color: 'var(--game-primary)',
  },

  '& .MuiTab-iconWrapper': {
    marginRight: 6,
    fontSize: 16,
  },
})

const PreviewContent = styled(Box)({
  flex: 1,
  overflow: 'auto',
  position: 'relative',
})

const PreviewFrame = styled(Box)({
  position: 'absolute',
  inset: 0,
  padding: 24,
  overflow: 'auto',

  '&::-webkit-scrollbar': {
    width: '8px',
    height: '8px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'var(--game-surface-dark)',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-medium)',
    borderRadius: '4px',
    '&:hover': {
      background: 'var(--game-border-bright)',
    },
  },
})

// =============================================================================
// PREVIEW STYLED COMPONENTS
// =============================================================================

const PreviewCard = styled(Box)({
  background: 'var(--game-surface-medium)',
  border: '1px solid var(--game-border-subtle)',
  borderRadius: 'var(--game-radius-md)',
  padding: 'var(--game-space-lg)',
  transition: 'all 0.2s ease',

  '&:hover': {
    borderColor: 'var(--game-primary)',
    boxShadow: '0 0 20px var(--game-primary-glow)',
  },
})

const PreviewButton = styled('button', {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $variant?: 'primary' | 'secondary' | 'ghost' }>(
  ({ $variant = 'primary' }) => ({
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: '8px',
    height: '40px',
    padding: '0 20px',
    fontSize: '0.875rem',
    fontWeight: 600,
    fontFamily: 'var(--game-font-heading)',
    textTransform: 'uppercase',
    letterSpacing: '0.08em',
    borderRadius: 'var(--game-radius-sm)',
    cursor: 'pointer',
    transition: 'all 0.2s ease',
    outline: 'none',
    border: 'none',

    ...($variant === 'primary' && {
      background: 'linear-gradient(135deg, var(--game-primary) 0%, var(--game-primary-dim) 100%)',
      color: '#0a0a0f',
      boxShadow: '0 0 20px var(--game-primary-glow)',
      '&:hover': {
        transform: 'translateY(-2px)',
        boxShadow: '0 0 30px var(--game-primary-glow)',
      },
    }),

    ...($variant === 'secondary' && {
      background: 'transparent',
      color: 'var(--game-primary)',
      border: '2px solid var(--game-primary)',
      '&:hover': {
        background: 'var(--game-primary-glow)',
      },
    }),

    ...($variant === 'ghost' && {
      background: 'transparent',
      color: 'var(--game-text-secondary)',
      '&:hover': {
        background: 'rgba(255, 255, 255, 0.05)',
        color: 'var(--game-text-primary)',
      },
    }),
  })
)

const PreviewInput = styled('input')({
  width: '100%',
  height: '40px',
  padding: '0 14px',
  fontSize: '0.875rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-primary)',
  background: 'var(--game-surface-medium)',
  border: '1px solid var(--game-border-medium)',
  borderRadius: 'var(--game-radius-sm)',
  outline: 'none',
  transition: 'all 0.2s ease',

  '&::placeholder': {
    color: 'var(--game-text-muted)',
  },

  '&:hover': {
    borderColor: 'var(--game-border-bright)',
  },

  '&:focus': {
    borderColor: 'var(--game-primary)',
    boxShadow: '0 0 12px var(--game-primary-glow)',
  },
})

const PreviewAlert = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $severity: 'info' | 'success' | 'warning' | 'error' }>(
  ({ $severity }) => {
    const colorMap = {
      info: 'var(--game-info)',
      success: 'var(--game-success)',
      warning: 'var(--game-warning)',
      error: 'var(--game-danger)',
    }
    const color = colorMap[$severity]

    return {
      display: 'flex',
      alignItems: 'center',
      gap: '12px',
      padding: 'var(--game-space-md)',
      background: `${color}15`,
      border: `1px solid ${color}40`,
      borderRadius: 'var(--game-radius-sm)',
      color: color,
      fontSize: '0.875rem',
    }
  }
)

const PreviewBadge = styled(Box)({
  display: 'inline-flex',
  alignItems: 'center',
  padding: '4px 12px',
  fontSize: '0.75rem',
  fontWeight: 600,
  fontFamily: 'var(--game-font-heading)',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  background: 'var(--game-primary-glow)',
  color: 'var(--game-primary)',
  borderRadius: 'var(--game-radius-xs)',
  border: '1px solid var(--game-primary)',
})

const PreviewSection = styled(Box)({
  marginBottom: 'var(--game-space-xl)',
})

const PreviewSectionTitle = styled(Typography)({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.75rem',
  fontWeight: 600,
  letterSpacing: '0.1em',
  textTransform: 'uppercase',
  color: 'var(--game-text-muted)',
  marginBottom: 'var(--game-space-md)',
})

const PreviewGrid = styled(Box)({
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))',
  gap: 'var(--game-space-md)',
})

const AgentCardPreview = styled(Box)({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  gap: 'var(--game-space-md)',
  padding: 'var(--game-space-xl)',
  background: 'var(--game-surface-medium)',
  border: '1px solid var(--game-border-subtle)',
  borderRadius: 'var(--game-radius-lg)',
  maxWidth: '280px',
  margin: '0 auto',
})

const AgentAvatar = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $borderStyle: string; $borderColor: string; $borderWidth: number }>(
  ({ $borderStyle, $borderColor, $borderWidth }) => ({
    width: '120px',
    height: '120px',
    borderRadius: '50%',
    background: 'var(--game-surface-light)',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    position: 'relative',

    ...($borderStyle === 'solid' && {
      border: `${$borderWidth}px solid ${$borderColor}`,
    }),

    ...($borderStyle === 'glow' && {
      border: `${$borderWidth}px solid ${$borderColor}`,
      boxShadow: `0 0 20px ${$borderColor}60, 0 0 40px ${$borderColor}30`,
    }),

    ...($borderStyle === 'animated' && {
      border: `${$borderWidth}px solid ${$borderColor}`,
      boxShadow: `0 0 20px ${$borderColor}60`,
      animation: 'borderPulse 2s ease-in-out infinite',
    }),

    '@keyframes borderPulse': {
      '0%, 100%': {
        boxShadow: `0 0 20px ${$borderColor}60`,
      },
      '50%': {
        boxShadow: `0 0 40px ${$borderColor}80, 0 0 60px ${$borderColor}40`,
      },
    },
  })
)

const StatusDot = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $status: 'online' | 'typing' | 'away' }>(({ $status }) => ({
  position: 'absolute',
  bottom: '8px',
  right: '8px',
  width: '16px',
  height: '16px',
  borderRadius: '50%',
  border: '2px solid var(--game-surface-medium)',
  background:
    $status === 'online'
      ? 'var(--game-success)'
      : $status === 'typing'
        ? 'var(--game-warning)'
        : 'var(--game-text-muted)',

  ...($status === 'typing' && {
    animation: 'typingPulse 1.5s ease-in-out infinite',
  }),

  '@keyframes typingPulse': {
    '0%, 100%': { opacity: 1 },
    '50%': { opacity: 0.5 },
  },
}))

const AudioVisualizerPreview = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $colorMode: string; $startColor: string; $endColor?: string }>(
  ({ $colorMode, $startColor, $endColor }) => ({
    display: 'flex',
    alignItems: 'flex-end',
    justifyContent: 'center',
    gap: '4px',
    height: '120px',
    padding: 'var(--game-space-lg)',
    background: 'var(--game-surface-dark)',
    borderRadius: 'var(--game-radius-md)',
    border: '1px solid var(--game-border-subtle)',

    '& .bar': {
      width: '8px',
      borderRadius: '4px',
      animation: 'barBounce 0.5s ease-in-out infinite',
      background:
        $colorMode === 'gradient' && $endColor
          ? `linear-gradient(to top, ${$startColor}, ${$endColor})`
          : $colorMode === 'rainbow'
            ? 'linear-gradient(to top, #ff0000, #ff7f00, #ffff00, #00ff00, #0000ff, #8b00ff)'
            : $startColor,

      ...($colorMode === 'theme' && {
        background: 'linear-gradient(to top, var(--game-primary), var(--game-secondary))',
      }),
    },

    '@keyframes barBounce': {
      '0%, 100%': {
        transform: 'scaleY(0.3)',
      },
      '50%': {
        transform: 'scaleY(1)',
      },
    },
  })
)

// =============================================================================
// TAB CONFIG
// =============================================================================

interface TabConfig {
  id: PreviewTab
  label: string
  icon: React.ReactElement
}

const tabs: TabConfig[] = [
  { id: 'page', label: 'Page', icon: <PageIcon /> },
  { id: 'components', label: 'Components', icon: <ComponentsIcon /> },
  { id: 'agent', label: 'Agent', icon: <AgentIcon /> },
  { id: 'audio', label: 'Audio', icon: <AudioIcon /> },
]

// =============================================================================
// PREVIEW CONTENT COMPONENTS
// =============================================================================

function PagePreview() {
  const { draft } = useDesignStudio()
  const branding = draft.branding || { logo_url: null, cover_photo_url: null }

  return (
    <Box>
      {/* Header mockup */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          mb: 3,
          pb: 2,
          borderBottom: '1px solid var(--game-border-subtle)',
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          {branding.logo_url ? (
            <Box
              component="img"
              src={branding.logo_url}
              alt="Logo"
              sx={{ height: 32, width: 'auto', objectFit: 'contain' }}
            />
          ) : (
            <Box
              sx={{
                width: 32,
                height: 32,
                borderRadius: 'var(--game-radius-sm)',
                background: 'var(--game-primary-glow)',
                border: '1px solid var(--game-primary)',
              }}
            />
          )}
          <Typography
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontSize: '1rem',
              fontWeight: 600,
              color: 'var(--game-text-primary)',
            }}
          >
            Ecosystem Preview
          </Typography>
        </Box>
        <PreviewButton $variant="primary" style={{ height: 32, padding: '0 16px', fontSize: '0.75rem' }}>
          <AddIcon sx={{ fontSize: 16 }} />
          New
        </PreviewButton>
      </Box>

      {/* Hero section with cover photo */}
      {branding.cover_photo_url && (
        <Box
          sx={{
            mb: 3,
            height: 120,
            borderRadius: 'var(--game-radius-md)',
            overflow: 'hidden',
            background: `url(${branding.cover_photo_url}) center/cover`,
          }}
        />
      )}

      {/* Cards grid */}
      <PreviewGrid>
        <PreviewCard>
          <Typography
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontSize: '0.875rem',
              fontWeight: 600,
              color: 'var(--game-text-primary)',
              mb: 1,
            }}
          >
            Agent Alpha
          </Typography>
          <Typography
            sx={{
              fontSize: '0.75rem',
              color: 'var(--game-text-muted)',
              mb: 2,
            }}
          >
            Research specialist with advanced analysis capabilities
          </Typography>
          <PreviewBadge>Active</PreviewBadge>
        </PreviewCard>

        <PreviewCard>
          <Typography
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontSize: '0.875rem',
              fontWeight: 600,
              color: 'var(--game-text-primary)',
              mb: 1,
            }}
          >
            Workflow Beta
          </Typography>
          <Typography
            sx={{
              fontSize: '0.75rem',
              color: 'var(--game-text-muted)',
              mb: 2,
            }}
          >
            Automated pipeline for content processing
          </Typography>
          <PreviewBadge>Running</PreviewBadge>
        </PreviewCard>

        <PreviewCard>
          <Typography
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontSize: '0.875rem',
              fontWeight: 600,
              color: 'var(--game-text-primary)',
              mb: 1,
            }}
          >
            Project Gamma
          </Typography>
          <Typography
            sx={{
              fontSize: '0.75rem',
              color: 'var(--game-text-muted)',
              mb: 2,
            }}
          >
            Multi-agent collaboration workspace
          </Typography>
          <PreviewBadge>Draft</PreviewBadge>
        </PreviewCard>
      </PreviewGrid>
    </Box>
  )
}

function ComponentsPreview() {
  return (
    <Box>
      {/* Buttons */}
      <PreviewSection>
        <PreviewSectionTitle>Buttons</PreviewSectionTitle>
        <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center' }}>
          <PreviewButton $variant="primary">
            <CheckIcon sx={{ fontSize: 18 }} />
            Primary
          </PreviewButton>
          <PreviewButton $variant="secondary">Secondary</PreviewButton>
          <PreviewButton $variant="ghost">Ghost</PreviewButton>
        </Box>
      </PreviewSection>

      {/* Inputs & Form Controls */}
      <PreviewSection>
        <PreviewSectionTitle>Form Controls</PreviewSectionTitle>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }}>
            <PreviewInput placeholder="Text input..." style={{ maxWidth: 200 }} />
            <PreviewInput placeholder="Search..." style={{ maxWidth: 200 }} />
          </Box>
          {/* Switches/Toggles */}
          <Box sx={{ display: 'flex', gap: 3, alignItems: 'center' }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Box
                sx={{
                  width: 44,
                  height: 24,
                  borderRadius: 12,
                  background: 'var(--game-primary)',
                  position: 'relative',
                  cursor: 'pointer',
                }}
              >
                <Box
                  sx={{
                    width: 18,
                    height: 18,
                    borderRadius: '50%',
                    background: '#fff',
                    position: 'absolute',
                    top: 3,
                    right: 3,
                    boxShadow: '0 2px 4px rgba(0,0,0,0.2)',
                  }}
                />
              </Box>
              <Typography sx={{ fontSize: '0.8rem', color: 'var(--game-text-secondary)' }}>
                Enabled
              </Typography>
            </Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Box
                sx={{
                  width: 44,
                  height: 24,
                  borderRadius: 12,
                  background: 'var(--game-border-medium)',
                  position: 'relative',
                  cursor: 'pointer',
                }}
              >
                <Box
                  sx={{
                    width: 18,
                    height: 18,
                    borderRadius: '50%',
                    background: 'var(--game-text-muted)',
                    position: 'absolute',
                    top: 3,
                    left: 3,
                  }}
                />
              </Box>
              <Typography sx={{ fontSize: '0.8rem', color: 'var(--game-text-muted)' }}>
                Disabled
              </Typography>
            </Box>
          </Box>
          {/* Checkboxes */}
          <Box sx={{ display: 'flex', gap: 3 }}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Box
                sx={{
                  width: 20,
                  height: 20,
                  borderRadius: 4,
                  background: 'var(--game-primary)',
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <CheckIcon sx={{ fontSize: 14, color: '#0a0a0f' }} />
              </Box>
              <Typography sx={{ fontSize: '0.8rem', color: 'var(--game-text-secondary)' }}>
                Checked
              </Typography>
            </Box>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <Box
                sx={{
                  width: 20,
                  height: 20,
                  borderRadius: 4,
                  border: '2px solid var(--game-border-medium)',
                  background: 'transparent',
                }}
              />
              <Typography sx={{ fontSize: '0.8rem', color: 'var(--game-text-muted)' }}>
                Unchecked
              </Typography>
            </Box>
          </Box>
        </Box>
      </PreviewSection>

      {/* Progress Bars */}
      <PreviewSection>
        <PreviewSectionTitle>Progress</PreviewSectionTitle>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <Box>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 0.5 }}>
              <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-text-muted)' }}>
                Processing
              </Typography>
              <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-primary)' }}>
                75%
              </Typography>
            </Box>
            <Box
              sx={{
                height: 8,
                borderRadius: 4,
                background: 'var(--game-surface-light)',
                overflow: 'hidden',
              }}
            >
              <Box
                sx={{
                  width: '75%',
                  height: '100%',
                  background: 'linear-gradient(90deg, var(--game-primary) 0%, var(--game-primary-dim) 100%)',
                  borderRadius: 4,
                  boxShadow: '0 0 10px var(--game-primary-glow)',
                }}
              />
            </Box>
          </Box>
          <Box>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 0.5 }}>
              <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-text-muted)' }}>
                Loading
              </Typography>
              <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-success)' }}>
                100%
              </Typography>
            </Box>
            <Box
              sx={{
                height: 8,
                borderRadius: 4,
                background: 'var(--game-surface-light)',
                overflow: 'hidden',
              }}
            >
              <Box
                sx={{
                  width: '100%',
                  height: '100%',
                  background: 'linear-gradient(90deg, var(--game-success) 0%, var(--game-success-dim, var(--game-success)) 100%)',
                  borderRadius: 4,
                }}
              />
            </Box>
          </Box>
        </Box>
      </PreviewSection>

      {/* Cards */}
      <PreviewSection>
        <PreviewSectionTitle>Cards</PreviewSectionTitle>
        <PreviewGrid>
          <PreviewCard>
            <Typography
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontSize: '0.875rem',
                fontWeight: 600,
                color: 'var(--game-text-primary)',
                mb: 1,
              }}
            >
              Card Title
            </Typography>
            <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-text-muted)' }}>
              Card content with muted text styling.
            </Typography>
          </PreviewCard>
          <PreviewCard>
            <Typography
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontSize: '0.875rem',
                fontWeight: 600,
                color: 'var(--game-text-primary)',
                mb: 1,
              }}
            >
              Interactive Card
            </Typography>
            <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-text-muted)' }}>
              Hover to see the glow effect.
            </Typography>
          </PreviewCard>
        </PreviewGrid>
      </PreviewSection>

      {/* Metric Cards */}
      <PreviewSection>
        <PreviewSectionTitle>Metrics</PreviewSectionTitle>
        <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }}>
          <Box
            sx={{
              padding: 'var(--game-space-md)',
              background: 'var(--game-surface-medium)',
              borderRadius: 'var(--game-radius-md)',
              border: '1px solid var(--game-border-subtle)',
              minWidth: 120,
            }}
          >
            <Typography
              sx={{
                fontSize: '0.7rem',
                color: 'var(--game-text-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.1em',
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              Total Agents
            </Typography>
            <Typography
              sx={{
                fontSize: '1.5rem',
                fontWeight: 700,
                color: 'var(--game-primary)',
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              24
            </Typography>
            <Typography sx={{ fontSize: '0.7rem', color: 'var(--game-success)' }}>
              +12% from last week
            </Typography>
          </Box>
          <Box
            sx={{
              padding: 'var(--game-space-md)',
              background: 'var(--game-surface-medium)',
              borderRadius: 'var(--game-radius-md)',
              border: '1px solid var(--game-border-subtle)',
              minWidth: 120,
            }}
          >
            <Typography
              sx={{
                fontSize: '0.7rem',
                color: 'var(--game-text-muted)',
                textTransform: 'uppercase',
                letterSpacing: '0.1em',
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              Executions
            </Typography>
            <Typography
              sx={{
                fontSize: '1.5rem',
                fontWeight: 700,
                color: 'var(--game-secondary)',
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              1,842
            </Typography>
            <Typography sx={{ fontSize: '0.7rem', color: 'var(--game-text-muted)' }}>
              This month
            </Typography>
          </Box>
        </Box>
      </PreviewSection>

      {/* Tabs */}
      <PreviewSection>
        <PreviewSectionTitle>Tabs</PreviewSectionTitle>
        <Box
          sx={{
            display: 'flex',
            borderBottom: '1px solid var(--game-border-subtle)',
          }}
        >
          <Box
            sx={{
              padding: '8px 16px',
              color: 'var(--game-primary)',
              borderBottom: '2px solid var(--game-primary)',
              fontFamily: 'var(--game-font-heading)',
              fontSize: '0.8rem',
              fontWeight: 600,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
            }}
          >
            Overview
          </Box>
          <Box
            sx={{
              padding: '8px 16px',
              color: 'var(--game-text-muted)',
              fontFamily: 'var(--game-font-heading)',
              fontSize: '0.8rem',
              fontWeight: 600,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              cursor: 'pointer',
              '&:hover': { color: 'var(--game-text-secondary)' },
            }}
          >
            Details
          </Box>
          <Box
            sx={{
              padding: '8px 16px',
              color: 'var(--game-text-muted)',
              fontFamily: 'var(--game-font-heading)',
              fontSize: '0.8rem',
              fontWeight: 600,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              cursor: 'pointer',
              '&:hover': { color: 'var(--game-text-secondary)' },
            }}
          >
            Settings
          </Box>
        </Box>
      </PreviewSection>

      {/* Alerts */}
      <PreviewSection>
        <PreviewSectionTitle>Alerts</PreviewSectionTitle>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
          <PreviewAlert $severity="info">
            <InfoIcon sx={{ fontSize: 20 }} />
            This is an info message
          </PreviewAlert>
          <PreviewAlert $severity="success">
            <CheckIcon sx={{ fontSize: 20 }} />
            Operation completed successfully
          </PreviewAlert>
          <PreviewAlert $severity="warning">
            <WarningIcon sx={{ fontSize: 20 }} />
            Please review before continuing
          </PreviewAlert>
        </Box>
      </PreviewSection>

      {/* Badges */}
      <PreviewSection>
        <PreviewSectionTitle>Badges</PreviewSectionTitle>
        <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap' }}>
          <PreviewBadge>Active</PreviewBadge>
          <PreviewBadge>New</PreviewBadge>
          <PreviewBadge>Featured</PreviewBadge>
          <Box
            sx={{
              display: 'inline-flex',
              alignItems: 'center',
              padding: '4px 12px',
              fontSize: '0.75rem',
              fontWeight: 600,
              fontFamily: 'var(--game-font-heading)',
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              background: 'var(--game-success)20',
              color: 'var(--game-success)',
              borderRadius: 'var(--game-radius-xs)',
              border: '1px solid var(--game-success)',
            }}
          >
            Success
          </Box>
          <Box
            sx={{
              display: 'inline-flex',
              alignItems: 'center',
              padding: '4px 12px',
              fontSize: '0.75rem',
              fontWeight: 600,
              fontFamily: 'var(--game-font-heading)',
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              background: 'var(--game-warning)20',
              color: 'var(--game-warning)',
              borderRadius: 'var(--game-radius-xs)',
              border: '1px solid var(--game-warning)',
            }}
          >
            Warning
          </Box>
          <Box
            sx={{
              display: 'inline-flex',
              alignItems: 'center',
              padding: '4px 12px',
              fontSize: '0.75rem',
              fontWeight: 600,
              fontFamily: 'var(--game-font-heading)',
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              background: 'var(--game-danger)20',
              color: 'var(--game-danger)',
              borderRadius: 'var(--game-radius-xs)',
              border: '1px solid var(--game-danger)',
            }}
          >
            Error
          </Box>
        </Box>
      </PreviewSection>

      {/* Typography */}
      <PreviewSection>
        <PreviewSectionTitle>Typography</PreviewSectionTitle>
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
          <Typography
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontSize: '1.25rem',
              fontWeight: 700,
              color: 'var(--game-text-primary)',
            }}
          >
            Heading Text
          </Typography>
          <Typography
            sx={{
              fontFamily: 'var(--game-font-body)',
              fontSize: '0.875rem',
              color: 'var(--game-text-secondary)',
            }}
          >
            Body text with secondary color styling for paragraphs and descriptions.
          </Typography>
          <Typography
            sx={{
              fontFamily: 'var(--game-font-body)',
              fontSize: '0.75rem',
              color: 'var(--game-text-muted)',
            }}
          >
            Muted caption text for less important information.
          </Typography>
          <Typography
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontSize: '0.75rem',
              fontWeight: 600,
              color: 'var(--game-primary)',
              textTransform: 'uppercase',
              letterSpacing: '0.1em',
            }}
          >
            Label Text
          </Typography>
        </Box>
      </PreviewSection>
    </Box>
  )
}

function AgentPreview() {
  const { draft } = useDesignStudio()
  const agentVisuals = draft.agent_visuals || {}
  const default_avatar = agentVisuals.default_avatar || { type: 'image', generation_style: 'anime', placeholder_effect: 'shimmer' }
  const avatar_border = agentVisuals.avatar_border || { style: 'glow', color: 'primary', width: 2 }
  const status_indicators = agentVisuals.status_indicators || { show_online: true, show_typing: true, show_activity: true }

  // Resolve border color
  const borderColor =
    avatar_border.color === 'primary'
      ? 'var(--game-primary)'
      : avatar_border.color === 'secondary'
        ? 'var(--game-secondary)'
        : avatar_border.color

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3 }}>
      <PreviewSectionTitle sx={{ textAlign: 'center' }}>Agent Card Preview</PreviewSectionTitle>

      <AgentCardPreview>
        <AgentAvatar
          $borderStyle={avatar_border.style}
          $borderColor={borderColor}
          $borderWidth={avatar_border.width}
        >
          <AgentIcon sx={{ fontSize: 48, color: 'var(--game-text-muted)' }} />
          {status_indicators.show_online && <StatusDot $status="online" />}
        </AgentAvatar>

        <Typography
          sx={{
            fontFamily: 'var(--game-font-heading)',
            fontSize: '1.125rem',
            fontWeight: 600,
            color: 'var(--game-text-primary)',
            textAlign: 'center',
          }}
        >
          Agent Name
        </Typography>

        <Typography
          sx={{
            fontSize: '0.875rem',
            color: 'var(--game-text-muted)',
            textAlign: 'center',
          }}
        >
          Research & Analysis Specialist
        </Typography>

        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', justifyContent: 'center' }}>
          <PreviewBadge>AI Agent</PreviewBadge>
          {status_indicators.show_activity && (
            <Box
              sx={{
                display: 'inline-flex',
                alignItems: 'center',
                gap: '6px',
                padding: '4px 12px',
                fontSize: '0.75rem',
                color: 'var(--game-success)',
                background: 'var(--game-success)15',
                borderRadius: 'var(--game-radius-xs)',
              }}
            >
              <Box
                sx={{
                  width: 6,
                  height: 6,
                  borderRadius: '50%',
                  background: 'var(--game-success)',
                }}
              />
              Active
            </Box>
          )}
        </Box>

        <Box sx={{ display: 'flex', gap: 2, mt: 1 }}>
          <PreviewButton $variant="primary" style={{ height: 36, padding: '0 16px', fontSize: '0.75rem' }}>
            Chat
          </PreviewButton>
          <PreviewButton $variant="secondary" style={{ height: 36, padding: '0 16px', fontSize: '0.75rem' }}>
            Profile
          </PreviewButton>
        </Box>
      </AgentCardPreview>

      {/* Status indicators preview */}
      {(status_indicators.show_online || status_indicators.show_typing) && (
        <Box sx={{ display: 'flex', gap: 3, mt: 2 }}>
          {status_indicators.show_online && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <StatusDot $status="online" sx={{ position: 'relative', bottom: 0, right: 0 }} />
              <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-text-muted)' }}>Online</Typography>
            </Box>
          )}
          {status_indicators.show_typing && (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
              <StatusDot $status="typing" sx={{ position: 'relative', bottom: 0, right: 0 }} />
              <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-text-muted)' }}>Typing</Typography>
            </Box>
          )}
        </Box>
      )}
    </Box>
  )
}

function AudioPreview() {
  const { draft } = useDesignStudio()
  const audioVisualizer = draft.audio_visualizer || {}
  const type = audioVisualizer.type || 'bars'
  const colors = audioVisualizer.colors || { mode: 'solid', start: '#7dcfff' }
  const effects = audioVisualizer.effects || { reactive_glow: false, beat_pulse: false, mirror_mode: false }

  // Generate bars for visualization
  const barCount = 24
  const bars = Array.from({ length: barCount }, (_, i) => {
    const delay = i * 0.05
    return (
      <Box
        key={i}
        className="bar"
        sx={{
          height: '100%',
          animationDelay: `${delay}s`,
          ...(effects.reactive_glow && {
            boxShadow: `0 0 10px ${colors.start}60`,
          }),
          ...(effects.mirror_mode && i >= barCount / 2 && {
            animationDelay: `${(barCount - i - 1) * 0.05}s`,
          }),
        }}
      />
    )
  })

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 3 }}>
      <PreviewSectionTitle sx={{ textAlign: 'center' }}>Audio Visualizer Preview</PreviewSectionTitle>

      <Typography sx={{ fontSize: '0.875rem', color: 'var(--game-text-muted)', textAlign: 'center' }}>
        Type: {type.charAt(0).toUpperCase() + type.slice(1)} | Mode: {colors.mode}
      </Typography>

      <AudioVisualizerPreview
        $colorMode={colors.mode}
        $startColor={colors.start}
        $endColor={colors.end}
        sx={{
          width: '100%',
          maxWidth: 400,
          ...(effects.beat_pulse && {
            animation: 'containerPulse 0.5s ease-in-out infinite',
            '@keyframes containerPulse': {
              '0%, 100%': { transform: 'scale(1)' },
              '50%': { transform: 'scale(1.02)' },
            },
          }),
        }}
      >
        {bars}
      </AudioVisualizerPreview>

      {/* Effects status */}
      <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', justifyContent: 'center' }}>
        {effects.reactive_glow && (
          <PreviewBadge>Reactive Glow</PreviewBadge>
        )}
        {effects.beat_pulse && (
          <PreviewBadge>Beat Pulse</PreviewBadge>
        )}
        {effects.mirror_mode && (
          <PreviewBadge>Mirror Mode</PreviewBadge>
        )}
      </Box>

      {/* Color preview */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
        <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-text-muted)' }}>Colors:</Typography>
        <Box
          sx={{
            width: 24,
            height: 24,
            borderRadius: 4,
            background: colors.start,
            border: '1px solid var(--game-border-medium)',
          }}
        />
        {colors.mode === 'gradient' && colors.end && (
          <>
            <Typography sx={{ fontSize: '0.75rem', color: 'var(--game-text-muted)' }}>→</Typography>
            <Box
              sx={{
                width: 24,
                height: 24,
                borderRadius: 4,
                background: colors.end,
                border: '1px solid var(--game-border-medium)',
              }}
            />
          </>
        )}
      </Box>
    </Box>
  )
}

// =============================================================================
// COMPONENT
// =============================================================================

export function DesignStudioPreview() {
  const { previewTab, setPreviewTab, cssVariables } = useDesignStudio()
  const previewRef = useRef<HTMLDivElement>(null)

  // Apply CSS variables to preview frame
  useEffect(() => {
    if (previewRef.current) {
      Object.entries(cssVariables).forEach(([key, value]) => {
        previewRef.current!.style.setProperty(key, value)
      })
    }
  }, [cssVariables])

  const handleTabChange = (_: React.SyntheticEvent, newValue: PreviewTab) => {
    setPreviewTab(newValue)
  }

  const renderPreviewContent = () => {
    switch (previewTab) {
      case 'page':
        return <PagePreview />
      case 'components':
        return <ComponentsPreview />
      case 'agent':
        return <AgentPreview />
      case 'audio':
        return <AudioPreview />
      default:
        return <PagePreview />
    }
  }

  return (
    <PreviewContainer>
      <PreviewHeader>
        <StyledTabs value={previewTab} onChange={handleTabChange}>
          {tabs.map(({ id, label, icon }) => (
            <StyledTab
              key={id}
              value={id}
              label={label}
              icon={icon}
              iconPosition="start"
            />
          ))}
        </StyledTabs>
      </PreviewHeader>

      <PreviewContent>
        <PreviewFrame ref={previewRef}>
          {renderPreviewContent()}
        </PreviewFrame>
      </PreviewContent>
    </PreviewContainer>
  )
}

export default DesignStudioPreview
