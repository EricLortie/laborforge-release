import React, { useMemo, useState } from 'react'
import ExpandLess from '@mui/icons-material/ExpandLess'
import ExpandMore from '@mui/icons-material/ExpandMore'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Collapse,
  Divider,
  FormControl,
  Grid,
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

type ScopeType = 'platform' | 'ecosystem' | 'agent'

interface CostReportingPanelProps {
  scope: ScopeType
  ecosystemId: number
  isSuperuser: boolean
}

interface CostSummary {
  scope: 'platform' | 'ecosystem'
  ecosystem_id: number | null
  range: string
  known_cost_usd: number
  estimated_cost_usd?: number
  unknown_cost_count: number
  unknown_units_by_type: Record<string, number>
  breakdown_by_provider: Record<string, number>
  breakdown_known_by_provider?: Record<string, number>
  breakdown_estimated_by_provider?: Record<string, number>
  unknown_entries_by_source_type?: Record<string, number>
}

interface CostLineItem {
  source_type: string
  source_id: string
  timestamp: string
  ecosystem_id?: number | null
  agent_id?: number | null
  conversation_id?: number | null
  provider?: string | null
  model_name?: string | null
  cost_usd?: number | null
  cost_status: 'known' | 'unknown' | 'estimated'
  units: Record<string, any>
  description: string
}

