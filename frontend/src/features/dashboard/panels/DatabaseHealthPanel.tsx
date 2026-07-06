import React from 'react'
import DatabaseIcon from '@mui/icons-material/Storage'
import { Box, Typography } from '@mui/material'
import { EmptyState } from '../components/InsightPrimitives'
import { PanelProps } from '../orchestrator/types'
import { formatNumber } from '../utils/formatters'
import {
  GameCard,
  GameChip,
  GamePanel,
  GameProgressBar,
} from '../../../components/game'

/**
 * Database Health Panel
 *
 * Per-ecosystem database connection status, latency, pool usage, size.
 * Platform scope only (superusers). Migrated to game primitives — see
 * docs/architecture/STATS_AND_REPORTING_AUDIT.md.
 */

interface EcosystemDbRow {
  ecosystem_id: number | string
  ecosystem_name: string
  status: string
  provider_type?: string
  database?: string
  latency_ms?: number
  connection_pool?: { active: number; total: number }
  database_size_mb?: number
}

const poolGlow = (pct: number): string => {
  if (pct >= 90) return 'var(--game-danger)'
  if (pct >= 70) return 'var(--game-warning)'
  return 'var(--game-success)'
}

export const DatabaseHealthPanel: React.FC<PanelProps> = ({ data }) => {
  const healthData = data.databaseHealth

  if (
    !healthData ||
    !healthData.success ||
    !healthData.data ||
    healthData.data.length === 0
  ) {
    return (
      <GamePanel
        title="Database Health"
        icon={<DatabaseIcon />}
        agentId="database-health-panel"
      >
        <EmptyState
          title="No Database Configurations"
          description="No ecosystem databases are configured yet."
        />
      </GamePanel>
    )
  }

  return (
    <GamePanel
      title="Database Health"
      icon={<DatabaseIcon />}
      glowColor="var(--game-primary)"
      agentId="database-health-panel"
      agentSection="database-health"
    >
      <Box
        sx={{
          display: 'grid',
          gap: 2,
          gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' },
        }}
      >
        {(healthData.data as EcosystemDbRow[]).map((ecosystem) => {
          const pool = ecosystem.connection_pool
          const poolPct =
            pool && pool.total > 0 ? (pool.active / pool.total) * 100 : 0
          const isHealthy = ecosystem.status === 'healthy'

          return (
            <GameCard
              key={ecosystem.ecosystem_id}
              variant="elevated"
              glowColor={isHealthy ? 'var(--game-success)' : 'var(--game-danger)'}
              agentId={`db-health-${ecosystem.ecosystem_id}`}
            >
              <Box
                sx={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  mb: 1,
                }}
              >
                <Typography
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    fontSize: '0.95rem',
                    fontWeight: 600,
                    color: 'var(--game-text-primary)',
                  }}
                >
                  {ecosystem.ecosystem_name}
                </Typography>
                <GameChip
                  label={ecosystem.status}
                  color={isHealthy ? 'success' : 'danger'}
                  size="sm"
                />
              </Box>

              {(ecosystem.provider_type || ecosystem.database) && (
                <Typography
                  sx={{
                    display: 'block',
                    color: 'var(--game-text-muted)',
                    fontSize: '0.75rem',
                    mb: 1,
                  }}
                >
                  {[ecosystem.provider_type, ecosystem.database]
                    .filter(Boolean)
                    .join(' • ')}
                </Typography>
              )}

              {ecosystem.latency_ms !== undefined && (
                <Typography
                  sx={{
                    display: 'block',
                    color: 'var(--game-text-secondary)',
                    fontSize: '0.75rem',
                    mb: 1,
                  }}
                >
                  Latency: {ecosystem.latency_ms}ms
                </Typography>
              )}

              {pool && (
                <Box sx={{ mt: 1 }}>
                  <Box
                    sx={{
                      display: 'flex',
                      justifyContent: 'space-between',
                      mb: 0.5,
                    }}
                  >
                    <Typography
                      sx={{ color: 'var(--game-text-muted)', fontSize: '0.7rem' }}
                    >
                      Connection Pool
                    </Typography>
                    <Typography
                      sx={{ color: 'var(--game-text-primary)', fontSize: '0.7rem' }}
                    >
                      {pool.active}/{pool.total}
                    </Typography>
                  </Box>
                  <GameProgressBar
                    value={poolPct}
                    glowColor={poolGlow(poolPct)}
                    size="sm"
                  />
                </Box>
              )}

              {ecosystem.database_size_mb !== undefined && (
                <Typography
                  sx={{
                    display: 'block',
                    color: 'var(--game-text-secondary)',
                    fontSize: '0.75rem',
                    mt: 1,
                  }}
                >
                  Size: {formatNumber(ecosystem.database_size_mb)} MB
                </Typography>
              )}
            </GameCard>
          )
        })}
      </Box>
    </GamePanel>
  )
}
