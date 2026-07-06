import React, { useMemo } from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import Business from '@mui/icons-material/Business'
import ForkRightIcon from '@mui/icons-material/ForkRight'
import HubIcon from '@mui/icons-material/Hub'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import SpeedIcon from '@mui/icons-material/Speed'
import { Box, Typography } from '@mui/material'
import type { DiscoverWorkflow } from '../../api/discover'
import {
  EntityBadges,
  TAG_CHIP_STYLES,
  getComplexityColor,
  getComplexityLabel,
} from '../common'
import { GameChip } from '../game'
import { formatWorkflowCategory } from '../../utils/workflowDiscover'
import { WORKFLOW_CARD_TOKENS } from './cardThemeTokens'
import { composeWorkflowCard } from './composition'
import type { DiscoveryCardLayoutMode } from './shell'
import {
  DiscoveryCardDescription,
  DiscoveryCardEyebrow,
  DiscoveryCardHeader,
  DiscoveryCardTagRow,
  DiscoveryCatalogCard,
} from './shell'

export interface WorkflowDiscoverCardProps {
  workflow: DiscoverWorkflow
  layoutMode?: DiscoveryCardLayoutMode
  compact?: boolean
}

/**
 * Discover catalogue tile for workflow templates.
 */
export function WorkflowDiscoverCard({
  workflow,
  layoutMode = 'grid',
  compact = false,
}: WorkflowDiscoverCardProps) {
  const composition = useMemo(
    () => composeWorkflowCard({ workflow, layoutMode, compact, surface: 'discover' }),
    [workflow, layoutMode, compact]
  )

  const complexityValue = composition.complexityValue
  const categoryLabel = composition.categoryLabel
    ? formatWorkflowCategory(composition.categoryLabel)
    : null

  const statsFooter = (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: 2,
        py: 1,
        mt: 'auto',
        borderTop: WORKFLOW_CARD_TOKENS.statsBorder,
      }}
    >
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <PlayArrowIcon sx={{ fontSize: 14, color: 'var(--game-success)' }} />
        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
          {workflow.execution_count.toLocaleString()} runs
        </Typography>
      </Box>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
        <ForkRightIcon sx={{ fontSize: 14, color: 'var(--game-primary)' }} />
        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
          {workflow.fork_count} forks
        </Typography>
      </Box>
      {complexityValue !== null && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <SpeedIcon sx={{ fontSize: 14, color: getComplexityColor(complexityValue) }} />
          <Typography variant="caption" sx={{ color: getComplexityColor(complexityValue) }}>
            {getComplexityLabel(complexityValue)}
          </Typography>
        </Box>
      )}
      {workflow.estimated_cost_per_run != null && (
        <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
          ~${workflow.estimated_cost_per_run}/run
        </Typography>
      )}
    </Box>
  )

  const categoryEyebrow =
    categoryLabel || workflow.is_system || workflow.is_template ? (
      <Box
        sx={{
          px: 2,
          pt: 1.5,
          pb: 0.75,
          display: 'flex',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 0.5,
        }}
      >
        {categoryLabel ? (
          <GameChip
            icon={<HubIcon sx={{ fontSize: 14 }} />}
            label={categoryLabel}
            size="small"
            sx={{ ...TAG_CHIP_STYLES.default, fontWeight: 600 }}
          />
        ) : null}
        <EntityBadges isSystem={workflow.is_system} isTemplate={workflow.is_template} size="small" />
      </Box>
    ) : null

  return (
    <DiscoveryCatalogCard
      composition={composition}
      layoutMode={layoutMode}
      compact={compact}
      slots={{
        eyebrow: (
          <>
            {categoryEyebrow}
            {workflow.ecosystem_name ? (
              <DiscoveryCardEyebrow
                variant="overline"
                label={workflow.ecosystem_name}
                icon={<Business sx={{ fontSize: 12, color: 'var(--game-text-muted)' }} />}
              />
            ) : null}
          </>
        ),
        title: (
          <DiscoveryCardHeader
            icon={
              <AccountTreeIcon
                sx={{
                  color: workflow.is_system ? 'var(--game-secondary)' : 'var(--game-primary)',
                  fontSize: 22,
                  mt: 0.2,
                  flexShrink: 0,
                  filter: 'drop-shadow(0 0 4px var(--game-primary-glow))',
                }}
              />
            }
            title={workflow.name}
            px={0}
            pt={0}
          />
        ),
        description: (
          <DiscoveryCardDescription text={workflow.description || ''} emptyFallback="No description available." />
        ),
        body: {
          tags: <DiscoveryCardTagRow tags={composition.tags} sx={{ mb: 2 }} />,
          capabilities: (
            <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
              {workflow.can_be_called_as_subworkflow && (
                <GameChip
                  label="Subworkflow"
                  size="small"
                  sx={{ ...TAG_CHIP_STYLES.status('var(--game-warning)'), fontSize: '0.6rem', height: 18 }}
                />
              )}
              {workflow.runtime_limits?.timeout_seconds && (
                <GameChip
                  label={`${workflow.runtime_limits.timeout_seconds}s timeout`}
                  size="small"
                  sx={TAG_CHIP_STYLES.default}
                />
              )}
              {workflow.uses_restricted_nodes && (
                <GameChip label="Restricted nodes" size="small" sx={TAG_CHIP_STYLES.status('var(--game-danger)')} />
              )}
            </Box>
          ),
          stats: statsFooter,
        },
      }}
    />
  )
}
