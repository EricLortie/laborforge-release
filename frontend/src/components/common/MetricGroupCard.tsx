import React from 'react'
import {
  Box,
  Divider,
  Skeleton,
  Stack,
  Typography
} from '@mui/material'
import { formatMetricDisplay, type MetricValueFormat } from '../../types/platformMetrics'
import { GameCard, GameTooltip } from '../game'
/**
 * MetricGroupCard Component
 *
 * Reusable card for displaying a group of related metrics.
 * Uses GameCard styling for consistency with the game UI theme.
 * Displays all metrics directly without expand/modal functionality.
 */

/**
 * Individual metric item for display
 */
export interface MetricItem {
  key: string
  value: number | null | undefined
  label: string
  tooltip?: string
  format?: MetricValueFormat
}

/**
 * MetricGroupCard props
 */
export interface MetricGroupCardProps {
  /** Group title */
  title: string
  /** Optional icon element */
  icon?: React.ReactNode
  /** Optional description shown below title */
  description?: string
  /** Optional supplemental note shown below description */
  statusNote?: string
  /** Array of metrics to display */
  metrics: MetricItem[]
  /** Loading state - shows skeletons */
  loading?: boolean
  /** Display variant */
  variant?: 'default' | 'compact'
  /** Custom styles */
  sx?: object
}

/**
 * MetricGroupCard - displays a group of related metrics
 *
 * @example
 * ```tsx
 * <MetricGroupCard
 *   title="Entities"
 *   icon={<BusinessIcon />}
 *   metrics={[
 *     { key: 'ecosystems', value: 12, label: 'Ecosystems' },
 *     { key: 'users', value: 156, label: 'Users' },
 *     { key: 'agents', value: 34, label: 'Agents' },
 *   ]}
 * />
 * ```
 */
export function MetricGroupCard({
  title,
  icon,
  description,
  statusNote,
  metrics,
  loading = false,
  variant = 'default',
  sx,
}: MetricGroupCardProps) {
  const isCompact = variant === 'compact'

  return (
    <GameCard
      variant="default"
      size={isCompact ? 'sm' : 'lg'}
      sx={{
        p: isCompact ? 1.5 : 2,
        height: '100%',
        ...sx,
      }}
    >
      <Stack spacing={isCompact ? 1 : 1.5}>
        {/* Header */}
        <Stack direction="row" spacing={1} alignItems="center">
          {icon && (
            <Box
              sx={{
                color: 'var(--game-primary)',
                display: 'flex',
                alignItems: 'center',
                '& svg': {
                  fontSize: isCompact ? 18 : 20,
                  filter: 'drop-shadow(0 0 4px var(--game-primary-glow))',
                },
              }}
            >
              {icon}
            </Box>
          )}
          <Typography
            variant={isCompact ? 'body2' : 'subtitle1'}
            sx={{
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
              fontWeight: 600,
            }}
          >
            {title}
          </Typography>
        </Stack>

        {description && !isCompact && (
          <Typography
            variant="caption"
            sx={{
              color: 'var(--game-text-muted)',
              fontFamily: 'var(--game-font-body)',
              mt: -0.5,
            }}
          >
            {description}
          </Typography>
        )}

        {statusNote && !isCompact && (
          <Typography
            variant="caption"
            sx={{
              color: 'var(--game-warning)',
              fontFamily: 'var(--game-font-body)',
              mt: description ? -0.75 : -0.25,
            }}
          >
            {statusNote}
          </Typography>
        )}

        <Divider sx={{ borderColor: 'var(--game-border-subtle)' }} />

        {/* Metrics */}
        {loading ? (
          <Stack spacing={1}>
            {[1, 2, 3].map((i) => (
              <Skeleton
                key={i}
                height={isCompact ? 20 : 24}
                sx={{ bgcolor: 'var(--game-surface-medium)' }}
              />
            ))}
          </Stack>
        ) : (
          <Stack spacing={isCompact ? 0.5 : 1}>
            {metrics.map((metric) => (
              <MetricRow key={metric.key} metric={metric} compact={isCompact} />
            ))}
          </Stack>
        )}
      </Stack>
    </GameCard>
  )
}

/**
 * Individual metric row
 */
function MetricRow({ metric, compact }: { metric: MetricItem; compact: boolean }) {
  const content = (
    <Stack
      direction="row"
      justifyContent="space-between"
      alignItems="center"
      sx={{
        py: compact ? 0.25 : 0.5,
        px: compact ? 0.5 : 1,
        borderRadius: 1,
        transition: 'background-color 0.2s',
        '&:hover': {
          bgcolor: 'var(--game-surface-light)',
        },
      }}
    >
      <Typography
        variant={compact ? 'caption' : 'body2'}
        sx={{
          color: 'var(--game-text-secondary)',
          fontFamily: 'var(--game-font-body)',
        }}
      >
        {metric.label}
      </Typography>
      <Typography
        variant={compact ? 'body2' : 'h6'}
        sx={{
          fontFamily: 'var(--game-font-display)',
          fontVariantNumeric: 'tabular-nums',
          color: 'var(--game-primary)',
          fontWeight: 600,
          lineHeight: 1,
        }}
      >
        {formatMetricDisplay(metric.value, metric.format)}
      </Typography>
    </Stack>
  )

  if (metric.tooltip) {
    return (
      <GameTooltip title={metric.tooltip} placement="left" arrow>
        {content}
      </GameTooltip>
    )
  }

  return content
}

export default MetricGroupCard
