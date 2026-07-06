import React from 'react'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import { Avatar, Box, Stack, Typography } from '@mui/material'
import { GameAlert, GameBadge, GameDataTable, GamePanel } from '../../../components/game'
import type { GameTableColumn } from '../../../components/game'
import { PanelProps } from '../orchestrator/types'
import { formatNumber } from '../utils/formatters'
/**
 * Popular Agents Panel
 *
 * Shows the most frequently used agents with enhanced information.
 * Available in both platform and ecosystem scopes.
 */



interface AgentRow extends Record<string, unknown> {
  agent_id: number
  agent_name: string
  agent_slug?: string
  ecosystem_name?: string
  conversation_count: number
}

/**
 * PopularAgentsPanel
 *
 * Displays a ranked list of agents by conversation count.
 * Shows agent name, slug, ecosystem (platform only), and usage count.
 */
export const PopularAgentsPanel: React.FC<PanelProps> = ({ data, scope }) => {
  const { density, scopeType } = scope

  const agents: AgentRow[] = (data.popularAgents ?? []).slice(
    0,
    density === 'summary' ? 7 : 10
  )

  if (agents.length === 0) {
    return (
      <GamePanel
        title="Popular Agents"
        icon={<SmartToyIcon />}
        variant="default"
        glowColor="var(--game-primary)"
        agentId="popular-agents-panel"
        agentSection="agents"
      >
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
          <GameAlert severity="info" variant="standard">
            No agent usage data available yet
          </GameAlert>
        </Box>
      </GamePanel>
    )
  }

  // Define columns based on scope
  const columns: GameTableColumn<AgentRow>[] = [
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
                ? 'var(--game-primary)'
                : 'var(--game-text-secondary)',
          }}
        >
          {index + 1}
        </Typography>
      ),
    },
    {
      key: 'agent',
      label: 'Agent',
      render: (_value, row) => (
        <Stack direction="row" spacing={1.5} alignItems="center">
          <Avatar
            sx={{
              width: 32,
              height: 32,
              bgcolor: 'var(--game-primary)',
              color: 'var(--game-surface-dark)',
              fontSize: '0.875rem',
              fontWeight: 700,
              boxShadow: '0 0 8px var(--game-primary-glow)',
            }}
          >
            {row.agent_name.charAt(0).toUpperCase()}
          </Avatar>
          <Box>
            <Typography
              variant="body2"
              sx={{
                fontWeight: 600,
                color: 'var(--game-text-primary)',
                lineHeight: 1.2,
              }}
            >
              {row.agent_name}
            </Typography>
            {row.agent_slug && (
              <Typography
                variant="caption"
                sx={{
                  color: 'var(--game-text-muted)',
                  fontFamily: 'monospace',
                  fontSize: '0.7rem',
                }}
              >
                @{row.agent_slug}
              </Typography>
            )}
          </Box>
        </Stack>
      ),
    },
    ...(scopeType === 'platform'
      ? ([
          {
            key: 'ecosystem',
            label: 'Ecosystem',
            render: (_value: unknown, row: AgentRow) => (
              <GameBadge
                size="sm"
                variant="outlined"
                severity="info"
              >
                {row.ecosystem_name || '-'}
              </GameBadge>
            ),
          },
        ] as GameTableColumn<AgentRow>[])
      : []),
    {
      key: 'conversations',
      label: 'Conversations',
      align: 'right' as const,
      render: (_value, row) => (
        <GameBadge
          size="sm"
          variant={row.conversation_count > 0 ? 'filled' : 'outlined'}
          severity={row.conversation_count > 0 ? 'success' : 'info'}
        >
          {formatNumber(row.conversation_count)}
        </GameBadge>
      ),
    },
  ]

  return (
    <GamePanel
      title="Popular Agents"
      subtitle="All time"
      icon={<SmartToyIcon />}
      variant="default"
      glowColor="var(--game-primary)"
      agentId="popular-agents-panel"
      agentSection="agents"
      maxHeight={400}
    >
      <GameDataTable<AgentRow>
        columns={columns}
        data={agents}
        getRowKey={(row) => row.agent_id}
        size="sm"
        hoverable
        agentId="popular-agents-table"
      />
    </GamePanel>
  )
}
