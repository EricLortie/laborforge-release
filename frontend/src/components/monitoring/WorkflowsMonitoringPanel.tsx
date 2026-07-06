import React, { useMemo, useState } from 'react'
import ExpandLess from '@mui/icons-material/ExpandLess'
import ExpandMore from '@mui/icons-material/ExpandMore'
import {
  Alert,
  Box,
  Collapse,
  Divider,
  FormControl,
  InputLabel,
  List,
  ListItemButton,
  ListItemText,
  MenuItem,
  Paper,
  Select,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import type { AxiosError } from 'axios'
import { api } from '../../api'
import { NavigableLink, NavigableLinkGroup } from '../logging/NavigableLink'
import { GameChip } from '../game'

interface WorkflowExecutionRow {
  execution_id: number
  workflow_id: number
  workflow_name: string
  ecosystem_id: number
  status: string
  trigger_type: string
  started_at: string | null
  completed_at: string | null
  duration_ms: number | null
  nodes_executed: number
  current_node: string | null
  error_message: string | null
  error_node: string | null
  retry_count: number
  // Cost tracking
  total_input_tokens: number | null
  total_output_tokens: number | null
  total_cost_usd: number | null
}

interface WorkflowExecutionAnalyticsResponse {
  success: boolean
  data: WorkflowExecutionRow[]
  total: number
  timestamp: string
}

interface Props {
  ecosystemId: number
}

const formatTimestamp = (ts: string | null): string => {
  if (!ts) return '—'
  try {
    return new Date(ts).toLocaleString()
  } catch {
    return ts
  }
}

const formatDuration = (ms: number | null): string => {
  if (ms == null) return '—'
  if (ms < 1000) return `${ms}ms`
  return `${(ms / 1000).toFixed(2)}s`
}

const formatCost = (cost: number | null): string => {
  if (cost == null) return '—'
  if (cost < 0.01) return `$${cost.toFixed(6)}`
  return `$${cost.toFixed(4)}`
}

const formatTokens = (input: number | null, output: number | null): string => {
  if (input == null && output == null) return '—'
  const i = input ?? 0
  const o = output ?? 0
  const total = i + o
  if (total >= 1000000) return `${(total / 1000000).toFixed(1)}M tokens`
  if (total >= 1000) return `${(total / 1000).toFixed(1)}K tokens`
  return `${total} tokens`
}

const statusColor = (status: string): 'default' | 'success' | 'error' | 'warning' | 'info' => {
  const s = (status || '').toLowerCase()
  if (s === 'completed') return 'success'
  if (s === 'failed') return 'error'
  if (s === 'running') return 'info'
  if (s === 'pending') return 'warning'
  return 'default'
}

export default function WorkflowsMonitoringPanel(props: Props) {
  const { ecosystemId } = props

  const [timeRange, setTimeRange] = useState<'1d' | '7d' | '1m' | '3m' | '6m'>('7d')
  const [status, setStatus] = useState<'all' | 'pending' | 'running' | 'completed' | 'failed' | 'cancelled'>('all')
  const [workflowId, setWorkflowId] = useState<number | 'all'>('all')
  const [expandedKeys, setExpandedKeys] = useState<Set<number>>(new Set())

  const query = useQuery({
    queryKey: ['workflowExecutionAnalytics', ecosystemId, timeRange, status, workflowId],
    queryFn: async () => {
      // IMPORTANT: Do not pass `undefined` into axios params.
      // Axios may serialize it as `param=` which fails FastAPI regex validation and yields 422.
      const params: Record<string, any> = {
        ecosystem_id: ecosystemId,
        time_range: timeRange,
        limit: 200,
      }
      if (status !== 'all') params.status = status
      if (workflowId !== 'all') params.workflow_id = workflowId

      const res = await api.get<WorkflowExecutionAnalyticsResponse>('/api/workflows/analytics/executions', {
        params,
      })
      return res.data
    },
    staleTime: 10_000,
  })

  const rows = query.data?.data ?? []

  const workflowOptions = useMemo(() => {
    const map = new Map<number, string>()
    for (const r of rows) {
      if (!map.has(r.workflow_id)) map.set(r.workflow_id, r.workflow_name)
    }
    return Array.from(map.entries())
      .sort((a, b) => a[1].localeCompare(b[1]))
      .map(([id, name]) => ({ id, name }))
  }, [rows])

  const toggleExpanded = (id: number) => {
    setExpandedKeys((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  return (
    <Box>
      {query.isError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load workflow executions.{' '}
          {(() => {
            const e = query.error as AxiosError<any>
            const statusCode = e?.response?.status
            const detail = e?.response?.data?.detail ?? e?.response?.data?.error
            const msg =
              detail == null
                ? (e?.message ? String(e.message) : 'Unknown error')
                : typeof detail === 'string'
                  ? detail
                  : JSON.stringify(detail)
            return statusCode ? `[${statusCode}] ${msg}` : msg
          })()}
        </Alert>
      )}

      <Paper sx={{ p: 2, mb: 2 }}>
        <Typography variant="h6">Workflow monitoring</Typography>
        <Typography variant="body2" color="text.secondary">
          Execution telemetry for LangGraph workflows. Spend is tracked in the Costs tab (LLM/search/video).
        </Typography>
      </Paper>

      <Paper sx={{ p: 2, mb: 2 }}>
        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <FormControl size="small" sx={{ minWidth: 160 }}>
            <InputLabel>Range</InputLabel>
            <Select value={timeRange} label="Range" onChange={(e) => setTimeRange(e.target.value as any)}>
              <MenuItem value="1d">Last 1 day</MenuItem>
              <MenuItem value="7d">Last 7 days</MenuItem>
              <MenuItem value="1m">Last 30 days</MenuItem>
              <MenuItem value="3m">Last 90 days</MenuItem>
              <MenuItem value="6m">Last 180 days</MenuItem>
            </Select>
          </FormControl>

          <FormControl size="small" sx={{ minWidth: 180 }}>
            <InputLabel>Status</InputLabel>
            <Select value={status} label="Status" onChange={(e) => setStatus(e.target.value as any)}>
              <MenuItem value="all">All</MenuItem>
              <MenuItem value="pending">Pending</MenuItem>
              <MenuItem value="running">Running</MenuItem>
              <MenuItem value="completed">Completed</MenuItem>
              <MenuItem value="failed">Failed</MenuItem>
              <MenuItem value="cancelled">Cancelled</MenuItem>
            </Select>
          </FormControl>

          <FormControl size="small" sx={{ minWidth: 260 }}>
            <InputLabel>Workflow</InputLabel>
            <Select value={workflowId} label="Workflow" onChange={(e) => setWorkflowId(e.target.value as any)}>
              <MenuItem value="all">All workflows</MenuItem>
              {workflowOptions.map((w) => (
                <MenuItem key={w.id} value={w.id}>
                  {w.name}
                </MenuItem>
              ))}
            </Select>
          </FormControl>
        </Box>
      </Paper>

      <Paper sx={{ p: 2 }}>
        <Typography variant="subtitle1">Recent executions</Typography>
        <Divider sx={{ my: 1.5 }} />

        {query.isLoading ? (
          <Typography variant="body2" color="text.secondary">
            Loading...
          </Typography>
        ) : rows.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            No executions found.
          </Typography>
        ) : (
          <List dense disablePadding sx={{ display: 'grid', gap: 1 }}>
            {rows.map((r) => {
              const expanded = expandedKeys.has(r.execution_id)
              const meta: string[] = []
              meta.push(formatTimestamp(r.started_at))
              meta.push(r.trigger_type)
              meta.push(formatDuration(r.duration_ms))
              meta.push(`${r.nodes_executed} nodes`)
              // Show cost if available
              if (r.total_cost_usd != null) {
                meta.push(formatCost(r.total_cost_usd))
              }
              if (r.total_input_tokens != null || r.total_output_tokens != null) {
                meta.push(formatTokens(r.total_input_tokens, r.total_output_tokens))
              }
              if (r.current_node) meta.push(`node: ${r.current_node}`)
              return (
                <Box
                  key={r.execution_id}
                  sx={{
                    border: 1,
                    borderColor: 'divider',
                    borderRadius: 1,
                    overflow: 'hidden',
                  }}
                >
                  <ListItemButton onClick={() => toggleExpanded(r.execution_id)} sx={{ alignItems: 'flex-start' }}>
                    <ListItemText
                      primary={
                        <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1 }}>
                          <Box sx={{ minWidth: 0 }}>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
                              <Typography variant="body2" sx={{ fontWeight: 700 }} noWrap>
                                {r.workflow_name} — execution {r.execution_id}
                              </Typography>
                              <GameChip label={r.status} size="small" color={statusColor(r.status)} variant="outlined" />
                            </Box>
                            <Box sx={{ mt: 0.5, display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
                              {meta.slice(0, 6).map((m, idx) => (
                                <GameChip key={`${r.execution_id}-m-${idx}`} label={m} size="small" variant="outlined" sx={{ height: 22 }} />
                              ))}
                            </Box>
                            <Box sx={{ mt: 0.75 }}>
                              <NavigableLinkGroup>
                                <NavigableLink type="workflow" id={r.workflow_id} label="Workflow" />
                              </NavigableLinkGroup>
                            </Box>
                            {r.error_message && (
                              <Typography variant="caption" color="error" sx={{ display: 'block', mt: 0.75 }}>
                                {r.error_message}
                              </Typography>
                            )}
                          </Box>
                          {expanded ? <ExpandLess fontSize="small" /> : <ExpandMore fontSize="small" />}
                        </Box>
                      }
                      secondary={null}
                    />
                  </ListItemButton>

                  <Collapse in={expanded} timeout="auto" unmountOnExit>
                    <Box sx={{ px: 2, pb: 2 }}>
                      <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                        <GameChip label={`workflow_id: ${r.workflow_id}`} size="small" variant="outlined" />
                        <GameChip label={`status: ${r.status}`} size="small" variant="outlined" />
                        <GameChip label={`trigger: ${r.trigger_type}`} size="small" variant="outlined" />
                        <GameChip label={`started: ${formatTimestamp(r.started_at)}`} size="small" variant="outlined" />
                        {r.completed_at && <GameChip label={`done: ${formatTimestamp(r.completed_at)}`} size="small" variant="outlined" />}
                        {r.retry_count != null && <GameChip label={`retries: ${r.retry_count}`} size="small" variant="outlined" />}
                        {r.error_node && <GameChip label={`error_node: ${r.error_node}`} size="small" variant="outlined" />}
                      </Box>
                      {/* Cost details */}
                      {(r.total_input_tokens != null || r.total_output_tokens != null || r.total_cost_usd != null) && (
                        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mt: 1 }}>
                          {r.total_input_tokens != null && (
                            <GameChip label={`input: ${r.total_input_tokens.toLocaleString()} tokens`} size="small" variant="outlined" color="info" />
                          )}
                          {r.total_output_tokens != null && (
                            <GameChip label={`output: ${r.total_output_tokens.toLocaleString()} tokens`} size="small" variant="outlined" color="info" />
                          )}
                          {r.total_cost_usd != null && (
                            <GameChip label={`cost: ${formatCost(r.total_cost_usd)}`} size="small" variant="outlined" color="warning" />
                          )}
                        </Box>
                      )}
                    </Box>
                  </Collapse>
                </Box>
              )
            })}
          </List>
        )}
      </Paper>
    </Box>
  )
}