export default function CostReportingPanel(props: CostReportingPanelProps) {
  const { scope, ecosystemId, isSuperuser } = props

  const formatApiError = (err: unknown): string => {
    const e = err as AxiosError<any>
    const status = e?.response?.status
    const detail = e?.response?.data?.detail ?? e?.response?.data?.error
    const base = detail ? String(detail) : (e?.message ? String(e.message) : 'Unknown error')
    return status ? `[${status}] ${base}` : base
  }

  const effectiveScope: 'platform' | 'ecosystem' = useMemo(() => {
    if (scope === 'platform' && isSuperuser) return 'platform'
    return 'ecosystem'
  }, [scope, isSuperuser])

  const [range, setRange] = useState<'1w' | '1m' | '3m' | '30d'>('30d')
  const [page, setPage] = useState<number>(0)
  const pageSize = 50
  const [expandedKeys, setExpandedKeys] = useState<Set<string>>(new Set())

  const formatTimestamp = (ts: string): string => {
    try {
      return new Date(ts).toLocaleString()
    } catch {
      return ts
    }
  }

  const buildMetaChips = (li: CostLineItem): Array<{ label: string; color?: 'default' | 'success' | 'error' | 'warning' | 'info' }> => {
    const chips: Array<{ label: string; color?: 'default' | 'success' | 'error' | 'warning' | 'info' }> = []

    // Always show local time first (POS-style)
    chips.push({ label: formatTimestamp(li.timestamp) })

    if (li.provider) chips.push({ label: String(li.provider) })
    if (li.model_name) chips.push({ label: String(li.model_name) })

    // Source-specific quick context (small, scannable)
    const u = li.units || {}
    if (li.source_type === 'llm_message') {
      const total = u.total_tokens ?? u.tokens_used
      if (total != null) chips.push({ label: `${Number(total)} tokens` })
      if (u.input_tokens != null && u.output_tokens != null) {
        chips.push({ label: `in ${Number(u.input_tokens)} / out ${Number(u.output_tokens)}` })
      }
    } else if (li.source_type === 'search_cost') {
      if (u.search_type) chips.push({ label: String(u.search_type) })
      if (u.result_count != null) chips.push({ label: `${Number(u.result_count)} results` })
      if (u.response_time_ms != null) chips.push({ label: `${Number(u.response_time_ms)}ms` })
    } else if (li.source_type === 'video_cost') {
      if (u.duration_seconds != null) chips.push({ label: `${Number(u.duration_seconds)}s` })
      if (u.resolution) chips.push({ label: String(u.resolution) })
    }

    // Cap to keep the row POS-scannable
    return chips.slice(0, 6)
  }

  const toggleExpanded = (key: string) => {
    setExpandedKeys((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  const summaryQuery = useQuery({
    queryKey: ['costReportSummary', effectiveScope, ecosystemId, range],
    queryFn: async () => {
      const res = await api.get<CostSummary>('/api/cost-report/summary', {
        params: {
          scope: effectiveScope,
          ecosystem_id: effectiveScope === 'ecosystem' ? ecosystemId : undefined,
          range,
        },
      })
      return res.data
    },
    staleTime: 10_000,
  })

  const lineItemsQuery = useQuery({
    queryKey: ['costReportLineItems', effectiveScope, ecosystemId, range, page],
    queryFn: async () => {
      const res = await api.get<{ items: CostLineItem[]; total: number }>('/api/cost-report/line-items', {
        params: {
          scope: effectiveScope,
          ecosystem_id: effectiveScope === 'ecosystem' ? ecosystemId : undefined,
          range,
          limit: pageSize,
          offset: page * pageSize,
        },
      })
      return res.data
    },
    staleTime: 10_000,
  })

  const s = summaryQuery.data
  const items = lineItemsQuery.data?.items ?? []
  const estimatedTotal = Number(s?.estimated_cost_usd ?? 0)

  return (
    <Box>
      <Card sx={{ mb: 2 }}>
        <CardContent>
          <Typography variant="h6">Costs and spend</Typography>
          <Typography variant="body2" color="text.secondary">
            Unified cost reporting across LLM, search, and video. Missing pricing is tracked as Unknown.
          </Typography>
        </CardContent>
      </Card>

      {summaryQuery.isError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load cost reporting.
          {isSuperuser ? ` ${formatApiError(summaryQuery.error)}` : ' Check logs for details.'}
        </Alert>
      )}

      {lineItemsQuery.isError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          Failed to load cost line items.
          {isSuperuser ? ` ${formatApiError(lineItemsQuery.error)}` : ' Check logs for details.'}
        </Alert>
      )}

      <Paper sx={{ p: 2, mb: 2 }}>
        <Grid container spacing={2} alignItems="center">
          <Grid item xs={12} md={3}>
            <FormControl fullWidth size="small">
              <InputLabel>Range</InputLabel>
              <Select
                value={range}
                label="Range"
                onChange={(e) => {
                  setRange(e.target.value as any)
                  setPage(0)
                }}
              >
                <MenuItem value="1w">Last 7 days</MenuItem>
                <MenuItem value="1m">Last 30 days</MenuItem>
                <MenuItem value="3m">Last 90 days</MenuItem>
                <MenuItem value="30d">Last 30 days</MenuItem>
              </Select>
            </FormControl>
          </Grid>
          <Grid item xs={12} md={9}>
            <Typography variant="body2" color="text.secondary">
              Costs can be Unknown when pricing is missing. Unknown entries remain actionable for research/reconciliation.
            </Typography>
          </Grid>
        </Grid>
      </Paper>

      <Grid container spacing={2}>
        <Grid item xs={12} md={4}>
          <Card>
            <CardContent>
              <Typography variant="caption" color="text.secondary">
                Known cost (USD)
              </Typography>
              <Typography variant="h5">
                {summaryQuery.isLoading ? '—' : `$${(s?.known_cost_usd ?? 0).toFixed(4)}`}
              </Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} md={4}>
          <Card>
            <CardContent>
              <Typography variant="caption" color="text.secondary">
                Estimated cost (USD)
              </Typography>
              <Typography variant="h5">{summaryQuery.isLoading ? '—' : `$${estimatedTotal.toFixed(4)}`}</Typography>
            </CardContent>
          </Card>
        </Grid>
        <Grid item xs={12} md={4}>
          <Card>
            <CardContent>
              <Typography variant="caption" color="text.secondary">
                Unknown entries
              </Typography>
              <Typography variant="h5">
                {summaryQuery.isLoading ? '—' : (s?.unknown_cost_count ?? 0)}
              </Typography>
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      <Paper sx={{ p: 2, mt: 2 }}>
        <Typography variant="subtitle1">Provider breakdown</Typography>
        <Divider sx={{ my: 1.5 }} />
        {summaryQuery.isLoading ? (
          <Typography variant="body2" color="text.secondary">
            Loading...
          </Typography>
        ) : (
          <Box sx={{ display: 'grid', gap: 1 }}>
            {Object.entries(s?.breakdown_by_provider ?? {}).length === 0 ? (
              <Typography variant="body2" color="text.secondary">
                No cost data found in this range.
              </Typography>
            ) : (
              Object.entries(s?.breakdown_by_provider ?? {})
                .sort((a, b) => (b[1] ?? 0) - (a[1] ?? 0))
                .slice(0, 25)
                .map(([p, cost]) => (
                  <Box key={p} sx={{ display: 'flex', justifyContent: 'space-between', gap: 2 }}>
                    <Typography variant="body2">{p}</Typography>
                    <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                      ${Number(cost ?? 0).toFixed(6)}
                    </Typography>
                  </Box>
                ))
            )}
          </Box>
        )}
        {!summaryQuery.isLoading && Object.keys(s?.unknown_units_by_type ?? {}).length > 0 && (
          <Box sx={{ mt: 2 }}>
            <Typography variant="subtitle2">Unknown units</Typography>
            <Divider sx={{ my: 1 }} />
            <Box sx={{ display: 'grid', gap: 0.75 }}>
              {Object.entries(s?.unknown_units_by_type ?? {})
                .sort((a, b) => (b[1] ?? 0) - (a[1] ?? 0))
                .map(([k, v]) => (
                  <Box key={k} sx={{ display: 'flex', justifyContent: 'space-between', gap: 2 }}>
                    <Typography variant="body2">{k}</Typography>
                    <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                      {Number(v ?? 0).toFixed(0)}
                    </Typography>
                  </Box>
                ))}
            </Box>
          </Box>
        )}
      </Paper>

      <Paper sx={{ p: 2, mt: 2 }}>
        <Typography variant="subtitle1">Line items</Typography>
        <Divider sx={{ my: 1.5 }} />
        {lineItemsQuery.isLoading ? (
          <Typography variant="body2" color="text.secondary">
            Loading...
          </Typography>
        ) : items.length === 0 ? (
          <Typography variant="body2" color="text.secondary">
            No line items found in this range.
          </Typography>
        ) : (
          <List dense disablePadding sx={{ display: 'grid', gap: 1 }}>
            {items.map((li) => {
              const key = `${li.source_type}:${li.source_id}`
              const expanded = expandedKeys.has(key)
              const costLabel = li.cost_usd == null ? 'Unknown' : `$${Number(li.cost_usd).toFixed(6)}`
              const metaChips = buildMetaChips(li)
              return (
                <Box
                  key={key}
                  sx={{
                    border: 1,
                    borderColor: 'divider',
                    borderRadius: 1,
                    overflow: 'hidden',
                  }}
                >
                  <ListItemButton onClick={() => toggleExpanded(key)} sx={{ alignItems: 'flex-start' }}>
                    <ListItemText
                      primary={
                        <Box sx={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 1 }}>
                          <Box sx={{ minWidth: 0 }}>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
                              <Typography variant="body2" sx={{ fontWeight: 700 }} noWrap>
                                {li.description}
                              </Typography>
                              <GameChip label={li.cost_status} size="small" variant="outlined" sx={{ height: 20 }} />
                            </Box>
                            <Box sx={{ mt: 0.5, display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
                              {metaChips.map((c, idx) => (
                                <GameChip
                                  key={`${key}-meta-${idx}`}
                                  label={c.label}
                                  size="small"
                                  color={c.color ?? 'default'}
                                  variant="outlined"
                                  sx={{ height: 22 }}
                                />
                              ))}
                            </Box>
                            {/* POS-style: related link chips inline (fast) */}
                            {(li.conversation_id != null || li.agent_id != null) && (
                              <Box sx={{ mt: 0.75 }}>
                                <NavigableLinkGroup>
                                  {li.conversation_id != null && <NavigableLink type="conversation" id={li.conversation_id} />}
                                  {li.agent_id != null && <NavigableLink type="agent" id={li.agent_id} />}
                                </NavigableLinkGroup>
                              </Box>
                            )}
                          </Box>
                          <Box sx={{ textAlign: 'right', pl: 1 }}>
                            <Typography variant="body2" sx={{ fontFamily: 'monospace' }}>
                              {costLabel}
                            </Typography>
                          </Box>
                        </Box>
                      }
                      secondary={null}
                    />
                    <Box sx={{ textAlign: 'right', pl: 1 }}>
                      {expanded ? <ExpandLess fontSize="small" /> : <ExpandMore fontSize="small" />}
                    </Box>
                  </ListItemButton>

                  <Collapse in={expanded} timeout="auto" unmountOnExit>
                    <Box sx={{ px: 2, pb: 2, pt: 0.5 }}>
                      <Box sx={{ mt: 1, display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                        <GameChip label={`source: ${li.source_type}`} size="small" variant="outlined" />
                        <GameChip label={`id: ${li.source_id}`} size="small" variant="outlined" />
                        {li.provider && <GameChip label={`provider: ${li.provider}`} size="small" variant="outlined" />}
                        {li.model_name && <GameChip label={`model: ${li.model_name}`} size="small" variant="outlined" />}
                      </Box>

                      <Box sx={{ mt: 1 }}>
                        <Typography variant="caption" color="text.secondary">
                          Units / context
                        </Typography>
                        <Paper
                          variant="outlined"
                          sx={{
                            mt: 0.5,
                            p: 1,
                            bgcolor: 'background.default',
                            fontFamily: 'monospace',
                            fontSize: 12,
                            whiteSpace: 'pre-wrap',
                            wordBreak: 'break-word',
                          }}
                        >
                          {JSON.stringify(li.units ?? {}, null, 2)}
                        </Paper>
                      </Box>
                    </Box>
                  </Collapse>
                </Box>
              )
            })}
          </List>
        )}

        <Box sx={{ display: 'flex', justifyContent: 'space-between', mt: 2 }}>
          <Typography variant="caption" color="text.secondary">
            Showing {items.length} of {lineItemsQuery.data?.total ?? 0}
          </Typography>
          <Box sx={{ display: 'flex', gap: 1 }}>
            <Button
              variant="outlined"
              size="small"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
            >
              Prev
            </Button>
            <Button
              variant="outlined"
              size="small"
              disabled={(page + 1) * pageSize >= (lineItemsQuery.data?.total ?? 0)}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </Button>
          </Box>
        </Box>
      </Paper>
    </Box>
  )
}

