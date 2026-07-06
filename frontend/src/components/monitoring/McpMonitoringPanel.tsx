import React, { useMemo, useState } from 'react'
import ExpandLess from '@mui/icons-material/ExpandLess'
import ExpandMore from '@mui/icons-material/ExpandMore'
import {
  Alert,
  Box,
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
import { buildResourceUrl } from '../../utils/resourceUrls'
import { useEcosystem } from '../EcosystemProvider'
import { NavigableLink, NavigableLinkGroup } from '../logging/NavigableLink'
import { GameChip } from '../game'

interface McpServerInstance {
  id: number
  instance_name: string
  definition_name?: string | null
  status: string
  enabled: boolean
  discovered_tool_count: number
  last_tool_sync?: string | null
  last_error?: string | null
}

interface McpToolCall {
  id: number
  timestamp: string
  mcp_instance_id: number
  instance_name?: string | null
  definition_name?: string | null
  tool_name: string
  success: boolean
  duration_ms?: number | null
  error_message?: string | null
  agent_id: number
  agent_name?: string | null
  agent_slug?: string | null
  conversation_id?: number | null
  message_id?: number | null
  arguments_keys: string[]
}

interface McpToolCallsResponse {
  items: McpToolCall[]
  total: number
}

interface Props {
  ecosystemId: number
}

function normalizeArrayResponse<T>(data: unknown): T[] {
  if (Array.isArray(data)) return data as T[]
  if (data && typeof data === 'object') {
    const anyData = data as any
    // Support common envelope shapes used elsewhere in the app.
    if (Array.isArray(anyData.items)) return anyData.items as T[]
    if (Array.isArray(anyData.servers)) return anyData.servers as T[]
  }
  return []
}

export default function McpMonitoringPanel(props: Props) {
  const { ecosystemId } = props
  const { slug: ecosystemSlug } = useEcosystem()

  const [selectedInstanceId, setSelectedInstanceId] = useState<number | 'all'>('all')
  const [successFilter, setSuccessFilter] = useState<'all' | 'success' | 'failed'>('all')
  const [expandedKeys, setExpandedKeys] = useState<Set<number>>(new Set())

  const formatTimestamp = (ts: string): string => {
    try {
      return new Date(ts).toLocaleString()
    } catch {
      return ts
    }
  }

  const serversQuery = useQuery({
    queryKey: ['mcpServers', ecosystemId],
    queryFn: async () => {
      // NOTE: use trailing slash to avoid FastAPI redirect edge-cases in some environments.
      const res = await api.get('/api/mcp-servers/', {
        params: { scope: 'ecosystem' },
      })
      return normalizeArrayResponse<McpServerInstance>(res.data)
    },
    staleTime: 10_000,
  })

  const toolCallsQuery = useQuery({
    queryKey: ['mcpToolCalls', ecosystemId, selectedInstanceId, successFilter],
    queryFn: async () => {
      const res = await api.get('/api/mcp-servers/tool-calls', {
        params: {
          limit: 200,
          offset: 0,
          mcp_instance_id: selectedInstanceId === 'all' ? undefined : selectedInstanceId,
          success:
            successFilter === 'all' ? undefined : successFilter === 'success' ? true : false,
        },
      })
      const data = res.data as any
      const items = normalizeArrayResponse<McpToolCall>(data?.items ?? data)
      const total = typeof data?.total === 'number' ? data.total : items.length
      return { items, total } satisfies McpToolCallsResponse
    },
    staleTime: 10_000,
  })

  const servers = serversQuery.data ?? []
  const toolCalls = toolCallsQuery.data?.items ?? []

  const instanceOptions = useMemo(() => {
    const opts = servers
      .slice()
      .sort((a, b) => (a.instance_name || '').localeCompare(b.instance_name || ''))
    return opts
  }, [servers])

  const toggleExpanded = (id: number) => {
    setExpandedKeys((prev) => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const statusColor = (status: string): 'default' | 'success' | 'error' | 'warning' | 'info' => {
    const s = (status || '').toLowerCase()
    if (s === 'healthy' || s === 'ok' || s === 'active') return 'success'
    if (s === 'error' || s === 'failed') return 'error'
    if (s === 'pending' || s === 'unknown') return 'warning'
    return 'default'
  }

  return (
    <Box>
      {serversQuery.isError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {(() => {
            const e = serversQuery.error as AxiosError<any>
            const statusCode = e?.response?.status
            const detail = e?.response?.data?.detail ?? e?.response?.data?.error
            const msg = detail ? String(detail) : (e?.message ? String(e.message) : 'Unknown error')
            const full = statusCode ? `[${statusCode}] ${msg}` : msg
            return `Failed to load MCP servers. ${full}`
          })()}
        </Alert>
      )}
      {toolCallsQuery.isError && (
        <Alert severity="error" sx={{ mb: 2 }}>
          {(() => {
            const e = toolCallsQuery.error as AxiosError<any>
            const statusCode = e?.response?.status
            const detail = e?.response?.data?.detail ?? e?.response?.data?.error
            const msg = detail ? String(detail) : (e?.message ? String(e.message) : 'Unknown error')
            const full = statusCode ? `[${statusCode}] ${msg}` : msg
            return `Failed to load MCP tool calls. ${full}`
          })()}
        </Alert>
      )}

      <Paper sx={{ p: 2, mb: 2 }}>
        <Typography variant="h6">MCP monitoring</Typography>
        <Typography variant="body2" color="text.secondary">
          Tool-call telemetry and server health. This is not spend. Spend is tracked in the Costs tab via LLM/search/video.
        </Typography>
      </Paper>

      <Grid container spacing={2}>
        <Grid item xs={12} md={5}>
          <Paper sx={{ p: 2 }}>
            <Typography variant="subtitle1">Servers</Typography>
            <Divider sx={{ my: 1.5 }} />

            {serversQuery.isLoading ? (
              <Typography variant="body2" color="text.secondary">
                Loading...
              </Typography>
            ) : servers.length === 0 ? (
              <Typography variant="body2" color="text.secondary">
                No MCP servers found.
              </Typography>
            ) : (
              <Box sx={{ display: 'grid', gap: 1 }}>
                {servers.map((s) => (
                  <Box
                    key={s.id}
                    sx={{
                      border: 1,
                      borderColor: 'divider',
                      borderRadius: 1,
                      p: 1.25,
                      display: 'grid',
                      gap: 0.5,
                    }}
                  >
                    <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1 }}>
                      <Typography variant="body2" sx={{ fontWeight: 700 }} noWrap>
                        {s.definition_name ? `${s.definition_name} (${s.instance_name})` : s.instance_name}
                      </Typography>
                      <GameChip label={s.status} size="small" color={statusColor(s.status)} />
                    </Box>
                    <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                      <GameChip label={`tools: ${s.discovered_tool_count ?? 0}`} size="small" variant="outlined" />
                      <GameChip
                        label={`last sync: ${s.last_tool_sync ? formatTimestamp(s.last_tool_sync) : 'never'}`}
                        size="small"
                        variant="outlined"
                      />
                      {!s.enabled && <GameChip label="disabled" size="small" color="warning" variant="outlined" />}
                    </Box>
                    {s.last_error && (
                      <Typography variant="caption" color="error" sx={{ wordBreak: 'break-word' }}>
                        {s.last_error}
                      </Typography>
                    )}
                  </Box>
                ))}
              </Box>
            )}
          </Paper>
        </Grid>

        <Grid item xs={12} md={7}>
          <Paper sx={{ p: 2 }}>
            <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 2, flexWrap: 'wrap' }}>
              <Typography variant="subtitle1">Recent tool calls</Typography>
              <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
                <FormControl size="small" sx={{ minWidth: 220 }}>
                  <InputLabel>Server</InputLabel>
                  <Select
                    value={selectedInstanceId}
                    label="Server"
                    onChange={(e) => setSelectedInstanceId(e.target.value as any)}
                  >
                    <MenuItem value="all">All servers</MenuItem>
                    {instanceOptions.map((inst) => (
                      <MenuItem key={inst.id} value={inst.id}>
                        {inst.definition_name ? `${inst.definition_name} (${inst.instance_name})` : inst.instance_name}
                      </MenuItem>
                    ))}
                  </Select>
                </FormControl>
                <FormControl size="small" sx={{ minWidth: 160 }}>
                  <InputLabel>Status</InputLabel>
                  <Select
                    value={successFilter}
                    label="Status"
                    onChange={(e) => setSuccessFilter(e.target.value as any)}
                  >
                    <MenuItem value="all">All</MenuItem>
                    <MenuItem value="success">Success</MenuItem>
                    <MenuItem value="failed">Failed</MenuItem>
                  </Select>
                </FormControl>
              </Box>
            </Box>

            <Divider sx={{ my: 1.5 }} />

            {toolCallsQuery.isLoading ? (
              <Typography variant="body2" color="text.secondary">
                Loading...
              </Typography>
            ) : toolCalls.length === 0 ? (
              <Typography variant="body2" color="text.secondary">
                No tool calls found.
              </Typography>
            ) : (
              <List dense disablePadding sx={{ display: 'grid', gap: 1 }}>
                {toolCalls.map((c) => {
                  const expanded = expandedKeys.has(c.id)
                  return (
                    <Box
                      key={c.id}
                      sx={{
                        border: 1,
                        borderColor: 'divider',
                        borderRadius: 1,
                        overflow: 'hidden',
                      }}
                    >
                      <ListItemButton onClick={() => toggleExpanded(c.id)} sx={{ alignItems: 'flex-start' }}>
                        <ListItemText
                          primary={
                            <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1 }}>
                              <Box sx={{ minWidth: 0 }}>
                                <Typography variant="body2" sx={{ fontWeight: 700 }} noWrap>
                                  {c.tool_name}
                                </Typography>
                                <Box sx={{ mt: 0.5, display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
                                  <GameChip label={formatTimestamp(c.timestamp)} size="small" variant="outlined" />
                                  <GameChip
                                    label={
                                      c.definition_name
                                        ? `${c.definition_name} (mcp:${c.mcp_instance_id})`
                                        : `mcp_instance:${c.mcp_instance_id}`
                                    }
                                    size="small"
                                    variant="outlined"
                                  />
                                  {c.duration_ms != null && (
                                    <GameChip label={`${c.duration_ms}ms`} size="small" variant="outlined" />
                                  )}
                                  <GameChip
                                    label={c.success ? 'success' : 'failed'}
                                    size="small"
                                    color={c.success ? 'success' : 'error'}
                                    variant="outlined"
                                  />
                                </Box>
                                {(c.conversation_id != null || c.agent_id != null) && (
                                  <Box sx={{ mt: 0.75 }}>
                                    <NavigableLinkGroup>
                                      {c.conversation_id != null && (
                                        <NavigableLink type="conversation" id={c.conversation_id} />
                                      )}
                                      {c.agent_id != null && (
                                        <NavigableLink
                                          type="agent"
                                          id={c.agent_id}
                                          slug={c.agent_slug ?? undefined}
                                          label={
                                            c.agent_name ? `${c.agent_name} (#${c.agent_id})` : `Agent #${c.agent_id}`
                                          }
                                        />
                                      )}
                                      {c.conversation_id != null && c.message_id != null && ecosystemSlug && (
                                        <GameChip
                                          label={`Message #${c.message_id}`}
                                          size="small"
                                          variant="outlined"
                                          clickable
                                          component="a"
                                          href={buildResourceUrl('conversation', c.conversation_id, ecosystemSlug, {
                                            queryParams: { messageId: String(c.message_id) },
                                          })}
                                        />
                                      )}
                                    </NavigableLinkGroup>
                                  </Box>
                                )}
                                {c.error_message && (
                                  <Typography variant="caption" color="error" sx={{ display: 'block', mt: 0.75 }}>
                                    {c.error_message}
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
                          <Typography variant="caption" color="text.secondary">
                            Arguments keys
                          </Typography>
                          <Box sx={{ mt: 0.5, display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
                            {(c.arguments_keys || []).length === 0 ? (
                              <GameChip label="(none)" size="small" variant="outlined" />
                            ) : (
                              (c.arguments_keys || []).slice(0, 20).map((k) => (
                                <GameChip key={`${c.id}-${k}`} label={k} size="small" variant="outlined" />
                              ))
                            )}
                          </Box>
                        </Box>
                      </Collapse>
                    </Box>
                  )
                })}
              </List>
            )}
          </Paper>
        </Grid>
      </Grid>
    </Box>
  )
}

