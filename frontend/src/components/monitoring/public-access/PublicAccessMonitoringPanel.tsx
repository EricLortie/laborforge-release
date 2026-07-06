import React, { useMemo, useState } from 'react'
import {
  Alert,
  Box,
  FormControl,
  Grid,
  InputLabel,
  MenuItem,
  Select,
  Typography,
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  getPublicAccessCorrelation,
  getPublicRateLimitEvents,
  getPublicRateLimits,
  type PublicRateLimitEventItem,
  type PublicRateLimitWindowItem,
} from '../../../api'
import { useEcosystem } from '../../EcosystemProvider'
import { GameChip, GameDataTable, GamePanel, HealthMetricCard, StatusPill } from '../../game'
import type { StatusPillSeverity } from '../../game/StatusPill'

type Scope = 'platform' | 'ecosystem'

function windowSeverity(item: PublicRateLimitWindowItem): StatusPillSeverity {
  if (item.depleted) return 'blocked'
  if (item.utilization_pct >= 80) return 'degraded'
  return 'healthy'
}

function triggerLabel(trigger: string): string {
  return trigger.replace(/_/g, ' ')
}

interface PublicAccessMonitoringPanelProps {
  isSuperuser: boolean
  ecosystemId: number
  ecosystemSlug?: string
}

