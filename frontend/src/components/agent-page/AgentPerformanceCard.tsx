import React from 'react'
import {
  Box,
  Divider,
  LinearProgress,
  Paper,
  Stack,
  Typography
} from '@mui/material'
import HealthyIcon from '@mui/icons-material/CheckCircle'
import DisabledIcon from '@mui/icons-material/Error'
import DegradedIcon from '@mui/icons-material/Warning'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { GameChip, GameTooltip } from '../game'

/**
 * AgentPerformanceCard
 *
 * Aggregate performance/health surface for one agent. Shows:
 *   - Current operational status (healthy/degraded/disabled)
 *   - Recent degradation events (if any)
 *   - Eval dataset scores vs baseline (if any dataset targets this agent)
 *   - Memory counts by visibility (public/ecosystem/private)
 *
 * Backed by `GET /api/public/agents/{slug}/performance`.
 *
 * Rendered inline on the Details tab of PublicAgentPage. The aim is
 * to make the observability infrastructure (degradation state, evals,
 * memories) legible at the profile layer — it existed in the DB but
 * had no user-visible surface until now.
 */

interface AgentPerformanceCardProps {
  agentSlug: string
}

type DegradationEvent = {
  status: string
  reason: string | null
  triggered_by: string | null
  threshold_key: string | null
  threshold_value: number | null
  actual_value: number | null
  degraded_at: string | null
  recovered_at: string | null
  created_at: string | null
}

type EvalEntry = {
  dataset_slug: string
  dataset_name: string
  baseline_score: number | null
  latest_score: number | null
  latest_regression_severity: string | null
  latest_baseline_delta: number | null
  latest_run_at: string | null
}

type PerformanceResponse = {
  agent: {
    id: number
    slug: string
    name: string
    ecosystem_slug: string | null
    enabled: boolean
  }
  current_status: 'healthy' | 'degraded' | 'disabled' | 'maintenance'
  degradation_history: DegradationEvent[]
  eval_datasets: EvalEntry[]
  memory_counts: {
    total: number
    public: number
    ecosystem: number
    private: number
  }
}

function statusChip(status: string, enabled: boolean) {
  if (!enabled) {
    return (
      <GameChip
        icon={<DisabledIcon />}
        size="small"
        label="Agent disabled"
        color="error"
        variant="filled"
      />
    )
  }
  switch (status) {
    case 'healthy':
      return (
        <GameChip
          icon={<HealthyIcon />}
          size="small"
          label="Healthy"
          color="success"
          variant="outlined"
        />
      )
    case 'degraded':
      return (
        <GameChip
          icon={<DegradedIcon />}
          size="small"
          label="Degraded"
          color="warning"
          variant="filled"
        />
      )
    case 'disabled':
      return (
        <GameChip
          icon={<DisabledIcon />}
          size="small"
          label="Disabled"
          color="error"
          variant="filled"
        />
      )
    case 'maintenance':
      return (
        <GameChip size="small" label="Maintenance" color="info" variant="outlined" />
      )
    default:
      return <GameChip size="small" label={status} variant="outlined" />
  }
}

function scoreColor(score: number | null): 'success' | 'warning' | 'error' | 'default' {
  if (score === null) return 'default'
  if (score >= 0.7) return 'success'
  if (score >= 0.4) return 'warning'
  return 'error'
}

function formatDelta(delta: number | null): string {
  if (delta === null) return ''
  const sign = delta >= 0 ? '+' : ''
  return `${sign}${(delta * 100).toFixed(1)}pp`
}

function relativeDate(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  const diffMs = Date.now() - d.getTime()
  const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24))
  if (diffDays === 0) return 'today'
  if (diffDays === 1) return 'yesterday'
  if (diffDays < 7) return `${diffDays}d ago`
  if (diffDays < 30) return `${Math.floor(diffDays / 7)}w ago`
  return `${Math.floor(diffDays / 30)}mo ago`
}

