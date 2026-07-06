/**
 * Eval Runs View — run history for a single dataset + detail drill-in.
 *
 * Route: /settings/evals/:slug
 */

import React, { useState } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import BaselineIcon from '@mui/icons-material/Star'
import SetBaselineIcon from '@mui/icons-material/StarBorder'
import ExpandIcon from '@mui/icons-material/ExpandMore'
import PlayIcon from '@mui/icons-material/PlayArrow'
import CheckIcon from '@mui/icons-material/Check'
import FailIcon from '@mui/icons-material/Close'
import {
  AccordionDetails,
  AccordionSummary,
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  IconButton,
  Stack,
  Typography
} from '@mui/material'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import { api } from '../../api'
import { GameAccordion, GameCard, GameChip, GameDataTable, GameTooltip } from '../game'

export default function EvalRunsView() {
  const { slug } = useParams<{ slug: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [running, setRunning] = useState(false)
  const [expandedRun, setExpandedRun] = useState<number | null>(null)

  const { data: dataset } = useQuery({
    queryKey: ['eval-dataset', slug],
    queryFn: () => api.get(`/api/evals/datasets/${slug}`).then(r => r.data),
    enabled: !!slug,
  })

  const { data: runsData, isLoading } = useQuery({
    queryKey: ['eval-runs', slug],
    queryFn: () => api.get(`/api/evals/datasets/${slug}/runs`).then(r => r.data),
    enabled: !!slug,
    staleTime: 10_000,
  })

  const runMutation = useMutation({
    mutationFn: () => api.post(`/api/evals/datasets/${slug}/run`, {}).then(r => r.data),
    onMutate: () => setRunning(true),
    onSettled: () => {
      setRunning(false)
      queryClient.invalidateQueries({ queryKey: ['eval-runs', slug] })
    },
  })

  const setBaselineMutation = useMutation({
    mutationFn: (runId: number) =>
      api.patch(`/api/evals/datasets/${slug}/baseline`, { run_id: runId }).then(r => r.data),
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ['eval-runs', slug] })
      queryClient.invalidateQueries({ queryKey: ['eval-dataset', slug] })
    },
  })

  const runs = runsData?.runs || []
  const baselineRunId = runsData?.baseline_run_id

  return (
    <Box data-agent-section="eval-runs-view">
      <Stack spacing={2}>
        {/* Header */}
        <Stack direction="row" alignItems="center" spacing={1}>
          <IconButton size="small" onClick={() => navigate('/settings/evals')}>
            <BackIcon />
          </IconButton>
          <Box sx={{ flexGrow: 1 }}>
            <Typography component="h3" variant="h6" sx={{ color: 'var(--game-text-primary)' }}>
              {dataset?.name || slug}
            </Typography>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontFamily: 'monospace' }}>
              {slug} · {dataset?.test_cases?.length || 0} test cases · agent: {dataset?.agent_slug || '—'}
            </Typography>
          </Box>
          <Button
            variant="contained"
            startIcon={running ? <CircularProgress size={14} /> : <PlayIcon />}
            disabled={running}
            onClick={() => runMutation.mutate()}
          >
            {running ? 'Running...' : 'Run Eval'}
          </Button>
        </Stack>

        {dataset?.description && (
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
            {dataset.description}
          </Typography>
        )}

        {/* Rubric */}
        {dataset?.rubric && Object.keys(dataset.rubric).length > 0 && (
          <GameCard variant="default" size="sm" sx={{ p: 1.5 }}>
            <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                Rubric weights:
              </Typography>
              {Object.entries(dataset.rubric as Record<string, number>).map(([criterion, weight]) => (
                <GameChip
                  key={criterion}
                  label={`${criterion}: ${weight}`}
                  size="small"
                  sx={{ fontSize: '0.7rem', fontFamily: 'monospace' }}
                />
              ))}
            </Stack>
          </GameCard>
        )}

        {isLoading && (
          <Box sx={{ display: 'flex', justifyContent: 'center', p: 4 }}>
            <CircularProgress size={24} />
          </Box>
        )}

        {runs.length === 0 && !isLoading && (
          <Alert severity="info">No runs yet. Click "Run Eval" to execute.</Alert>
        )}

        {runs.length > 0 && (
          <Stack spacing={1}>
            <Typography variant="subtitle2" sx={{ color: 'var(--game-text-primary)' }}>
              Run History
            </Typography>

            {runs.map((run: any) => {
              const isBaseline = run.id === baselineRunId
              const isExpanded = expandedRun === run.id
              return (
                <GameCard
                  key={run.id}
                  variant="default"
                  size="sm"
                  sx={{ p: 0, borderLeft: isBaseline ? '3px solid var(--game-primary)' : undefined }}
                >
                  <GameAccordion compat
                    expanded={isExpanded}
                    onChange={(_, exp) => setExpandedRun(exp ? run.id : null)}
                    sx={{ bgcolor: 'transparent', boxShadow: 'none' }}
                  >
                    <AccordionSummary expandIcon={<ExpandIcon />}>
                      <Stack direction="row" spacing={2} alignItems="center" sx={{ width: '100%' }}>
                        {/* Score */}
                        <Box sx={{ minWidth: 60 }}>
                          <Typography
                            component="h3" variant="h6"
                            sx={{
                              fontWeight: 700,
                              color: run.overall_score >= 0.8 ? 'var(--game-success)' :
                                     run.overall_score >= 0.6 ? 'var(--game-warning)' : 'var(--game-error)',
                            }}
                          >
                            {run.overall_score != null ? Math.round(run.overall_score * 100) + '%' : '—'}
                          </Typography>
                          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem' }}>
                            {run.passed_cases}P / {run.failed_cases}F / {run.skipped_cases}S
                          </Typography>
                        </Box>

                        {/* Delta vs baseline */}
                        <Box sx={{ minWidth: 70 }}>
                          {run.baseline_delta != null ? (
                            <GameChip
                              label={(run.baseline_delta >= 0 ? '+' : '') + (run.baseline_delta * 100).toFixed(1) + '%'}
                              size="small"
                              sx={{
                                bgcolor: run.baseline_delta >= 0 ? 'success.dark' :
                                         run.regression_severity === 'critical' ? 'error.main' :
                                         run.regression_severity === 'high' ? 'error.dark' :
                                         'warning.dark',
                                color: 'white',
                                fontSize: '0.7rem',
                              }}
                            />
                          ) : (
                            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>—</Typography>
                          )}
                        </Box>

                        {/* Context */}
                        <Box sx={{ flexGrow: 1 }}>
                          <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                            {run.agent_slug} · {run.model}
                          </Typography>
                          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', display: 'block', fontSize: '0.65rem' }}>
                            {run.created_at ? new Date(run.created_at).toLocaleString() : ''} ·
                            {' '}{run.total_tokens.toLocaleString()} tok ·
                            ${run.total_cost_usd?.toFixed(4) || '0.0000'} ·
                            {' '}{(run.duration_ms / 1000).toFixed(1)}s ·
                            triggered by {run.triggered_by}
                          </Typography>
                        </Box>

                        {/* Baseline marker */}
                        <GameTooltip title={isBaseline ? 'Current baseline' : 'Set as baseline'}>
                          <IconButton
                            size="small"
                            onClick={(e) => {
                              e.stopPropagation()
                              if (!isBaseline) setBaselineMutation.mutate(run.id)
                            }}
                            sx={{ color: isBaseline ? 'var(--game-primary)' : 'var(--game-text-muted)' }}
                          >
                            {isBaseline ? <BaselineIcon /> : <SetBaselineIcon />}
                          </IconButton>
                        </GameTooltip>
                      </Stack>
                    </AccordionSummary>
                    <AccordionDetails>
                      {isExpanded && <RunDetail runId={run.id} />}
                    </AccordionDetails>
                  </GameAccordion>
                </GameCard>
              )
            })}
          </Stack>
        )}
      </Stack>
    </Box>
  )
}

