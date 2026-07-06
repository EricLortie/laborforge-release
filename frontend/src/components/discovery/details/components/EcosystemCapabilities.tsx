import React from 'react'
import AnalyticsIcon from '@mui/icons-material/Analytics'
import AutoIcon from '@mui/icons-material/AutoAwesome'
import ToolIcon from '@mui/icons-material/Build'
import CodeIcon from '@mui/icons-material/Code'
import CreateIcon from '@mui/icons-material/Create'
import WebIcon from '@mui/icons-material/Language'
import AIIcon from '@mui/icons-material/Memory'
import ThinkIcon from '@mui/icons-material/Psychology'
import SearchIcon from '@mui/icons-material/Search'
import DataIcon from '@mui/icons-material/Storage'
import { Box, Typography } from '@mui/material'
import { GameCard, GameTooltip } from '../../../game'
import { ecosystemDetailSectionInlineTitleSx } from '../detailSectionStyles'

interface EcosystemCapabilitiesProps {
  capabilities: string[]
}

// Map capability keywords to icons
function getCapabilityIcon(capability: string): React.ReactNode {
  const lower = capability.toLowerCase()

  if (lower.includes('code') || lower.includes('programming') || lower.includes('develop')) {
    return <CodeIcon sx={{ fontSize: 18 }} />
  }
  if (lower.includes('search') || lower.includes('research') || lower.includes('find')) {
    return <SearchIcon sx={{ fontSize: 18 }} />
  }
  if (lower.includes('creat') || lower.includes('writ') || lower.includes('generat')) {
    return <CreateIcon sx={{ fontSize: 18 }} />
  }
  if (lower.includes('analy') || lower.includes('insight') || lower.includes('metric')) {
    return <AnalyticsIcon sx={{ fontSize: 18 }} />
  }
  if (lower.includes('web') || lower.includes('browse') || lower.includes('fetch')) {
    return <WebIcon sx={{ fontSize: 18 }} />
  }
  if (lower.includes('data') || lower.includes('database') || lower.includes('storage')) {
    return <DataIcon sx={{ fontSize: 18 }} />
  }
  if (lower.includes('ai') || lower.includes('model') || lower.includes('llm')) {
    return <AIIcon sx={{ fontSize: 18 }} />
  }
  if (lower.includes('reason') || lower.includes('think') || lower.includes('plan')) {
    return <ThinkIcon sx={{ fontSize: 18 }} />
  }
  if (lower.includes('automat') || lower.includes('workflow') || lower.includes('task')) {
    return <AutoIcon sx={{ fontSize: 18 }} />
  }

  return <ToolIcon sx={{ fontSize: 18 }} />
}

// Categorize capabilities for grouping
function categorizeCapability(capability: string): 'core' | 'tool' | 'skill' {
  const lower = capability.toLowerCase()

  // Core capabilities - fundamental AI abilities
  if (
    lower.includes('reason') ||
    lower.includes('understand') ||
    lower.includes('learn') ||
    lower.includes('adapt')
  ) {
    return 'core'
  }

  // Tool capabilities - external integrations
  if (
    lower.includes('web') ||
    lower.includes('api') ||
    lower.includes('database') ||
    lower.includes('file') ||
    lower.includes('browse')
  ) {
    return 'tool'
  }

  // Skill capabilities - learned abilities
  return 'skill'
}

interface CapabilityItemProps {
  capability: string
  highlighted?: boolean
}

function CapabilityItem({ capability, highlighted = false }: CapabilityItemProps) {
  const icon = getCapabilityIcon(capability)

  return (
    <GameTooltip title={capability} placement="top" arrow>
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 0.75,
          px: 1.25,
          py: 0.75,
          borderRadius: 1,
          bgcolor: highlighted ? 'color-mix(in srgb, var(--game-primary) %, transparent)' : 'rgba(255, 255, 255, 0.03)',
          border: highlighted
            ? '1px solid var(--game-primary-dim)'
            : '1px solid var(--game-border-subtle)',
          transition: 'all 0.2s ease',
          cursor: 'default',
          '&:hover': {
            bgcolor: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
            borderColor: 'var(--game-primary-dim)',
          },
        }}
      >
        <Box sx={{ color: highlighted ? 'var(--game-primary)' : 'var(--game-text-muted)' }}>
          {icon}
        </Box>
        <Typography
          variant="caption"
          sx={{
            color: highlighted ? 'var(--game-text-primary)' : 'var(--game-text-secondary)',
            fontWeight: 600,
            fontSize: '0.7rem',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            maxWidth: 150,
          }}
        >
          {capability}
        </Typography>
      </Box>
    </GameTooltip>
  )
}

/**
 * Visual capabilities grid with icons and categorization.
 * Shows what this ecosystem can do in a more engaging format.
 */
export function EcosystemCapabilities({ capabilities }: EcosystemCapabilitiesProps) {
  if (!capabilities || capabilities.length === 0) {
    return null
  }

  // Sort capabilities: core first, then tools, then skills
  const sortedCapabilities = [...capabilities].sort((a, b) => {
    const catA = categorizeCapability(a)
    const catB = categorizeCapability(b)
    const order = { core: 0, tool: 1, skill: 2 }
    return order[catA] - order[catB]
  })

  // Take top capabilities (don't overwhelm)
  const displayCapabilities = sortedCapabilities.slice(0, 12)
  const hasMore = capabilities.length > 12

  return (
    <GameCard variant="default" size="md" sx={{ p: { xs: 1.5, sm: 2.5 }, height: '100%' }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
        <Typography component="h2" sx={ecosystemDetailSectionInlineTitleSx}>
          <ToolIcon sx={{ fontSize: 18, color: 'var(--game-primary)', opacity: 0.85 }} />
          Capabilities
        </Typography>
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            fontWeight: 500,
          }}
        >
          {capabilities.length} total
        </Typography>
      </Box>

      <Box
        sx={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 0.75,
        }}
      >
        {displayCapabilities.map((cap, idx) => (
          <CapabilityItem
            key={cap}
            capability={cap}
            // Highlight first few as "primary" capabilities
            highlighted={idx < 3}
          />
        ))}
        {hasMore && (
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              px: 1.25,
              py: 0.75,
              borderRadius: 1,
              bgcolor: 'transparent',
              border: '1px dashed var(--game-border-medium)',
            }}
          >
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-muted)',
                fontWeight: 500,
                fontSize: '0.7rem',
              }}
            >
              +{capabilities.length - 12} more
            </Typography>
          </Box>
        )}
      </Box>

      {/* Capability summary */}
      <Box
        sx={{
          mt: 2,
          pt: 1.5,
          borderTop: '1px solid var(--game-border-subtle)',
        }}
      >
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            fontStyle: 'italic',
          }}
        >
          Capabilities are inferred from the ecosystem&apos;s agents, tools, and workflows.
        </Typography>
      </Box>
    </GameCard>
  )
}
