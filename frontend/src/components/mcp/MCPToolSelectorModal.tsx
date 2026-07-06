import React, { useEffect, useMemo, useState } from 'react'
import SearchIcon from '@mui/icons-material/Search'
import {
  Alert,
  Box,
  Button,
  Card,
  CardContent,
  Checkbox,
  CircularProgress,
  DialogActions,
  DialogContent,
  DialogTitle,
  Grid,
  InputAdornment,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { api } from '../../api'
import { GameChip, GameDialog } from '../game'

export interface MCPToolInfo {
  tool_name: string
  description?: string
  enabled?: boolean
  input_schema?: any
}

interface MCPServerInstance {
  id: number
  instance_name: string
  enabled: boolean
  discovered_tool_count: number
}

type TabKey = 'all' | 'enabled' | 'disabled'

export interface MCPToolSelectorModalProps {
  open: boolean
  onClose: () => void
  selectedTools: string[]
  onSelectionChange: (tools: string[]) => void
  title: string
  description?: string
  serverInstanceId?: number
}

export default function MCPToolSelectorModal({
  open,
  onClose,
  selectedTools,
  onSelectionChange,
  title,
  description,
  serverInstanceId,
}: MCPToolSelectorModalProps) {
  const [searchTerm, setSearchTerm] = useState('')
  const [tab, setTab] = useState<TabKey>('all')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tools, setTools] = useState<Array<MCPToolInfo & { server_id: number; server_name: string }>>([])
  const [localSelection, setLocalSelection] = useState<string[]>(selectedTools)

  // Reset selection when dialog opens
  useEffect(() => {
    if (open) setLocalSelection(selectedTools)
  }, [open, selectedTools])

  useEffect(() => {
    const load = async () => {
      if (!open) return
      setLoading(true)
      setError(null)
      try {
        // If a specific server is requested, only show tools from that server
        if (serverInstanceId) {
          const toolsRes = await api.get<MCPToolInfo[]>(`/api/mcp-servers/${serverInstanceId}/tools`)
          const all = (toolsRes.data || [])
            .filter((t) => t && t.tool_name)
            .map((t) => ({
              ...t,
              server_id: serverInstanceId,
              server_name: `server-${serverInstanceId}`,
            }))
          all.sort((a, b) => a.tool_name.localeCompare(b.tool_name))
          setTools(all)
          return
        }

        const serversRes = await api.get<MCPServerInstance[]>('/api/mcp-servers/')
        const servers = (serversRes.data || []).filter((s) => s.enabled && (s.discovered_tool_count || 0) > 0)

        // Fetch tools for servers (bounded concurrency)
        const all: Array<MCPToolInfo & { server_id: number; server_name: string }> = []
        const batchSize = 8
        for (let i = 0; i < servers.length; i += batchSize) {
          const batch = servers.slice(i, i + batchSize)
          const batchResults = await Promise.all(
            batch.map(async (s) => {
              const res = await api.get<MCPToolInfo[]>(`/api/mcp-servers/${s.id}/tools`)
              return { server: s, tools: res.data || [] }
            })
          )
          for (const r of batchResults) {
            for (const t of r.tools) {
              if (!t?.tool_name) continue
              all.push({
                ...t,
                server_id: r.server.id,
                server_name: r.server.instance_name,
              })
            }
          }
        }

        // Stable sort for better UX
        all.sort((a, b) => {
          if (a.server_name !== b.server_name) return a.server_name.localeCompare(b.server_name)
          return a.tool_name.localeCompare(b.tool_name)
        })
        setTools(all)
      } catch (e: any) {
        setError(e?.response?.data?.detail || 'Failed to load MCP tools')
      } finally {
        setLoading(false)
      }
    }
    load()
  }, [open, serverInstanceId])

  const filteredTools = useMemo(() => {
    return tools.filter((t) => {
      if (tab === 'enabled' && t.enabled === false) return false
      if (tab === 'disabled' && t.enabled !== false) return false

      if (!searchTerm) return true
      const q = searchTerm.toLowerCase()
      return (
        t.tool_name.toLowerCase().includes(q) ||
        (t.description || '').toLowerCase().includes(q) ||
        (t.server_name || '').toLowerCase().includes(q)
      )
    })
  }, [tools, searchTerm, tab])

  const selectedCount = localSelection.length

  const handleToggle = (toolName: string) => {
    setLocalSelection((prev) => (prev.includes(toolName) ? prev.filter((x) => x !== toolName) : [...prev, toolName]))
  }

  const handleSelectAllFiltered = () => {
    const keys = filteredTools.map((t) => t.tool_name)
    setLocalSelection((prev) => Array.from(new Set([...prev, ...keys])))
  }

  const handleDeselectAllFiltered = () => {
    const keys = new Set(filteredTools.map((t) => t.tool_name))
    setLocalSelection((prev) => prev.filter((x) => !keys.has(x)))
  }

  const handleSave = () => {
    onSelectionChange(localSelection)
    onClose()
  }

  const handleCancel = () => {
    setLocalSelection(selectedTools)
    onClose()
  }

  return (
    <GameDialog compat
      open={open}
      onClose={handleCancel}
      maxWidth="lg"
      fullWidth
      PaperProps={{
        sx: { height: '80vh' },
      }}
    >
      <DialogTitle>
        <Box display="flex" justifyContent="space-between" alignItems="center" gap={2}>
          <Box sx={{ minWidth: 0 }}>
            <Typography variant="h6" noWrap>
              {title}
            </Typography>
            {description && (
              <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                {description}
              </Typography>
            )}
          </Box>
          <GameChip label={`${selectedCount} selected`} color="primary" size="small" />
        </Box>
      </DialogTitle>

      <DialogContent dividers>
        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}

        <Box sx={{ mb: 2 }}>
          <TextField
            fullWidth
            placeholder="Search tools by name, server, or description..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon />
                </InputAdornment>
              ),
            }}
            size="small"
            sx={{ mb: 2 }}
          />

          <Box sx={{ borderBottom: 1, borderColor: 'divider', mb: 2 }}>
            <Tabs value={tab} onChange={(_, v) => setTab(v)} variant="scrollable" scrollButtons="auto">
              <Tab label="All" value="all" />
              <Tab label="Enabled" value="enabled" />
              <Tab label="Disabled" value="disabled" />
            </Tabs>
          </Box>

          <Box display="flex" gap={1} alignItems="center" flexWrap="wrap">
            <Button size="small" onClick={handleSelectAllFiltered} disabled={loading || filteredTools.length === 0}>
              Select All Filtered ({filteredTools.length})
            </Button>
            <Button size="small" onClick={handleDeselectAllFiltered} disabled={loading || filteredTools.length === 0}>
              Deselect All Filtered
            </Button>
          </Box>
        </Box>

        {loading ? (
          <Box display="flex" justifyContent="center" alignItems="center" py={6} flexDirection="column" gap={2}>
            <CircularProgress />
            <Typography variant="body2" color="text.secondary">
              Loading MCP tools...
            </Typography>
          </Box>
        ) : filteredTools.length === 0 ? (
          <Box textAlign="center" py={6}>
            <Typography variant="h6" color="text.secondary" gutterBottom>
              No tools found
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Try a different search or check MCP Servers discovery.
            </Typography>
          </Box>
        ) : (
          <Grid container spacing={2}>
            {filteredTools.map((t) => {
              const checked = localSelection.includes(t.tool_name)
              return (
                <Grid item xs={12} md={6} key={`${t.server_id}:${t.tool_name}`}>
                  <Card
                    variant="outlined"
                    sx={{
                      height: '100%',
                      cursor: 'pointer',
                      borderColor: checked ? 'primary.main' : 'divider',
                      bgcolor: checked ? 'action.selected' : 'transparent',
                    }}
                    onClick={() => handleToggle(t.tool_name)}
                  >
                    <CardContent sx={{ display: 'flex', gap: 2 }}>
                      <Checkbox checked={checked} />
                      <Box sx={{ minWidth: 0 }}>
                        <Typography variant="subtitle1" sx={{ fontFamily: 'monospace' }} noWrap>
                          {t.tool_name}
                        </Typography>
                        <Typography variant="caption" color="text.secondary">
                          {t.server_name}
                        </Typography>
                        {t.description && (
                          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
                            {t.description}
                          </Typography>
                        )}
                      </Box>
                    </CardContent>
                  </Card>
                </Grid>
              )
            })}
          </Grid>
        )}
      </DialogContent>

      <DialogActions>
        <Button variant="outlined" onClick={handleCancel}>
          Cancel
        </Button>
        <Button variant="contained" onClick={handleSave} disabled={loading}>
          Save
        </Button>
      </DialogActions>
    </GameDialog>
  )
}

