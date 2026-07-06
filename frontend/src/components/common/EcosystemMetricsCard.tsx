import React, { useMemo } from 'react'
import { Box, Grid, Stack, Typography } from '@mui/material'
import {
  ECOSYSTEM_METRIC_GROUP_CONFIGS,
  getEcosystemMetricsForGroup,
  structureEcosystemMetrics,
  type EcosystemMetrics
} from '../../types/platformMetrics'
import { GameCard } from '../game'
import { MetricGroupCard } from './MetricGroupCard'
/**
 * EcosystemMetricsCard Component
 *
 * Displays ecosystem metrics in grouped cards using the game UI theme.
 * Supports both public (discover) and authenticated (dashboard) contexts.
 */



/**
 * Props for EcosystemMetricsCard
 */
export interface EcosystemMetricsCardProps {
  /** Raw ecosystem data or pre-structured EcosystemMetrics */
  data: Record<string, unknown> | EcosystemMetrics | undefined | null
  /** Loading state */
  loading?: boolean
  /** Display variant */
  variant?: 'full' | 'compact' | 'inline'
  /** Which metric groups to show (default: all) */
  groups?: Array<keyof EcosystemMetrics>
  /** Custom title */
  title?: string
  /** Show description for each group */
  showDescriptions?: boolean
  /** Number of columns for grid layout */
  columns?: 2 | 4
  /** Additional styles */
  sx?: object
}

/**
 * Check if data is already structured as EcosystemMetrics
 */
function isEcosystemMetrics(data: unknown): data is EcosystemMetrics {
  if (!data || typeof data !== 'object') return false
  const obj = data as Record<string, unknown>
  return 'core' in obj && 'activity' in obj && 'capabilities' in obj
}

/**
 * EcosystemMetricsCard - displays ecosystem metrics in grouped cards
 *
 * @example
 * ```tsx
 * // Full display with all groups
 * <EcosystemMetricsCard data={ecosystem} />
 *
 * // Compact display with specific groups
 * <EcosystemMetricsCard
 *   data={ecosystem}
 *   variant="compact"
 *   groups={['core', 'activity']}
 * />
 *
 * // Inline display for cards
 * <EcosystemMetricsCard
 *   data={ecosystem}
 *   variant="inline"
 *   groups={['core']}
 * />
 * ```
 */
export function EcosystemMetricsCard({
  data,
  loading = false,
  variant = 'full',
  groups,
  title,
  showDescriptions = true,
  columns = 2,
  sx,
}: EcosystemMetricsCardProps) {
  // Convert raw data to structured metrics if needed
  const metrics = useMemo((): EcosystemMetrics => {
    if (!data) {
      return structureEcosystemMetrics({})
    }
    if (isEcosystemMetrics(data)) {
      return data
    }
    return structureEcosystemMetrics(data as Record<string, unknown>)
  }, [data])

  // Filter groups to display
  const displayGroups = useMemo(() => {
    if (groups && groups.length > 0) {
      return ECOSYSTEM_METRIC_GROUP_CONFIGS.filter((g) => groups.includes(g.key))
    }
    return ECOSYSTEM_METRIC_GROUP_CONFIGS
  }, [groups])

  // Inline variant - simple row of metrics without cards
  if (variant === 'inline') {
    const allMetrics = displayGroups.flatMap((group) =>
      getEcosystemMetricsForGroup(metrics, group.key)
    )

    return (
      <Stack
        direction="row"
        spacing={3}
        sx={{
          py: 1,
          px: 2,
          flexWrap: 'wrap',
          justifyContent: 'space-around',
          ...sx,
        }}
      >
        {allMetrics.map((metric) => (
          <Box key={metric.key} sx={{ textAlign: 'center', minWidth: 60 }}>
            <Typography
              variant="h6"
              sx={{
                fontFamily: 'var(--game-font-display)',
                color: 'var(--game-primary)',
                fontWeight: 700,
                lineHeight: 1,
              }}
            >
              {metric.value.toLocaleString()}
            </Typography>
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-muted)',
                fontFamily: 'var(--game-font-body)',
              }}
            >
              {metric.label}
            </Typography>
          </Box>
        ))}
      </Stack>
    )
  }

  // Compact variant - single card with all metrics
  if (variant === 'compact') {
    const allMetrics = displayGroups.flatMap((group) =>
      getEcosystemMetricsForGroup(metrics, group.key)
    )

    return (
      <MetricGroupCard
        title={title || 'Ecosystem Stats'}
        metrics={allMetrics}
        loading={loading}
        variant="compact"
        sx={sx}
      />
    )
  }

  // Full variant - grid of metric group cards
  return (
    <Box sx={sx}>
      {title && (
        <Typography
          variant="h6"
          sx={{
            fontWeight: 700,
            mb: 2,
            fontFamily: 'var(--game-font-heading)',
            color: 'var(--game-text-primary)',
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
          }}
        >
          {title}
        </Typography>
      )}

      <Grid container spacing={2}>
        {displayGroups.map((group, index) => {
          const GroupIcon = group.icon
          const groupMetrics = getEcosystemMetricsForGroup(metrics, group.key)

          // Skip groups with all zero values
          const hasData = groupMetrics.some((m) => m.value > 0)
          if (!hasData && !loading) return null

          return (
            <Grid
              key={group.key}
              item
              xs={12}
              sm={columns === 4 ? 6 : 6}
              md={columns === 4 ? 3 : 6}
            >
              <MetricGroupCard
                title={group.label}
                icon={<GroupIcon />}
                description={showDescriptions ? group.description : undefined}
                metrics={groupMetrics}
                loading={loading}
                variant="default"
              />
            </Grid>
          )
        })}
      </Grid>
    </Box>
  )
}

