import React from 'react'
import {
  Box,
  FormControl,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Stack,
  Typography
} from '@mui/material'
import { GameChip, GameDataTable, GameTooltip } from '../components/game'
import { useQuery } from '@tanstack/react-query'

import {
  getMemoryMetricsSummary,
  type MemoryMetricsSummary,
} from '../api/memoryAdmin'

// ---------------------------------------------------------------------------
// Formatting helpers
// ---------------------------------------------------------------------------

function fmtPct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return `${(value * 100).toFixed(digits)}%`
}

function fmtNum(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  return value.toFixed(digits)
}

function fmtInt(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return new Intl.NumberFormat().format(Math.round(value))
}

/**
 * Color-code a hit rate against the platform degradation thresholds defined
 * in modules/tasks/memory_health_tasks.py. Kept numerically aligned so the
 * visual cue matches what the Celery monitor will report.
 */
function hitRateSeverity(rate: number | null): 'success' | 'warning' | 'error' | 'default' {
  if (rate === null || Number.isNaN(rate)) return 'default'
  if (rate < 0.25) return 'error'      // critical
  if (rate < 0.40) return 'warning'    // degraded
  if (rate < 0.50) return 'warning'    // recovering
  return 'success'                     // healthy
}

// ---------------------------------------------------------------------------
// Components
// ---------------------------------------------------------------------------

interface StatTileProps {
  label: string
  value: string
  help?: string
  severity?: 'success' | 'warning' | 'error' | 'default'
}

