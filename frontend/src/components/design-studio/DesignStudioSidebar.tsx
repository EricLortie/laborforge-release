/**
 * Design Studio Sidebar
 *
 * Accordion-style control panel with sections for:
 * - Branding (logo, cover, palette)
 * - Theme (presets, colors, effects)
 * - Agent Visuals (avatars, placeholders)
 * - Audio & Media (visualizer)
 * - AI Generation (style guide)
 */

import React from 'react'
import AIIcon from '@mui/icons-material/AutoAwesome'
import ThemeIcon from '@mui/icons-material/Brush'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import AudioIcon from '@mui/icons-material/GraphicEq'
import BrandingIcon from '@mui/icons-material/Palette'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Accordion,
  AccordionDetails,
  AccordionSummary,
  Box,
  Typography,
  styled
} from '@mui/material'
import { GameAccordion } from '../game'
import type { DesignSection } from '../../types/designStudio'
import { useDesignStudio } from './DesignStudioContext'
import {
  ThemeSection,
  BrandingSection,
  AgentVisualsSection,
  AudioMediaSection,
  AIGenerationSection,
} from './sections'
import { shouldForwardTransientProp } from '../../utils/styled'

// =============================================================================
// SECTION CONFIG
// =============================================================================

interface SectionConfig {
  id: DesignSection
  label: string
  icon: React.ReactNode
  component: React.ComponentType
}

const sections: SectionConfig[] = [
  {
    id: 'branding',
    label: 'Branding',
    icon: <BrandingIcon />,
    component: BrandingSection,
  },
  {
    id: 'theme',
    label: 'Theme',
    icon: <ThemeIcon />,
    component: ThemeSection,
  },
  {
    id: 'agent-visuals',
    label: 'Agent Visuals',
    icon: <AgentIcon />,
    component: AgentVisualsSection,
  },
  {
    id: 'audio-media',
    label: 'Audio & Media',
    icon: <AudioIcon />,
    component: AudioMediaSection,
  },
  {
    id: 'ai-generation',
    label: 'AI Generation',
    icon: <AIIcon />,
    component: AIGenerationSection,
  },
]

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const SidebarContainer = styled(Box)({
  width: 320,
  height: '100%',
  background: 'var(--game-surface-dark)',
  borderRight: '1px solid var(--game-border-subtle)',
  overflowY: 'auto',
  display: 'flex',
  flexDirection: 'column',

  '&::-webkit-scrollbar': {
    width: '6px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'var(--game-surface-dark)',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-medium)',
    borderRadius: '3px',
    '&:hover': {
      background: 'var(--game-border-bright)',
    },
  },
})

const StyledAccordion = styled(Accordion)({
  background: 'transparent',
  boxShadow: 'none',
  '&:before': {
    display: 'none',
  },
  '&.Mui-expanded': {
    margin: 0,
  },
})

const StyledAccordionSummary = styled(AccordionSummary, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $expanded: boolean }>(({ $expanded }) => ({
  minHeight: 48,
  padding: '0 16px',
  borderBottom: '1px solid var(--game-border-subtle)',
  background: $expanded ? 'var(--game-surface-medium)' : 'transparent',
  transition: 'background var(--game-transition-fast) ease',

  '&:hover': {
    background: 'var(--game-surface-medium)',
  },

  '& .MuiAccordionSummary-content': {
    margin: '12px 0',
    display: 'flex',
    alignItems: 'center',
    gap: '12px',
  },

  '& .MuiAccordionSummary-expandIconWrapper': {
    color: 'var(--game-text-muted)',
    '&.Mui-expanded': {
      color: 'var(--game-primary)',
    },
  },
}))

const SectionIcon = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $expanded: boolean }>(({ $expanded }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: 32,
  height: 32,
  borderRadius: 'var(--game-radius-sm)',
  background: $expanded ? 'var(--game-primary-glow)' : 'var(--game-surface-light)',
  color: $expanded ? 'var(--game-primary)' : 'var(--game-text-muted)',
  transition: 'all var(--game-transition-fast) ease',

  '& svg': {
    fontSize: 18,
  },
}))

const SectionLabel = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $expanded: boolean }>(({ $expanded }) => ({
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.875rem',
  fontWeight: 600,
  letterSpacing: '0.02em',
  color: $expanded ? 'var(--game-text-primary)' : 'var(--game-text-secondary)',
  textTransform: 'uppercase',
}))

const StyledAccordionDetails = styled(AccordionDetails)({
  padding: 0,
  background: 'var(--game-surface-dark)',
  borderBottom: '1px solid var(--game-border-subtle)',
})

// =============================================================================
// COMPONENT
// =============================================================================

export function DesignStudioSidebar() {
  const { activeSection, setActiveSection } = useDesignStudio()

  const handleChange = (section: DesignSection) => (_: React.SyntheticEvent, isExpanded: boolean) => {
    setActiveSection(isExpanded ? section : null)
  }

  return (
    <SidebarContainer>
      {sections.map(({ id, label, icon, component: SectionComponent }) => {
        const isExpanded = activeSection === id

        return (
          <StyledAccordion
            key={id}
            expanded={isExpanded}
            onChange={handleChange(id)}
            disableGutters
          >
            <StyledAccordionSummary
              expandIcon={<ExpandMoreIcon />}
              $expanded={isExpanded}
            >
              <SectionIcon $expanded={isExpanded}>
                {icon}
              </SectionIcon>
              <SectionLabel $expanded={isExpanded}>
                {label}
              </SectionLabel>
            </StyledAccordionSummary>
            <StyledAccordionDetails>
              <SectionComponent />
            </StyledAccordionDetails>
          </StyledAccordion>
        )
      })}
    </SidebarContainer>
  )
}

export default DesignStudioSidebar
