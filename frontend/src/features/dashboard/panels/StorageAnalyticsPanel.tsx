import React from 'react'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import StorageIcon from '@mui/icons-material/CloudQueue'
import ErrorIcon from '@mui/icons-material/Error'
import FileIcon from '@mui/icons-material/InsertDriveFile'
import { Box, Stack, Typography } from '@mui/material'
import LoadingSpinner from '../../../components/LoadingSpinner'
import { EmptyState } from '../components/InsightPrimitives'
import { useStorageStats } from '../hooks/useAnalyticsHooks'
import { formatNumber, formatPercentage } from '../utils/formatters'
import {
  GameAlert,
  GameChip,
  GameDataTable,
  GameMetricCard,
  GamePanel,
  GameProgressBar,
  GameStatsGrid,
} from '../../../components/game'
import type { GameTableColumn } from '../../../components/game'

/**
 * Storage Analytics Panel
 *
 * Displays file storage statistics: providers, files, capacity, processing
 * jobs. Migrated to game primitives — see
 * docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface StorageAnalyticsPanelProps {
  data?: any
  scope?: {
    scopeType?: 'platform' | 'ecosystem'
    ecosystemId?: number
    timeRange?: '1d' | '7d' | '30d' | '90d'
  }
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  density?: 'summary' | 'expanded'
}

interface ProviderRow extends Record<string, unknown> {
  provider_name: string
  provider_type: string
  file_count: number
  total_size_bytes: number
  is_active: boolean
}

const formatBytes = (bytes: number): string => {
  if (bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return `${(bytes / Math.pow(k, i)).toFixed(1)} ${sizes[i]}`
}

const capacityGlow = (pct: number): string => {
  if (pct > 90) return 'var(--game-danger)'
  if (pct > 75) return 'var(--game-warning)'
  return 'var(--game-success)'
}

const successRateGlow = (rate: number): string => {
  if (rate >= 95) return 'var(--game-success)'
  if (rate >= 80) return 'var(--game-warning)'
  return 'var(--game-danger)'
}

const sectionLabelSx = {
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.85rem',
  color: 'var(--game-text-muted)',
  textTransform: 'uppercase' as const,
  letterSpacing: '0.05em',
  mb: 1,
}

export const StorageAnalyticsPanel: React.FC<StorageAnalyticsPanelProps> = ({
  data: _dashboardData,
  scope,
  ecosystemId: propEcosystemId,
  timeRange: propTimeRange = '7d',
  density = 'expanded',
}) => {
  const ecosystemId = scope?.ecosystemId ?? propEcosystemId
  const timeRange = scope?.timeRange ?? propTimeRange

  const { data, isLoading, error } = useStorageStats({
    ecosystemId,
    timeRange,
    includeProviders: density === 'expanded',
    includeLargestFiles: density === 'expanded',
    includeRecentUploads: true,
    includeCapacity: true,
  })

  if (isLoading) {
    return (
      <GamePanel
        title="Storage Analytics"
        icon={<StorageIcon />}
        agentId="storage-analytics-panel"
      >
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <LoadingSpinner message="Loading storage analytics..." />
        </Box>
      </GamePanel>
    )
  }

  if (error) {
    return (
      <GamePanel
        title="Storage Analytics"
        icon={<StorageIcon />}
        agentId="storage-analytics-panel"
      >
        <GameAlert severity="error">
          Failed to load storage analytics: {error.message}
        </GameAlert>
      </GamePanel>
    )
  }

  if (!data?.success || !data.data) {
    return (
      <GamePanel
        title="Storage Analytics"
        icon={<StorageIcon />}
        agentId="storage-analytics-panel"
      >
        <EmptyState
          title="No Storage Data"
          description="No storage analytics available for the selected time range."
        />
      </GamePanel>
    )
  }

  const {
    provider_overview,
    file_stats,
    file_activity,
    processing_jobs,
    providers,
    capacity,
  } = data.data

  const totalProviders = provider_overview?.total_providers ?? 0
  const activeProviders = provider_overview?.active_providers ?? 0
  const totalFiles = file_stats?.total_files ?? 0
  const totalVersions = file_stats?.total_versions ?? 0
  const totalSizeBytes = file_stats?.total_size_bytes ?? 0
  const avgFileSize = file_stats?.average_file_size_bytes ?? 0
  const uploadsCount = file_activity?.uploads_count ?? 0
  const bandwidthBytes = file_activity?.bandwidth_usage_bytes ?? 0

  const capacityPct = capacity?.usage_percentage ?? 0
  const usedBytes = capacity?.used_capacity_bytes ?? 0
  const totalCapacityBytes = capacity?.total_capacity_bytes ?? 0
  const availableBytes = capacity?.available_capacity_bytes ?? 0
  const hasCapacityData = capacity && usedBytes > 0

  const successRate = processing_jobs?.success_rate ?? 0
  const completedJobs = processing_jobs?.completed_jobs ?? 0
  const failedJobs = processing_jobs?.failed_jobs ?? 0
  const pendingJobs = processing_jobs?.pending_jobs ?? 0

  const providersByType = provider_overview?.providers_by_type ?? {}
  const hasProvidersByType = Object.keys(providersByType).length > 0

  const providerRows: ProviderRow[] = (providers ?? []) as unknown as ProviderRow[]

  const providerColumns: GameTableColumn<ProviderRow>[] = [
    {
      key: 'provider_name',
      label: 'Provider Name',
      render: (_value, row) => (
        <Typography sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}>
          {row.provider_name}
        </Typography>
      ),
    },
    {
      key: 'provider_type',
      label: 'Type',
      render: (_value, row) => (
        <Typography sx={{ textTransform: 'uppercase', color: 'var(--game-text-muted)' }}>
          {row.provider_type}
        </Typography>
      ),
    },
    {
      key: 'file_count',
      label: 'File Count',
      align: 'right',
      render: (_value, row) => formatNumber(row.file_count),
    },
    {
      key: 'total_size_bytes',
      label: 'Total Size',
      align: 'right',
      render: (_value, row) => formatBytes(row.total_size_bytes),
    },
    {
      key: 'is_active',
      label: 'Status',
      render: (_value, row) => (
        <GameChip
          label={row.is_active ? 'Active' : 'Inactive'}
          size="sm"
          color={row.is_active ? 'success' : 'default'}
          variant="outlined"
        />
      ),
    },
  ]

  return (
    <GamePanel
      title="Storage Analytics"
      subtitle={`Last ${timeRange} • ${formatNumber(totalProviders)} providers`}
      icon={<StorageIcon />}
      glowColor="var(--game-primary)"
      agentId="storage-analytics-panel"
      agentSection="storage-analytics"
    >
      <Stack spacing={3}>
        {/* KPI overview */}
        <GameStatsGrid density="comfortable" agentSection="storage-kpis">
          <GameMetricCard
            value={totalProviders}
            label="Storage Providers"
            icon={<StorageIcon />}
            glowColor="var(--game-primary)"
            tooltip={`${activeProviders} active`}
          />
          <GameMetricCard
            value={totalFiles}
            label="Total Files"
            icon={<FileIcon />}
            glowColor="var(--game-success)"
            tooltip={`${totalVersions} versions`}
          />
          <GameMetricCard
            value={formatBytes(totalSizeBytes)}
            label="Total Size"
            glowColor="var(--game-info)"
            tooltip={`Avg: ${formatBytes(avgFileSize)}`}
          />
          <GameMetricCard
            value={uploadsCount}
            label="Uploads"
            glowColor="var(--game-primary)"
            tooltip={`${formatBytes(bandwidthBytes)} bandwidth`}
          />
        </GameStatsGrid>

        {/* Capacity + Processing Jobs side-by-side */}
        <Box
          sx={{
            display: 'grid',
            gap: 2,
            gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
          }}
        >
          {/* Capacity */}
          {hasCapacityData && (
            <Box>
              <Typography sx={sectionLabelSx}>Storage Capacity</Typography>
              <Stack spacing={1.5}>
                <GameMetricCard
                  value={`${capacityPct.toFixed(1)}%`}
                  label="Capacity Used"
                  glowColor={capacityGlow(capacityPct)}
                  size="lg"
                />
                <GameProgressBar
                  value={Math.min(capacityPct, 100)}
                  label={
                    totalCapacityBytes > 0
                      ? `${formatBytes(usedBytes)} of ${formatBytes(
                          totalCapacityBytes,
                        )}`
                      : `${formatBytes(usedBytes)} used`
                  }
                  labelPosition="top"
                  glowColor={capacityGlow(capacityPct)}
                  size="md"
                />
                {availableBytes > 0 && (
                  <Typography
                    sx={{ color: 'var(--game-success)', fontSize: '0.85rem' }}
                  >
                    {formatBytes(availableBytes)} available
                  </Typography>
                )}
              </Stack>
            </Box>
          )}

          {/* Processing Jobs */}
          <Box>
            <Typography sx={sectionLabelSx}>Processing Jobs</Typography>
            <Stack spacing={1.5}>
              <GameProgressBar
                value={successRate}
                label={`Success Rate — ${formatPercentage(successRate)}`}
                labelPosition="top"
                glowColor={successRateGlow(successRate)}
                size="md"
              />

              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <SuccessIcon
                    fontSize="small"
                    sx={{ color: 'var(--game-success)' }}
                  />
                  <Typography
                    sx={{ color: 'var(--game-text-primary)', fontSize: '0.9rem' }}
                  >
                    Completed
                  </Typography>
                </Box>
                <GameChip
                  label={formatNumber(completedJobs)}
                  size="sm"
                  color="success"
                  variant="outlined"
                />
              </Box>

              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <ErrorIcon
                    fontSize="small"
                    sx={{ color: 'var(--game-danger)' }}
                  />
                  <Typography
                    sx={{ color: 'var(--game-text-primary)', fontSize: '0.9rem' }}
                  >
                    Failed
                  </Typography>
                </Box>
                <GameChip
                  label={formatNumber(failedJobs)}
                  size="sm"
                  color="danger"
                  variant="outlined"
                />
              </Box>

              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                }}
              >
                <Typography
                  sx={{ color: 'var(--game-text-primary)', fontSize: '0.9rem' }}
                >
                  Pending
                </Typography>
                <GameChip
                  label={formatNumber(pendingJobs)}
                  size="sm"
                  color="warning"
                  variant="outlined"
                />
              </Box>
            </Stack>
          </Box>
        </Box>

        {/* Provider Type Breakdown */}
        {hasProvidersByType && (
          <Box>
            <Typography sx={sectionLabelSx}>Storage Provider Types</Typography>
            <GameStatsGrid density="compact" agentSection="provider-types">
              {Object.entries(providersByType).map(([type, count]) => (
                <GameMetricCard
                  key={type}
                  value={count as number}
                  label={type.toUpperCase()}
                  size="sm"
                  glowColor="var(--game-primary)"
                />
              ))}
            </GameStatsGrid>
          </Box>
        )}

        {/* Providers Table */}
        {density === 'expanded' && providerRows.length > 0 && (
          <Box>
            <Typography sx={sectionLabelSx}>Storage Providers</Typography>
            <GameDataTable<ProviderRow>
              columns={providerColumns}
              data={providerRows}
              getRowKey={(row, index) => `${row.provider_name}-${row.provider_type}-${index}`}
              size="sm"
              hoverable
              agentId="storage-providers-table"
            />
          </Box>
        )}
      </Stack>
    </GamePanel>
  )
}

export default StorageAnalyticsPanel