export function PublicAccessMonitoringPanel({
  isSuperuser,
  ecosystemId,
  ecosystemSlug,
}: PublicAccessMonitoringPanelProps) {
  const navigate = useNavigate()
  const [scope, setScope] = useState<Scope>(isSuperuser ? 'platform' : 'ecosystem')
  const [selectedAgentId, setSelectedAgentId] = useState<number | ''>('')
  const [hours, setHours] = useState(24)

  const effectiveEcoId = scope === 'ecosystem' ? ecosystemId : undefined

  const windowsQuery = useQuery({
    queryKey: ['publicAccess', 'windows', scope, effectiveEcoId],
    queryFn: () =>
      getPublicRateLimits({
        ecosystemId: effectiveEcoId,
        limit: 100,
      }),
    refetchInterval: 30_000,
  })

  const eventsQuery = useQuery({
    queryKey: ['publicAccess', 'events', scope, effectiveEcoId, hours],
    queryFn: () =>
      getPublicRateLimitEvents({
        ecosystemId: effectiveEcoId,
        hours,
        limit: 100,
      }),
    refetchInterval: 30_000,
  })

  const correlationQuery = useQuery({
    queryKey: ['publicAccess', 'correlation', selectedAgentId, hours, effectiveEcoId],
    queryFn: () =>
      getPublicAccessCorrelation({
        agentId: Number(selectedAgentId),
        hours,
        ecosystemId: effectiveEcoId,
      }),
    enabled: selectedAgentId !== '',
  })

  const windows = windowsQuery.data?.items ?? []
  const events = eventsQuery.data?.items ?? []
  const depletedCount = windows.filter((w) => w.depleted).length

  const agentOptions = useMemo(() => {
    const map = new Map<number, string>()
    for (const w of windows) {
      if (w.resource_id && w.agent_name) map.set(w.resource_id, w.agent_name)
    }
    for (const e of events) {
      if (e.resource_id && e.agent_name) map.set(e.resource_id, e.agent_name)
    }
    return Array.from(map.entries()).map(([id, name]) => ({ id, name }))
  }, [windows, events])

  const windowColumns = [
    {
      key: 'agent',
      label: 'Agent',
      render: (row: PublicRateLimitWindowItem) => row.agent_name || `#${row.resource_id}`,
    },
    {
      key: 'identifier',
      label: 'Session',
      render: (row: PublicRateLimitWindowItem) => (
        <Typography variant="body2" sx={{ fontFamily: 'monospace', fontSize: '0.8rem' }}>
          {row.identifier}
        </Typography>
      ),
    },
    {
      key: 'utilization',
      label: 'Utilization',
      render: (row: PublicRateLimitWindowItem) => (
        <Box sx={{ minWidth: 120 }}>
          <HealthMetricCard
            label={`${row.interaction_count}/${row.limit_hour}`}
            score={Math.min(100, row.utilization_pct)}
            size="sm"
          />
        </Box>
      ),
    },
    {
      key: 'status',
      label: 'Status',
      render: (row: PublicRateLimitWindowItem) => (
        <StatusPill severity={windowSeverity(row)} label={row.depleted ? 'Depleted' : 'Active'} />
      ),
    },
    {
      key: 'window_end',
      label: 'Resets',
      render: (row: PublicRateLimitWindowItem) =>
        row.window_end ? new Date(row.window_end).toLocaleString() : '—',
    },
  ]

  const eventColumns = [
    {
      key: 'created_at',
      label: 'Time',
      render: (row: PublicRateLimitEventItem) =>
        row.created_at ? new Date(row.created_at).toLocaleString() : '—',
    },
    {
      key: 'trigger',
      label: 'Trigger',
      render: (row: PublicRateLimitEventItem) => (
        <GameChip
          label={triggerLabel(row.trigger)}
          size="small"
          variant={row.denied ? 'warning' : 'default'}
        />
      ),
    },
    {
      key: 'agent',
      label: 'Agent',
      render: (row: PublicRateLimitEventItem) => row.agent_name || `#${row.resource_id}`,
    },
    {
      key: 'count_after',
      label: 'Count',
      render: (row: PublicRateLimitEventItem) => row.count_after ?? '—',
    },
    {
      key: 'conversation',
      label: 'Conversation',
      render: (row: PublicRateLimitEventItem) =>
        row.conversation_id ? (
          <GameChip
            label={`#${row.conversation_id}`}
            size="small"
            onClick={() => {
              const slug = row.resource_refs?.conversation?.slug
              const eco = row.resource_refs?.conversation?.ecosystemSlug || ecosystemSlug
              if (slug && eco) {
                navigate(`/ecosystem/${eco}/conversation/${slug}/view`)
              }
            }}
          />
        ) : (
          '—'
        ),
    },
  ]

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      <GamePanel title="Public access forensics" variant="default">
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', mb: 2 }}>
          Rate-limit windows, event triggers, and conversation correlation for public discover chat.
          Discover page loads no longer consume chat quota — only message sends and chat creation do.
        </Typography>
        <Grid container spacing={2} sx={{ mb: 2 }}>
          {isSuperuser && (
            <Grid item xs={12} sm={4}>
              <FormControl fullWidth size="small">
                <InputLabel>Scope</InputLabel>
                <Select
                  value={scope}
                  label="Scope"
                  onChange={(e) => setScope(e.target.value as Scope)}
                >
                  <MenuItem value="platform">Platform-wide</MenuItem>
                  <MenuItem value="ecosystem">This ecosystem</MenuItem>
                </Select>
              </FormControl>
            </Grid>
          )}
          <Grid item xs={12} sm={4}>
            <FormControl fullWidth size="small">
              <InputLabel>Lookback (hours)</InputLabel>
              <Select value={hours} label="Lookback (hours)" onChange={(e) => setHours(Number(e.target.value))}>
                {[6, 24, 48, 168].map((h) => (
                  <MenuItem key={h} value={h}>
                    {h}h
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>
          <Grid item xs={12} sm={4}>
            <FormControl fullWidth size="small">
              <InputLabel>Correlate agent</InputLabel>
              <Select
                value={selectedAgentId}
                label="Correlate agent"
                onChange={(e) => setSelectedAgentId(e.target.value as number | '')}
              >
                <MenuItem value="">Select agent…</MenuItem>
                {agentOptions.map((a) => (
                  <MenuItem key={a.id} value={a.id}>
                    {a.name}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>
          </Grid>
        </Grid>

        <Grid container spacing={2}>
          <Grid item xs={12} md={4}>
            <HealthMetricCard
              label="Active windows"
              score={windows.length > 0 ? Math.min(100, (depletedCount / windows.length) * 100) : 0}
              tooltip={`${depletedCount} depleted / ${windows.length} tracked`}
            />
          </Grid>
          <Grid item xs={12} md={4}>
            <HealthMetricCard
              label="Events (lookback)"
              score={Math.min(100, events.length)}
              tooltip={`${events.length} forensic events`}
            />
          </Grid>
          <Grid item xs={12} md={4}>
            {selectedAgentId !== '' && correlationQuery.data?.success && (
              <Box>
                <Typography variant="subtitle2" sx={{ color: 'var(--game-text-primary)' }}>
                  Chat starts vs limit counter
                </Typography>
                <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                  {correlationQuery.data.recent_chat_starts} chat_start rows ·{' '}
                  {correlationQuery.data.window?.count ?? '—'}/{correlationQuery.data.window?.limit ?? '—'} bucket
                </Typography>
                {correlationQuery.data.recent_events_by_trigger && (
                  <Box sx={{ mt: 1, display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                    {Object.entries(correlationQuery.data.recent_events_by_trigger).map(([k, v]) => (
                      <GameChip key={k} label={`${triggerLabel(k)}: ${v}`} size="small" />
                    ))}
                  </Box>
                )}
                {ecosystemSlug && (
                  <Box sx={{ mt: 1 }}>
                    <GameChip
                      label="Open public chats in Conversations"
                      size="small"
                      onClick={() =>
                        navigate(
                          `/ecosystem/${ecosystemSlug}/conversations?source=public_chat_page&agent=${selectedAgentId}`
                        )
                      }
                    />
                  </Box>
                )}
              </Box>
            )}
          </Grid>
        </Grid>
      </GamePanel>

      {(windowsQuery.error || eventsQuery.error) && (
        <Alert severity="error">Failed to load public access data. Superuser or ecosystem admin required.</Alert>
      )}

      <GamePanel title="Rate limit windows" variant="default">
        <GameDataTable
          columns={windowColumns}
          data={windows}
          getRowKey={(row) => String(row.id)}
          emptyMessage="No active rate-limit windows in this scope."
        />
      </GamePanel>

      <GamePanel title="Recent rate-limit events" variant="default">
        <GameDataTable
          columns={eventColumns}
          data={events}
          getRowKey={(row) => String(row.id)}
          emptyMessage="No rate-limit events in the selected lookback window."
        />
      </GamePanel>

      {selectedAgentId !== '' && correlationQuery.data?.linked_conversations?.length ? (
        <GamePanel title="Linked conversations" variant="default">
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
            {correlationQuery.data.linked_conversations.map((conv) => (
              <Box
                key={conv.id}
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 1,
                  p: 1,
                  borderRadius: 1,
                  border: '1px solid var(--game-border-subtle)',
                }}
              >
                <Box>
                  <Typography variant="body2">{conv.title || `Conversation ${conv.id}`}</Typography>
                  <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                    {conv.message_count} messages · source: {conv.source || 'unknown'}
                  </Typography>
                </Box>
                <GameChip
                  label="Open"
                  size="small"
                  onClick={() => {
                    if (conv.slug && ecosystemSlug) {
                      navigate(`/ecosystem/${ecosystemSlug}/conversation/${conv.slug}/view`)
                    }
                  }}
                />
              </Box>
            ))}
          </Box>
        </GamePanel>
      ) : null}
    </Box>
  )
}
