import React from 'react'
import BusinessIcon from '@mui/icons-material/Business'
import { Box, Typography } from '@mui/material'
import { GameAlert, GameBadge, GameDataTable, GamePanel } from '../../../components/game'
import type { GameTableColumn } from '../../../components/game'
import { PanelProps } from '../orchestrator/types'
import { formatNumber } from '../utils/formatters'
/**
 * Ecosystem Activity Panel
 *
 * Shows the most active ecosystems ranked by conversation count.
 * Platform scope only (superusers).
 */



interface EcosystemRow extends Record<string, unknown> {
  ecosystem_id: number
  ecosystem_name: string
  conversation_count: number
  message_count: number
  workflow_executions: number
  tool_calls: number
  user_count: number
  agent_count: number
}

/**
 * EcosystemActivityPanel
 *
 * Displays a ranked list of ecosystems by activity level,
 * showing conversations, messages, workflows, tool calls, users, and agents.
 */
export const EcosystemActivityPanel: React.FC<PanelProps> = ({ data, scope }) => {
  const { density, timeRange } = scope

  // Merge ecosystem_comparison with time-filtered metrics
  const ecosystems: EcosystemRow[] = (data.stats?.ecosystem_comparison ?? [])
    .map((item: any) => {
      const byWindow =
        (data as any)?.ecosystemMetricsByWindow?.[timeRange]?.[item.ecosystem_id] || {}
      const legacy = data.ecosystemMetrics?.[item.ecosystem_id] || {}
      return {
        ...item,
        workflow_executions: byWindow.workflow_executions ?? legacy.workflow_executions_7d ?? 0,
        tool_calls: byWindow.tool_calls ?? legacy.tool_calls_7d ?? 0,
      }
    })
    .slice(0, density === 'summary' ? 5 : 10)

  if (ecosystems.length === 0) {
    return (
      <GamePanel
        title="Ecosystem Activity"
        icon={<BusinessIcon />}
        variant="default"
        glowColor="var(--game-secondary)"
        agentId="ecosystem-activity-panel"
        agentSection="ecosystems"
      >
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <GameAlert severity="info" variant="standard">
            No ecosystem activity recorded
          </GameAlert>
        </Box>
      </GamePanel>
    )
  }

  const columns: GameTableColumn<EcosystemRow>[] = [
    {
      key: 'rank',
      label: '#',
      width: 50,
      render: (_value, _row, index) => (
        <Typography
          sx={{
            fontFamily: 'var(--game-font-display)',
            fontWeight: 700,
            color:
              index < 3
                ? 'var(--game-secondary)'
                : 'var(--game-text-secondary)',
          }}
        >
          {index + 1}
        </Typography>
      ),
    },
    {
      key: 'ecosystem_name',
      label: 'Ecosystem',
      render: (_value, row) => (
        <Typography
          sx={{
            fontWeight: 600,
            color: 'var(--game-text-primary)',
            fontFamily: 'var(--game-font-heading)',
          }}
        >
          {row.ecosystem_name}
        </Typography>
      ),
    },
    {
      key: 'conversation_count',
      label: 'Conv',
      align: 'right',
      sortable: true,
      render: (_value, row) => (
        <Typography sx={{ color: 'var(--game-text-primary)', fontWeight: 500 }}>
          {formatNumber(row.conversation_count)}
        </Typography>
      ),
    },
    {
      key: 'message_count',
      label: 'Msg',
      align: 'right',
      sortable: true,
      render: (_value, row) => (
        <Typography sx={{ color: 'var(--game-text-secondary)' }}>
          {formatNumber(row.message_count)}
        </Typography>
      ),
    },
    {
      key: 'workflow_executions',
      label: 'Workflows',
      align: 'right',
      sortable: true,
      render: (_value, row) => (
        <Typography sx={{ color: 'var(--game-text-secondary)' }}>
          {formatNumber(row.workflow_executions)}
        </Typography>
      ),
    },
    {
      key: 'tool_calls',
      label: 'Tools',
      align: 'right',
      sortable: true,
      render: (_value, row) => (
        <Typography sx={{ color: 'var(--game-text-secondary)' }}>
          {formatNumber(row.tool_calls)}
        </Typography>
      ),
    },
    {
      key: 'user_count',
      label: 'Users',
      align: 'right',
      sortable: true,
      render: (_value, row) => (
        <GameBadge size="sm" variant="outlined" severity="info">
          {formatNumber(row.user_count)}
        </GameBadge>
      ),
    },
    {
      key: 'agent_count',
      label: 'Agents',
      align: 'right',
      sortable: true,
      render: (_value, row) => (
        <GameBadge size="sm" variant="outlined" severity="success">
          {formatNumber(row.agent_count)}
        </GameBadge>
      ),
    },
  ]

  return (
    <GamePanel
      title="Ecosystem Activity"
      subtitle={`Last ${timeRange}`}
      icon={<BusinessIcon />}
      variant="default"
      glowColor="var(--game-secondary)"
      agentId="ecosystem-activity-panel"
      agentSection="ecosystems"
      maxHeight={350}
    >
      <GameDataTable<EcosystemRow>
        columns={columns}
        data={ecosystems}
        getRowKey={(row) => row.ecosystem_id}
        size="sm"
        hoverable
        agentId="ecosystem-activity-table"
      />
    </GamePanel>
  )
}
