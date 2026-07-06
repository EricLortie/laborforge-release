import React from 'react'
import { Box, Stack, Typography, type SxProps, type Theme } from '@mui/material'
import { GameButton, GameDiscoverHeader, GameResultsCount } from '../game'
import type { GameDiscoverHeaderProps } from '../game/GameDiscoverHeader'
import { DISCOVER_HERO_TO_SUBNAV_MARGIN_BELOW } from './discoverLayoutTokens'

export const DISCOVER_PAGE_CONTAINER_SX = {
  py: { xs: 2, sm: 4 },
  px: { xs: 1.5, sm: 3 },
} as const

export const DISCOVER_SECTION_SX = {
  header: { mb: { xs: 3, sm: 4 } },
  filters: { mb: DISCOVER_HERO_TO_SUBNAV_MARGIN_BELOW },
  results: {
    mb: { xs: 3, sm: 4 },
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
    rowGap: 1.5,
    columnGap: 2,
    flexWrap: 'wrap',
  },
  /**
   * Full-width roster shell (e.g. GamePanel around discover agents grid).
   * Pagination spacing uses `pagination`; avoid double vertical gap here.
   */
  grid: {
    overflow: 'hidden' as const,
  },
  pagination: { mt: { xs: 4, sm: 5 } },
} as const

interface DiscoverResultsToolbarProps {
  shown: number
  total: number
  entityName: string
  caption?: React.ReactNode
  onClearFilters?: () => void
  clearLabel?: string
  actions?: React.ReactNode
  sx?: SxProps<Theme>
}

export function DiscoverResultsToolbar({
  shown,
  total,
  entityName,
  caption,
  onClearFilters,
  clearLabel = 'Clear filters',
  actions,
  sx,
}: DiscoverResultsToolbarProps) {
  return (
    <Box sx={{ ...DISCOVER_SECTION_SX.results, ...sx }}>
      <Box>
        <GameResultsCount shown={shown} total={total} entityName={entityName} />
        {caption ? (
          <Typography
            variant="caption"
            sx={{ display: 'block', mt: 0.5, color: 'var(--game-text-muted)' }}
          >
            {caption}
          </Typography>
        ) : null}
      </Box>
      {(onClearFilters || actions) ? (
        <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
          {actions}
          {onClearFilters ? (
            <GameButton variant="ghost" size="sm" onClick={onClearFilters}>
              {clearLabel}
            </GameButton>
          ) : null}
        </Stack>
      ) : null}
    </Box>
  )
}

interface DiscoverDetailHeaderProps {
  title: string
  description?: string
  icon?: React.ReactNode
  breadcrumbs?: GameDiscoverHeaderProps['breadcrumbs']
  actions?: React.ReactNode
  backLabel: string
  onBack: () => void
  meta?: React.ReactNode
  sx?: SxProps<Theme>
}

export function DiscoverDetailHeader({
  title,
  description,
  icon,
  breadcrumbs,
  actions,
  backLabel,
  onBack,
  meta,
  sx,
}: DiscoverDetailHeaderProps) {
  return (
    <Box sx={{ ...DISCOVER_SECTION_SX.header, ...sx }}>
      <GameButton variant="ghost" size="sm" onClick={onBack} sx={{ mb: 2 }}>
        {backLabel}
      </GameButton>
      <GameDiscoverHeader
        title={title}
        description={description}
        icon={icon}
        breadcrumbs={breadcrumbs}
        actions={actions}
      />
      {meta ? <Box sx={{ mt: 2.5 }}>{meta}</Box> : null}
    </Box>
  )
}