export function AgentPerformanceCard({ agentSlug }: AgentPerformanceCardProps) {
  const { data, isLoading } = useQuery({
    queryKey: ['public-agent-performance', agentSlug],
    queryFn: async () => {
      const response = await api.get<PerformanceResponse>(
        `/api/public/agents/${agentSlug}/performance`,
      )
      return response.data
    },
    enabled: Boolean(agentSlug),
    staleTime: 60_000,
  })

  if (isLoading) {
    return (
      <Paper elevation={0} sx={{ p: 2.5, border: 1, borderColor: 'divider', borderRadius: 2 }}>
        <LinearProgress />
      </Paper>
    )
  }

  if (!data) return null

  // Only show if there's actual signal — hide the entire card when the
  // agent has no degradation history, no evals, and zero persisted
  // memories. Noise reduction for freshly-seeded agents.
  const hasSignal =
    data.degradation_history.length > 0 ||
    data.eval_datasets.length > 0 ||
    data.memory_counts.total > 0 ||
    !data.agent.enabled ||
    data.current_status !== 'healthy'

  if (!hasSignal) return null

  const recentDegradations = data.degradation_history.slice(0, 3)

  return (
    <Paper
      elevation={0}
      sx={{
        p: 2.5,
        border: 1,
        borderColor: 'divider',
        borderRadius: 2,
      }}
    >
      {/* Header: status + memory counts */}
      <Stack
        direction="row"
        justifyContent="space-between"
        alignItems="center"
        sx={{ mb: 2, flexWrap: 'wrap', gap: 1 }}
      >
        <Stack direction="row" spacing={1} alignItems="center">
          <Typography variant="h6" sx={{ fontWeight: 600 }}>
            Operational history
          </Typography>
          {statusChip(data.current_status, data.agent.enabled)}
        </Stack>
        <GameTooltip
          title={
            `${data.memory_counts.public} public, ` +
            `${data.memory_counts.ecosystem} ecosystem-only, ` +
            `${data.memory_counts.private} private`
          }
        >
          <GameChip
            label={`${data.memory_counts.total} memories`}
            size="small"
            variant="outlined"
          />
        </GameTooltip>
      </Stack>

      {/* Eval datasets */}
      {data.eval_datasets.length > 0 && (
        <>
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ textTransform: 'uppercase', letterSpacing: 0.5, fontWeight: 600 }}
          >
            Eval performance
          </Typography>
          <Stack spacing={1} sx={{ mt: 1, mb: 2 }}>
            {data.eval_datasets.map((ev) => (
              <Box
                key={ev.dataset_slug}
                sx={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'center',
                  py: 0.5,
                }}
              >
                <Typography variant="body2" sx={{ flex: 1, pr: 1 }}>
                  {ev.dataset_name}
                </Typography>
                <Stack direction="row" spacing={1} alignItems="center">
                  {ev.latest_score !== null && (
                    <GameChip
                      size="small"
                      label={`${(ev.latest_score * 100).toFixed(0)}%`}
                      color={scoreColor(ev.latest_score)}
                      variant="filled"
                    />
                  )}
                  {ev.latest_baseline_delta !== null &&
                    Math.abs(ev.latest_baseline_delta) > 0.01 && (
                      <GameTooltip
                        title={`vs baseline (${(
                          (ev.baseline_score ?? 0) * 100
                        ).toFixed(0)}%)`}
                      >
                        <GameChip
                          size="small"
                          label={formatDelta(ev.latest_baseline_delta)}
                          color={
                            ev.latest_regression_severity === 'critical' ||
                            ev.latest_regression_severity === 'high'
                              ? 'error'
                              : ev.latest_regression_severity === 'medium'
                              ? 'warning'
                              : 'default'
                          }
                          variant="outlined"
                        />
                      </GameTooltip>
                    )}
                </Stack>
              </Box>
            ))}
          </Stack>
        </>
      )}

      {/* Degradation history */}
      {recentDegradations.length > 0 && (
        <>
          {data.eval_datasets.length > 0 && <Divider sx={{ my: 1.5 }} />}
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ textTransform: 'uppercase', letterSpacing: 0.5, fontWeight: 600 }}
          >
            Recent degradation events
          </Typography>
          <Stack spacing={1} sx={{ mt: 1 }}>
            {recentDegradations.map((d, idx) => (
              <Box key={idx} sx={{ fontSize: '0.9rem' }}>
                <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.25 }}>
                  <GameChip
                    size="small"
                    label={d.status}
                    color={
                      d.status === 'disabled'
                        ? 'error'
                        : d.status === 'degraded'
                        ? 'warning'
                        : 'default'
                    }
                    variant="outlined"
                    sx={{ height: 20, fontSize: '0.7rem' }}
                  />
                  <Typography variant="caption" color="text.secondary">
                    {relativeDate(d.created_at)}
                  </Typography>
                  {d.recovered_at && (
                    <GameTooltip title={`Recovered ${relativeDate(d.recovered_at)}`}>
                      <GameChip
                        size="small"
                        label="recovered"
                        color="success"
                        variant="outlined"
                        sx={{ height: 18, fontSize: '0.65rem' }}
                      />
                    </GameTooltip>
                  )}
                </Stack>
                {d.reason && (
                  <Typography
                    variant="caption"
                    color="text.secondary"
                    sx={{ display: 'block', lineHeight: 1.4 }}
                  >
                    {d.reason}
                  </Typography>
                )}
              </Box>
            ))}
          </Stack>
        </>
      )}
    </Paper>
  )
}
