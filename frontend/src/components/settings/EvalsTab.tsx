/**
 * Evals Tab — manage eval datasets, trigger runs, view results.
 *
 * Routes:
 *   /settings/evals              — dataset list (this component)
 *   /settings/evals/:slug         — run history + comparison (EvalRunsView)
 */

import React, { useState } from 'react'
import PlayIcon from '@mui/icons-material/PlayArrow'
import CheckIcon from '@mui/icons-material/Check'
import WarningIcon from '@mui/icons-material/Warning'
import ErrorIcon from '@mui/icons-material/Error'
import AddIcon from '@mui/icons-material/Add'
import OpenIcon from '@mui/icons-material/OpenInNew'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  LinearProgress,
  Stack,
  Typography
} from '@mui/material'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { GameCard, GameChip, GameDataTable, GameTooltip } from '../game'

interface EvalDatasetSummary {
  id: number
  slug: string
  name: string
  description?: string
  agent_slug?: string
  test_case_count: number
  has_baseline: boolean
  latest_run?: {
    id: number
    overall_score: number | null
    passed: number
    failed: number
    regression_severity: string | null
    created_at: string | null
  }
  tags?: string[]
  created_at?: string
}

export default function EvalsTab() {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [runningSlug, setRunningSlug] = useState<string | null>(null)

  const { data, isLoading, error } = useQuery({
    queryKey: ['eval-datasets'],
    queryFn: () => api.get('/api/evals/datasets').then(r => r.data),
    staleTime: 10_000,
  })

  const runMutation = useMutation({
    mutationFn: (slug: string) =>
      api.post(`/api/evals/datasets/${slug}/run`, {}).then(r => r.data),
    onMutate: (slug) => setRunningSlug(slug),
    onSettled: () => {
      setRunningSlug(null)
      queryClient.invalidateQueries({ queryKey: ['eval-datasets'] })
    },
  })

  const datasets: EvalDatasetSummary[] = data?.datasets || []

  return (
    <Box data-agent-section="evals-settings">
      <Stack spacing={2}>
        <Box>
          <Typography component="h3" variant="h6" sx={{ color: 'var(--game-text-primary)', mb: 0.5 }}>
            Evaluation Pipeline
          </Typography>
          <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
            Curated test datasets for regression detection. Each run is scored against
            a baseline so you can catch prompt changes that degrade agent behaviour.
          </Typography>
        </Box>

        {error && (
          <Alert severity="error">Failed to load eval datasets: {String((error as any)?.message || error)}</Alert>
        )}

        {isLoading && !data && (
          <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}>
            <CircularProgress size={24} />
          </Box>
        )}

        {datasets.length === 0 && !isLoading && (
          <Alert severity="info">
            No eval datasets yet. Seed data lives in{' '}
            <code>imports/packages/platform/evals/</code> — run a platform reset to load them,
            or create one via the API.
          </Alert>
        )}

        {datasets.length > 0 && (
          <GameDataTable
            size="sm"
            data={datasets}
            getRowKey={(ds: any) => ds.slug}
            columns={[
              {
                key: 'dataset',
                label: 'Dataset',
                render: (_v, ds: any) => (
                  <Stack>
                    <Typography variant="body2" sx={{ fontWeight: 600 }}>
                      {ds.name}
                    </Typography>
                    <Typography
                      variant="caption"
                      sx={{ color: 'var(--game-text-muted)', fontFamily: 'monospace' }}
                    >
                      {ds.slug}
                    </Typography>
                  </Stack>
                ),
              },
              {
                key: 'agent_slug',
                label: 'Agent',
                render: (_v, ds: any) =>
                  ds.agent_slug ? (
                    <GameChip label={ds.agent_slug} size="small" sx={{ fontSize: '0.7rem' }} />
                  ) : (
                    <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                      —
                    </Typography>
                  ),
              },
              {
                key: 'test_case_count',
                label: 'Cases',
                align: 'center',
                render: (_v, ds: any) => (
                  <Typography variant="body2">{ds.test_case_count}</Typography>
                ),
              },
              {
                key: 'latest_score',
                label: 'Latest Score',
                align: 'center',
                render: (_v, ds: any) => <ScoreCell run={ds.latest_run} />,
              },
              {
                key: 'baseline_delta',
                label: 'Baseline Δ',
                align: 'center',
                render: (_v, ds: any) => (
                  <RegressionCell run={ds.latest_run} hasBaseline={ds.has_baseline} />
                ),
              },
              {
                key: 'actions',
                label: 'Actions',
                align: 'right',
                render: (_v, ds: any) => (
                  <Stack direction="row" spacing={1} justifyContent="flex-end">
                    <GameTooltip title="View run history">
                      <Button
                        size="small"
                        variant="outlined"
                        onClick={() => navigate(`/settings/evals/${ds.slug}`)}
                        sx={{ minWidth: 0, px: 1 }}
                      >
                        <OpenIcon sx={{ fontSize: 16 }} />
                      </Button>
                    </GameTooltip>
                    <GameTooltip title="Run eval (may take 30-60s)">
                      <span>
                        <Button
                          size="small"
                          variant="contained"
                          startIcon={
                            runningSlug === ds.slug ? (
                              <CircularProgress size={14} />
                            ) : (
                              <PlayIcon sx={{ fontSize: 16 }} />
                            )
                          }
                          disabled={!!runningSlug}
                          onClick={() => runMutation.mutate(ds.slug)}
                        >
                          {runningSlug === ds.slug ? 'Running...' : 'Run'}
                        </Button>
                      </span>
                    </GameTooltip>
                  </Stack>
                ),
              },
            ]}
          />
        )}

        <GameCard variant="default" size="sm" sx={{ p: 2 }}>
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            <strong>Tip:</strong> Promote an interesting production conversation to an eval test case via{' '}
            <code>POST /api/evals/promote</code> or the <code>promote_to_eval</code> MCP tool.
            Pin a known-good run as baseline to detect regressions automatically.
          </Typography>
        </GameCard>
      </Stack>
    </Box>
  )
}

