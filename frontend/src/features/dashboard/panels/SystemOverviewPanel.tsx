import React from 'react'
import DatabaseIcon from '@mui/icons-material/DataObject'
import CpuIcon from '@mui/icons-material/DeveloperBoard'
import MemoryIcon from '@mui/icons-material/Memory'
import StorageIcon from '@mui/icons-material/Storage'
import { Box, Grid, Typography } from '@mui/material'
import { GameAlert, GameMetricCard, GamePanel } from '../../../components/game'
import { PanelProps } from '../orchestrator/types'
/**
 * System Overview Panel
 *
 * Shows high-level system health metrics in horizontal layout.
 * Platform scope only (superusers).
 */



/**
 * SystemOverviewPanel
 *
 * Displays key system metrics using real psutil-based monitoring data.
 * Shows CPU, memory, disk usage, and database connections in horizontal layout.
 */

// Status thresholds (percent) + GameTheme status colors — named constants in
// place of the scattered magic numbers and hardcoded hex the panel grew with.
const USAGE_THRESHOLDS = {
  cpu: { danger: 80, warn: 60 },
  memory: { danger: 85, warn: 70 },
  disk: { danger: 90, warn: 75 },
  dbPool: { danger: 80, warn: 60 },
} as const

const STATUS_COLOR = {
  danger: 'var(--game-danger, #ff3366)',
  warn: 'var(--game-warning, #ffaa00)',
  ok: 'var(--game-success, #00ff88)',
} as const

const usageColor = (usage: number, t: { danger: number; warn: number }): string =>
  usage > t.danger ? STATUS_COLOR.danger : usage > t.warn ? STATUS_COLOR.warn : STATUS_COLOR.ok

export const SystemOverviewPanel: React.FC<PanelProps> = ({ data }) => {
  // Use real metrics from SystemMonitor (psutil-based)
  const metrics = data.comprehensiveMetrics

  if (!metrics) {
    return (
      <GamePanel
        title="System Overview"
        icon={<CpuIcon />}
        variant="default"
        glowColor="var(--game-primary)"
        agentId="system-overview-panel"
        agentSection="system"
      >
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <GameAlert severity="info" variant="standard">
            Loading system metrics...
          </GameAlert>
        </Box>
      </GamePanel>
    )
  }

  // Status colors derived from named thresholds (see USAGE_THRESHOLDS).
  const getCpuColor = () => usageColor(metrics.system?.cpu?.usage_percent ?? 0, USAGE_THRESHOLDS.cpu)
  const getMemoryColor = () => usageColor(metrics.system?.memory?.usage_percent ?? 0, USAGE_THRESHOLDS.memory)
  const getDiskColor = () => usageColor(metrics.system?.disk?.usage_percent ?? 0, USAGE_THRESHOLDS.disk)
  const getDatabaseColor = () => {
    const active = metrics.database?.pool_stats?.active_connections ?? 0
    const max = metrics.database?.pool_stats?.max_connections ?? 1
    return usageColor((active / max) * 100, USAGE_THRESHOLDS.dbPool)
  }

  return (
    <GamePanel
      title="System Overview"
      icon={<CpuIcon />}
      variant="default"
      glowColor="var(--game-primary)"
      agentId="system-overview-panel"
      agentSection="system"
    >
      <Grid container spacing={2}>
        <Grid item xs={6} sm={3}>
          <GameMetricCard
            label="CPU"
            value={`${metrics.system?.cpu?.usage_percent?.toFixed(1) ?? 0}%`}
            tooltip={`${metrics.system?.cpu?.count ?? 0} cores`}
            icon={<CpuIcon />}
            size="md"
            glowColor={getCpuColor()}
            agentId="metric-cpu"
          />
        </Grid>

        <Grid item xs={6} sm={3}>
          <GameMetricCard
            label="Memory"
            value={`${metrics.system?.memory?.usage_percent?.toFixed(1) ?? 0}%`}
            tooltip={`${metrics.system?.memory?.used_gb?.toFixed(1) ?? 0} / ${metrics.system?.memory?.total_gb?.toFixed(1) ?? 0} GB`}
            icon={<MemoryIcon />}
            size="md"
            glowColor={getMemoryColor()}
            agentId="metric-memory"
          />
        </Grid>

        <Grid item xs={6} sm={3}>
          <GameMetricCard
            label="Disk"
            value={`${metrics.system?.disk?.usage_percent?.toFixed(1) ?? 0}%`}
            tooltip={`${metrics.system?.disk?.used_gb?.toFixed(1) ?? 0} / ${metrics.system?.disk?.total_gb?.toFixed(1) ?? 0} GB`}
            icon={<StorageIcon />}
            size="md"
            glowColor={getDiskColor()}
            agentId="metric-disk"
          />
        </Grid>

        <Grid item xs={6} sm={3}>
          <GameMetricCard
            label="Database"
            value={`${metrics.database?.pool_stats?.active_connections ?? 0}`}
            tooltip={`of ${metrics.database?.pool_stats?.max_connections ?? 0} connections`}
            icon={<DatabaseIcon />}
            size="md"
            glowColor={getDatabaseColor()}
            agentId="metric-database"
          />
        </Grid>
      </Grid>
    </GamePanel>
  )
}