function StatTile({ label, value, help, severity = 'default' }: StatTileProps) {
  const color =
    severity === 'success' ? 'success.main' :
    severity === 'warning' ? 'warning.main' :
    severity === 'error' ? 'error.main' :
    'text.primary'

  return (
    <GameTooltip title={help || ''} placement="top" arrow>
      <Paper variant="outlined" sx={{ p: 2, minWidth: 160 }}>
        <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
          {label}
        </Typography>
        <Typography variant="h5" sx={{ color, fontWeight: 600 }}>
          {value}
        </Typography>
      </Paper>
    </GameTooltip>
  )
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export default function MemoryMetricsPage() {
  const [windowHours, setWindowHours] = React.useState<number>(24)

  const { data, isLoading, error } = useQuery<MemoryMetricsSummary>({
    queryKey: ['admin-memory-metrics', windowHours],
    queryFn: () => getMemoryMetricsSummary({ window_hours: windowHours }),
    refetchInterval: 60_000,  // refresh every minute
    staleTime: 30_000,
  })

  if (isLoading) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography>Loading memory metrics…</Typography>
      </Box>
    )
  }

  if (error) {
    return (
      <Box sx={{ p: 3 }}>
        <Typography color="error">
          Failed to load memory metrics: {(error as Error).message}
        </Typography>
      </Box>
    )
  }

  if (!data) return null

  const hitRateSev = hitRateSeverity(data.hit_rate)

  return (
    <Box sx={{ p: 3 }}>
      <Stack direction="row" alignItems="center" justifyContent="space-between" mb={2}>
        <Box>
          <Typography variant="h4" sx={{ fontWeight: 600 }}>
            Memory Retrieval Metrics
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Hybrid retrieval telemetry over the selected window. Thresholds
            match the platform degradation monitor
            (healthy ≥ 50%, degraded &lt; 40%, critical &lt; 25%).
          </Typography>
        </Box>
        <FormControl size="small" sx={{ minWidth: 180 }}>
          <InputLabel id="memory-metrics-window">Window</InputLabel>
          <Select
            labelId="memory-metrics-window"
            label="Window"
            value={windowHours}
            onChange={(e) => setWindowHours(Number(e.target.value))}
          >
            <MenuItem value={1}>Last 1 hour</MenuItem>
            <MenuItem value={6}>Last 6 hours</MenuItem>
            <MenuItem value={24}>Last 24 hours</MenuItem>
            <MenuItem value={72}>Last 3 days</MenuItem>
            <MenuItem value={168}>Last 7 days</MenuItem>
            <MenuItem value={720}>Last 30 days</MenuItem>
          </Select>
        </FormControl>
      </Stack>

      {/* Primary stat tiles */}
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: {
            xs: '1fr 1fr',
            sm: 'repeat(3, 1fr)',
            md: 'repeat(6, 1fr)',
          },
          gap: 2,
          mb: 3,
        }}
      >
        <StatTile
          label="Total searches"
          value={fmtInt(data.total_searches)}
          help="Number of retrieval calls in the window"
        />
        <StatTile
          label="Hit rate"
          value={fmtPct(data.hit_rate)}
          severity={hitRateSev}
          help="Fraction of retrievals where the top result exceeded the relevance threshold. Color matches the degradation monitor."
        />
        <StatTile
          label="Avg top similarity"
          value={fmtNum(data.avg_top_similarity, 3)}
          help="Mean cosine similarity of the top result (dense score)"
        />
        <StatTile
          label="p50 latency"
          value={`${fmtNum(data.p50_ms, 0)} ms`}
          help="Median end-to-end retrieval duration"
        />
        <StatTile
          label="p95 latency"
          value={`${fmtNum(data.p95_ms, 0)} ms`}
          help="95th percentile end-to-end retrieval duration"
        />
        <StatTile
          label="Cache hit rate"
          value={fmtPct(data.cache_hit_rate)}
          help="Conversation-level retrieval cache hits (Redis DB 3)"
        />
      </Box>

      {/* Secondary stats */}
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr 1fr', sm: 'repeat(4, 1fr)' },
          gap: 2,
          mb: 3,
        }}
      >
        <StatTile
          label="Avg rerank uplift"
          value={fmtNum(data.avg_rerank_uplift, 3)}
          help="Average score improvement introduced by the cross-encoder rerank stage. Only populated when a non-none reranker is configured."
        />
        <StatTile
          label="as_of queries"
          value={fmtInt(data.as_of_queries)}
          help="Retrievals that used a point-in-time temporal filter (valid_from / valid_to)"
        />
        <StatTile
          label="Avg duration"
          value={`${fmtNum(data.avg_duration_ms, 0)} ms`}
          help="Mean end-to-end retrieval duration (all modes combined)"
        />
        <StatTile
          label="Window"
          value={`${data.window_hours}h`}
          help="Time window these metrics cover"
        />
      </Box>

      {/* By retrieval mode */}
      <Paper variant="outlined" sx={{ mb: 3 }}>
        <Typography variant="h6" sx={{ p: 2, pb: 1 }}>
          By retrieval mode
        </Typography>
        <GameDataTable
          size="sm"
          data={data.by_retrieval_mode}
          getRowKey={(row: any) => row.retrieval_mode}
          emptyMessage="No retrievals in window."
          columns={[
            {
              key: 'retrieval_mode',
              label: 'Mode',
              render: (_v, row: any) => (
                <GameChip
                  label={row.retrieval_mode}
                  size="small"
                  color={row.retrieval_mode === 'hybrid' ? 'primary' : 'default'}
                />
              ),
            },
            {
              key: 'n',
              label: 'Searches',
              align: 'right',
              render: (_v, row: any) => fmtInt(row.n),
            },
            {
              key: 'hits',
              label: 'Hits',
              align: 'right',
              render: (_v, row: any) => fmtInt(row.hits),
            },
            {
              key: 'hit_rate',
              label: 'Hit rate',
              align: 'right',
              render: (_v, row: any) => {
                const modeRate = row.n > 0 ? row.hits / row.n : null
                return (
                  <Typography
                    component="span"
                    sx={{
                      color:
                        hitRateSeverity(modeRate) === 'error'
                          ? 'error.main'
                          : hitRateSeverity(modeRate) === 'warning'
                          ? 'warning.main'
                          : hitRateSeverity(modeRate) === 'success'
                          ? 'success.main'
                          : 'text.primary',
                      fontWeight: 500,
                    }}
                  >
                    {fmtPct(modeRate)}
                  </Typography>
                )
              },
            },
            {
              key: 'avg_ms',
              label: 'Avg ms',
              align: 'right',
              render: (_v, row: any) => fmtNum(row.avg_ms, 0),
            },
          ]}
        />
      </Paper>

      {/* By reranker */}
      <Paper variant="outlined">
        <Typography variant="h6" sx={{ p: 2, pb: 1 }}>
          By reranker
        </Typography>
        <GameDataTable
          size="sm"
          data={data.by_reranker}
          getRowKey={(row: any) => row.reranker_used}
          emptyMessage="No reranker activity in window. Ecosystems default to the no-op reranker; configure memory.reranker.provider to enable cross-encoder reranking (cohere, voyage, ollama-local, passthrough)."
          columns={[
            {
              key: 'reranker_used',
              label: 'Reranker',
              render: (_v, row: any) => <Box component="code">{row.reranker_used}</Box>,
            },
            {
              key: 'n',
              label: 'Retrievals',
              align: 'right',
              render: (_v, row: any) => fmtInt(row.n),
            },
            {
              key: 'avg_uplift',
              label: 'Avg uplift',
              align: 'right',
              render: (_v, row: any) => (
                <Typography
                  component="span"
                  sx={{
                    color: (row.avg_uplift ?? 0) > 0 ? 'success.main' : 'text.primary',
                    fontWeight: 500,
                  }}
                >
                  {row.avg_uplift === null ? '—' : fmtNum(row.avg_uplift, 3)}
                </Typography>
              ),
            },
          ]}
        />
      </Paper>
    </Box>
  )
}