/**
 * EcosystemSnapshotCard - simplified snapshot view for ecosystem details
 *
 * Shows key metrics in a clean, compact format suitable for profile pages.
 */
export interface EcosystemSnapshotCardProps {
  /** Ecosystem data */
  data: Record<string, unknown> | undefined | null
  /** Snapshot timestamp */
  snapshotAt?: string | null
  /** Generation time in ms */
  generationTimeMs?: number | null
  /** Loading state */
  loading?: boolean
  /** Additional styles */
  sx?: object
}

export function EcosystemSnapshotCard({
  data,
  snapshotAt,
  generationTimeMs,
  loading = false,
  sx,
}: EcosystemSnapshotCardProps) {
  const metrics = useMemo(() => structureEcosystemMetrics(data), [data])

  const snapshotTime = snapshotAt ? new Date(snapshotAt).toLocaleString() : null

  return (
    <GameCard variant="default" size="md" sx={{ p: 2.5, ...sx }}>
      <Stack spacing={1.5}>
        {/* Header */}
        <Box
          sx={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'baseline',
            flexWrap: 'wrap',
            gap: 1,
          }}
        >
          <Typography
            variant="subtitle1"
            sx={{
              fontWeight: 700,
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
            }}
          >
            Snapshot
          </Typography>
          {snapshotTime && (
            <Typography
              variant="caption"
              sx={{ color: 'var(--game-text-muted)' }}
            >
              {snapshotTime}
              {typeof generationTimeMs === 'number' && ` • ${generationTimeMs}ms`}
            </Typography>
          )}
        </Box>

        {/* Metrics Grid */}
        <Grid container spacing={1.5}>
          <Grid item xs={6}>
            <MetricDisplay
              label="Agents"
              value={metrics.core.agents}
              loading={loading}
            />
          </Grid>
          <Grid item xs={6}>
            <MetricDisplay
              label="Tools"
              value={metrics.capabilities.tools}
              loading={loading}
            />
          </Grid>
          <Grid item xs={6}>
            <MetricDisplay
              label="Workflows"
              value={metrics.capabilities.workflows}
              loading={loading}
            />
          </Grid>
          <Grid item xs={6}>
            <MetricDisplay
              label="Content"
              value={metrics.core.content}
              loading={loading}
            />
          </Grid>
        </Grid>
      </Stack>
    </GameCard>
  )
}

/**
 * Simple metric display helper
 */
function MetricDisplay({
  label,
  value,
  loading,
}: {
  label: string
  value: number
  loading?: boolean
}) {
  return (
    <Box>
      <Typography
        variant="caption"
        sx={{ color: 'var(--game-text-muted)', display: 'block' }}
      >
        {label}
      </Typography>
      <Typography
        variant="h6"
        sx={{
          fontWeight: 700,
          fontFamily: 'var(--game-font-display)',
          color: 'var(--game-primary)',
          lineHeight: 1.2,
        }}
      >
        {loading ? '—' : value.toLocaleString()}
      </Typography>
    </Box>
  )
}

export default EcosystemMetricsCard