function ScoreCell({ run }: { run?: EvalDatasetSummary['latest_run'] }) {
  if (!run || run.overall_score == null) {
    return <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>Not run</Typography>
  }
  const score = run.overall_score
  const pct = Math.round(score * 100)
  const color = score >= 0.8 ? 'var(--game-success)' : score >= 0.6 ? 'var(--game-warning)' : 'var(--game-error)'
  return (
    <Stack alignItems="center" spacing={0.5} sx={{ minWidth: 80 }}>
      <Typography variant="body2" sx={{ fontWeight: 600, color }}>
        {pct}%
      </Typography>
      <LinearProgress
        variant="determinate"
        value={pct}
        sx={{
          height: 3,
          borderRadius: 2,
          width: '100%',
          bgcolor: 'var(--game-surface-elevated)',
          '& .MuiLinearProgress-bar': { bgcolor: color },
        }}
      />
      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem' }}>
        {run.passed}/{run.passed + run.failed} passed
      </Typography>
    </Stack>
  )
}

function RegressionCell({ run, hasBaseline }: { run?: EvalDatasetSummary['latest_run']; hasBaseline: boolean }) {
  if (!hasBaseline) {
    return <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>No baseline</Typography>
  }
  if (!run) return null
  const sev = run.regression_severity
  if (!sev || sev === 'none') {
    return (
      <GameChip
        icon={<CheckIcon sx={{ fontSize: 14 }} />}
        label="No regression"
        size="small"
        sx={{ bgcolor: 'success.dark', color: 'white', fontSize: '0.7rem' }}
      />
    )
  }
  const iconMap: Record<string, React.ReactNode> = {
    low: <WarningIcon sx={{ fontSize: 14 }} />,
    medium: <WarningIcon sx={{ fontSize: 14 }} />,
    high: <ErrorIcon sx={{ fontSize: 14 }} />,
    critical: <ErrorIcon sx={{ fontSize: 14 }} />,
  }
  const bgMap: Record<string, string> = {
    low: 'info.dark',
    medium: 'warning.dark',
    high: 'error.dark',
    critical: 'error.main',
  }
  return (
    <GameChip
      icon={iconMap[sev] as any}
      label={sev}
      size="small"
      sx={{ bgcolor: bgMap[sev] || 'grey.dark', color: 'white', fontSize: '0.7rem', textTransform: 'capitalize' }}
    />
  )
}