function RunDetail({ runId }: { runId: number }) {
  const { data, isLoading } = useQuery({
    queryKey: ['eval-run-detail', runId],
    queryFn: () => api.get(`/api/evals/runs/${runId}`).then(r => r.data),
  })

  if (isLoading) return <CircularProgress size={20} />
  if (!data) return null

  return (
    <Stack spacing={2} sx={{ mt: 1 }}>
      <Divider />
      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
        Per-case results
      </Typography>
      <GameDataTable
        size="sm"
        data={((data.results ?? []) as any[]).map((r: any, idx: number) => ({ ...r, __idx: idx }))}
        getRowKey={(r: any) => r.__idx}
        emptyMessage="No per-case results."
        columns={[
          {
            key: 'passed',
            label: '',
            width: 40,
            render: (_v, r: any) =>
              r.passed ? (
                <CheckIcon sx={{ color: 'var(--game-success)', fontSize: 16 }} />
              ) : (
                <FailIcon sx={{ color: 'var(--game-error)', fontSize: 16 }} />
              ),
          },
          {
            key: 'test_case',
            label: 'Test Case',
            render: (_v, r: any) => (
              <>
                <Typography variant="body2" sx={{ fontWeight: 500 }}>
                  {r.test_case_name}
                </Typography>
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  {r.input_text}
                </Typography>
              </>
            ),
          },
          {
            key: 'score',
            label: 'Score',
            align: 'center',
            render: (_v, r: any) => (
              <Typography variant="body2" sx={{ fontWeight: 600 }}>
                {r.overall_score != null ? Math.round(r.overall_score * 100) + '%' : '—'}
              </Typography>
            ),
          },
          {
            key: 'reasoning',
            label: 'Judge Reasoning',
            render: (_v, r: any) => (
              <>
                <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                  {r.reasoning}
                </Typography>
                {r.error && (
                  <Typography
                    variant="caption"
                    sx={{ color: 'var(--game-error)', display: 'block' }}
                  >
                    Error: {r.error}
                  </Typography>
                )}
              </>
            ),
          },
          {
            key: 'latency',
            label: 'Latency',
            align: 'right',
            render: (_v, r: any) => (
              <Typography
                variant="caption"
                sx={{ color: 'var(--game-text-muted)', fontFamily: 'monospace' }}
              >
                {r.latency_ms}ms
              </Typography>
            ),
          },
        ]}
      />
    </Stack>
  )
}
