import React from 'react'
import { Typography } from '@mui/material'
import { CardStatsBar, filterVisibleStatItems, type StatItem } from '../shared'
import type { DiscoveryCardLayoutMode } from './types'
import { DiscoveryInsetPanel } from './DiscoveryInsetPanel'

export interface DiscoveryMetricsPanelProps {
  title: string
  items: StatItem[]
  layoutMode: DiscoveryCardLayoutMode
  /** Shown in `grid` mode when all stats are hidden (zeros) */
  emptyLabel?: string
  variant?: 'compact' | 'expanded' | 'dense'
  gap?: number
  iconSize?: number
}

const DEFAULT_EMPTY = 'No published workflows, tools, or public conversations yet.'

/**
 * Title + stats bar inside the standard metrics inset. In `grid` mode, keeps the
 * panel visible with a muted empty label when every stat is hidden.
 */
export function DiscoveryMetricsPanel({
  title,
  items,
  layoutMode,
  emptyLabel = DEFAULT_EMPTY,
  variant = 'expanded',
  gap = 1.5,
  iconSize = 13,
}: DiscoveryMetricsPanelProps) {
  const visible = filterVisibleStatItems(items)
  const showPanel = layoutMode === 'grid' || visible.length > 0

  if (!showPanel) {
    return null
  }

  return (
    <DiscoveryInsetPanel preset="surfaceMetrics">
      <Typography
        variant="caption"
        sx={{
          display: 'block',
          mb: 0.75,
          color: 'var(--game-text-muted)',
          fontSize: '0.65rem',
          textTransform: 'uppercase',
          letterSpacing: '0.08em',
          fontWeight: 700,
        }}
      >
        {title}
      </Typography>
      {visible.length > 0 ? (
        <CardStatsBar items={items} variant={variant} gap={gap} iconSize={iconSize} />
      ) : (
        <Typography
          variant="caption"
          sx={{
            display: 'flex',
            alignItems: 'center',
            color: 'var(--game-text-muted)',
            fontSize: '0.75rem',
            lineHeight: 1.4,
            minHeight: 40,
          }}
        >
          {emptyLabel}
        </Typography>
      )}
    </DiscoveryInsetPanel>
  )
}
