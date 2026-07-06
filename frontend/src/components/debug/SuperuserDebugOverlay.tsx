import React, { useCallback, useEffect, useMemo, useState } from 'react'
import BugReportIcon from '@mui/icons-material/BugReport'
import ClearAllIcon from '@mui/icons-material/ClearAll'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import RefreshIcon from '@mui/icons-material/Refresh'
import {
  Box,
  Button,
  Divider,
  Drawer,
  IconButton,
  Paper,
  Stack,
  Tab,
  Tabs,
  Typography
} from '@mui/material'
import { useLocation } from 'react-router-dom'
import { api } from '../../api'
import { useDebugOverlay } from '../../contexts/DebugOverlayContext'
import {
  clearStartupTelemetryEvents,
  getStartupTelemetryEvents,
  type StartupTelemetryEvent,
} from '../../utils/startupTelemetry'
import { InlineErrorInvestigationCard } from '../logging/InlineErrorInvestigationCard'
import { GameChip, GameTooltip } from '../game'
/**
 * SuperuserDebugOverlay - Debug overlay for superusers
 *
 * Shows detailed API error history, system diagnostics, and debugging tools.
 * Extracted from GlobalDebugOverlay for superuser-only access.
 */

function JsonBlock({ value }: { value: any }) {
  const text = useMemo(() => {
    try {
      return JSON.stringify(value, null, 2)
    } catch {
      return String(value)
    }
  }, [value])
  return (
    <Paper variant="outlined" sx={{ p: 1.5, bgcolor: 'background.default', overflow: 'auto', maxHeight: 260 }}>
      <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>{text}</pre>
    </Paper>
  )
}

export function SuperuserDebugOverlay() {
  const { isOpen, open, close, clear, lastError, history } = useDebugOverlay()
  const location = useLocation()

  const [tab, setTab] = useState(0)
  const [systemDiag, setSystemDiag] = useState<any>(null)
  const [systemDiagError, setSystemDiagError] = useState<string | null>(null)
  const [isLoadingDiag, setIsLoadingDiag] = useState(false)
  const [startupEvents, setStartupEvents] = useState<StartupTelemetryEvent[]>([])

  const copyToClipboard = useCallback(async (payload: any) => {
    try {
      const text = JSON.stringify(payload, null, 2)
      await navigator.clipboard.writeText(text)
    } catch {
      // ignore
    }
  }, [])

  const copyTextToClipboard = useCallback(async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      // ignore
    }
  }, [])

  const refreshDiagnostics = useCallback(async () => {
    setIsLoadingDiag(true)
    setSystemDiagError(null)
    try {
      const resp = await api.get('/api/public/diagnostics')
      setSystemDiag(resp.data)
    } catch (e: any) {
      setSystemDiagError(e?.response?.data?.detail || e?.message || 'Failed to load diagnostics')
      setSystemDiag(null)
    } finally {
      setIsLoadingDiag(false)
    }
    setStartupEvents(getStartupTelemetryEvents())
  }, [])

  // Hotkey: Ctrl+Shift+D
  useEffect(() => {
    const handler = (ev: KeyboardEvent) => {
      if (ev.ctrlKey && ev.shiftKey && (ev.key === 'D' || ev.key === 'd')) {
        ev.preventDefault()
        if (isOpen) close()
        else open()
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [isOpen, open, close])

  useEffect(() => {
    if (isOpen) {
      refreshDiagnostics()
    }
  }, [isOpen, refreshDiagnostics])

  // Reserve bottom space so fixed debug bar does not cover controls.
  useEffect(() => {
    const root = document.documentElement
    // Bar is one row of controls + border; 48px avoids clipping on HiDPI / wrapped chips.
    root.style.setProperty('--superuser-debug-bar-offset', '48px')
    return () => {
      root.style.removeProperty('--superuser-debug-bar-offset')
    }
  }, [])

  const primary = lastError
  const ecosystemSlug = (() => {
    const path = String(location?.pathname || '')
    const m = path.match(/^\/ecosystem\/([^/]+)/)
    return m?.[1] || 'admin'
  })()
  const investigateText = primary
    ? [
        primary.message ? `message: ${primary.message}` : '',
        primary.log_id ? `log_id: ${primary.log_id}` : '',
        primary.trace_id ? `trace_id: ${primary.trace_id}` : '',
        typeof primary.response?.data?.detail === 'string' ? `detail: ${primary.response.data.detail}` : '',
      ]
        .filter(Boolean)
        .join('\n')
    : ''

  const debugReportText = useMemo(() => {
    const lines: string[] = []
    lines.push('LaborForge Debug Overlay Report')
    lines.push(`generated_at: ${new Date().toISOString()}`)
    lines.push(`route: ${String(location?.pathname || '')}`)
    lines.push('')

    if (!primary) {
      lines.push('last_error: none')
    } else {
      lines.push('last_error:')
      lines.push(`  captured_at: ${primary.captured_at}`)
      if (primary.method) lines.push(`  method: ${primary.method}`)
      if (primary.url) lines.push(`  url: ${primary.url}`)
      if (primary.status != null) lines.push(`  status: ${primary.status}`)
      if (primary.ecosystem_id) lines.push(`  ecosystem_id: ${primary.ecosystem_id}`)
      if (primary.request_id) lines.push(`  request_id: ${primary.request_id}`)
      if (primary.trace_id) lines.push(`  trace_id: ${primary.trace_id}`)
      if (primary.span_id) lines.push(`  span_id: ${primary.span_id}`)
      if (primary.log_id) lines.push(`  log_id: ${primary.log_id}`)
      if (primary.message) lines.push(`  message: ${primary.message}`)
      if (typeof primary.response?.data?.detail === 'string') lines.push(`  detail: ${primary.response.data.detail}`)
      lines.push('')
      lines.push('last_error.request:')
      try {
        lines.push(JSON.stringify(primary.request ?? null, null, 2))
      } catch {
        lines.push(String(primary.request))
      }
      lines.push('')
      lines.push('last_error.response:')
      try {
        lines.push(JSON.stringify(primary.response ?? null, null, 2))
      } catch {
        lines.push(String(primary.response))
      }
    }

    lines.push('')
    lines.push('platform_diagnostics:')
    if (systemDiagError) {
      lines.push(`  error: ${systemDiagError}`)
    } else if (!systemDiag) {
      lines.push('  status: not_loaded')
    } else {
      try {
        lines.push(JSON.stringify(systemDiag, null, 2))
      } catch {
        lines.push(String(systemDiag))
      }
    }

    lines.push('')
    lines.push('startup_telemetry:')
    if (!startupEvents.length) {
      lines.push('  status: empty')
    } else {
      for (const event of startupEvents.slice(-20)) {
        lines.push(`  - ${event.relativeMs}ms ${event.event} path=${event.path}`)
        if (event.details) {
          try {
            lines.push(`    details: ${JSON.stringify(event.details)}`)
          } catch {
            lines.push(`    details: ${String(event.details)}`)
          }
        }
      }
    }

    lines.push('')
    lines.push('history_count: ' + String(history.length))
    if (history.length) {
      lines.push('history_sample:')
      for (const h of history.slice(0, 5)) {
        lines.push(
          `  - ${h.captured_at} ${h.status != null ? `HTTP ${h.status}` : 'HTTP ?'} ${h.method || ''} ${h.url || ''} request_id=${h.request_id || ''} trace_id=${h.trace_id || ''}`
        )
      }
    }
    lines.push('')

    return lines.join('\n')
  }, [history, location?.pathname, primary, startupEvents, systemDiag, systemDiagError])

  return (
    <>
      {/* Bottom bar - non-floating, at the very bottom of the page */}
      <Box
        sx={{
          position: 'fixed',
          left: 0,
          right: 0,
          bottom: 0,
          zIndex: 1100,
          bgcolor: 'rgba(0, 0, 0, 0.6)',
          backdropFilter: 'blur(4px)',
          borderTop: '1px solid rgba(255, 255, 255, 0.1)',
          py: 0.5,
          px: 2,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          gap: 2,
        }}
      >
        <Button
          onClick={open}
          size="small"
          startIcon={<BugReportIcon sx={{ fontSize: 16 }} />}
          sx={{
            color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.7))',
            fontSize: '0.75rem',
            textTransform: 'none',
            '&:hover': {
              color: 'var(--game-text-primary, rgba(255, 255, 255, 0.9))',
              bgcolor: 'rgba(255, 255, 255, 0.1)',
            },
          }}
        >
          Debug (Ctrl+Shift+D)
        </Button>
        {lastError && (
          <GameChip
            size="small"
            label={`${history.length} error${history.length !== 1 ? 's' : ''}`}
            color="error"
            sx={{ height: 20, fontSize: '0.7rem' }}
          />
        )}
        <GameChip
          size="small"
          label={`${startupEvents.length} startup event${startupEvents.length !== 1 ? 's' : ''}`}
          sx={{ height: 20, fontSize: '0.7rem' }}
        />
        <Typography
          variant="caption"
          sx={{ color: 'var(--game-text-muted, rgba(255, 255, 255, 0.5))', fontSize: '0.7rem' }}
        >
          Superuser Mode
        </Typography>
      </Box>

      <Drawer anchor="right" open={isOpen} onClose={close} PaperProps={{ sx: { width: { xs: '92vw', sm: 520 } } }}>
        <Box sx={{ p: 2, display: 'grid', gap: 1 }}>
          <Stack direction="row" alignItems="center" justifyContent="space-between" gap={1}>
            <Box>
              <Typography variant="h6">Debug Overlay</Typography>
              <Typography variant="body2" color="text.secondary">
                Last failing request + system snapshot (superuser only)
              </Typography>
            </Box>
            <Stack direction="row" gap={1}>
              <GameTooltip title="Copy a single pasteable report (last error + system diagnostics)">
                <Button
                  variant="contained"
                  startIcon={<ContentCopyIcon />}
                  onClick={() => copyTextToClipboard(debugReportText)}
                  sx={{ minWidth: 140 }}
                >
                  Copy report
                </Button>
              </GameTooltip>
              <GameTooltip title="Refresh system diagnostics">
                <span>
                  <IconButton onClick={refreshDiagnostics} disabled={isLoadingDiag}>
                    <RefreshIcon />
                  </IconButton>
                </span>
              </GameTooltip>
              <GameTooltip title="Clear captured errors">
                <IconButton onClick={clear}>
                  <ClearAllIcon />
                </IconButton>
              </GameTooltip>
              <Button onClick={close} variant="outlined">
                Close
              </Button>
            </Stack>
          </Stack>

          <Divider />

          <Tabs value={tab} onChange={(_, v) => setTab(v)} variant="scrollable">
            <Tab label={`Last error${primary ? '' : ' (none)'}`} />
            <Tab label={`History (${history.length})`} />
            <Tab label="System" />
            <Tab label={`Startup (${startupEvents.length})`} />
          </Tabs>

          {tab === 0 && (
            <Box sx={{ display: 'grid', gap: 1.5 }}>
              {!primary && (
                <Typography variant="body2" color="text.secondary">
                  No captured errors yet. Use the app normally; the next failing API request will show up here.
                </Typography>
              )}

              {primary && (
                <>
                  <Stack direction="row" gap={1} flexWrap="wrap">
                    {primary.status != null && <GameChip size="small" label={`HTTP ${primary.status}`} />}
                    {primary.method && <GameChip size="small" label={primary.method} />}
                    {primary.request_id && <GameChip size="small" label={`request_id: ${primary.request_id}`} />}
                    {primary.trace_id && <GameChip size="small" label={`trace_id: ${primary.trace_id}`} />}
                    {primary.ecosystem_id && <GameChip size="small" label={`eco: ${primary.ecosystem_id}`} />}
                  </Stack>

                  <Typography variant="body2" sx={{ wordBreak: 'break-word' }}>
                    <strong>URL</strong>: {primary.url || '(unknown)'}
                  </Typography>

                  {(primary.log_id || primary.trace_id) && (
                    <InlineErrorInvestigationCard text={investigateText} ecosystemSlug={ecosystemSlug} />
                  )}

                  <Stack direction="row" gap={1}>
                    <Button
                      variant="contained"
                      startIcon={<ContentCopyIcon />}
                      onClick={() => copyToClipboard(primary)}
                      sx={{ minWidth: 140 }}
                    >
                      Copy JSON
                    </Button>
                  </Stack>

                  <Typography variant="subtitle2">Response</Typography>
                  <JsonBlock value={primary.response} />

                  <Typography variant="subtitle2">Request</Typography>
                  <JsonBlock value={primary.request} />
                </>
              )}
            </Box>
          )}

          {tab === 1 && (
            <Box sx={{ display: 'grid', gap: 1.5 }}>
              {history.length === 0 && (
                <Typography variant="body2" color="text.secondary">
                  Empty.
                </Typography>
              )}
              {history.map((h, idx) => (
                <Paper key={idx} variant="outlined" sx={{ p: 1.25, display: 'grid', gap: 0.75 }}>
                  <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center">
                    <GameChip size="small" label={h.status != null ? `HTTP ${h.status}` : 'HTTP ?'} />
                    {h.method && <GameChip size="small" label={h.method} />}
                    {h.request_id && <GameChip size="small" label={`request_id: ${h.request_id}`} />}
                    {h.trace_id && <GameChip size="small" label={`trace_id: ${h.trace_id}`} />}
                  </Stack>
                  <Typography variant="caption" color="text.secondary">
                    {h.captured_at}
                  </Typography>
                  <Typography variant="body2" sx={{ wordBreak: 'break-word' }}>
                    {h.url || '(unknown url)'}
                  </Typography>
                  <Stack direction="row" gap={1}>
                    <Button size="small" onClick={() => copyToClipboard(h)} startIcon={<ContentCopyIcon />}>
                      Copy
                    </Button>
                  </Stack>
                </Paper>
              ))}
            </Box>
          )}

          {tab === 2 && (
            <Box sx={{ display: 'grid', gap: 1.5 }}>
              {systemDiagError && (
                <Paper variant="outlined" sx={{ p: 1.5 }}>
                  <Typography variant="subtitle2" color="error">
                    Diagnostics error
                  </Typography>
                  <Typography variant="body2">{systemDiagError}</Typography>
                </Paper>
              )}

              {!systemDiag && !systemDiagError && (
                <Typography variant="body2" color="text.secondary">
                  Loading...
                </Typography>
              )}

              {systemDiag && (
                <>
                  <Stack direction="row" gap={1}>
                    <Button variant="contained" startIcon={<ContentCopyIcon />} onClick={() => copyToClipboard(systemDiag)}>
                      Copy JSON
                    </Button>
                  </Stack>
                  <JsonBlock value={systemDiag} />
                </>
              )}
            </Box>
          )}

          {tab === 3 && (
            <Box sx={{ display: 'grid', gap: 1.5 }}>
              <Stack direction="row" gap={1} flexWrap="wrap">
                <Button
                  variant="contained"
                  startIcon={<ContentCopyIcon />}
                  onClick={() => copyToClipboard(startupEvents)}
                  disabled={startupEvents.length === 0}
                >
                  Copy JSON
                </Button>
                <Button
                  variant="outlined"
                  startIcon={<RefreshIcon />}
                  onClick={() => setStartupEvents(getStartupTelemetryEvents())}
                >
                  Refresh
                </Button>
                <Button
                  variant="outlined"
                  startIcon={<ClearAllIcon />}
                  onClick={() => {
                    clearStartupTelemetryEvents()
                    setStartupEvents([])
                  }}
                  disabled={startupEvents.length === 0}
                >
                  Clear startup
                </Button>
              </Stack>

              {startupEvents.length === 0 && (
                <Typography variant="body2" color="text.secondary">
                  No startup telemetry captured yet for this session.
                </Typography>
              )}

              {startupEvents.length > 0 && startupEvents.slice().reverse().map((event) => (
                <Paper key={event.id} variant="outlined" sx={{ p: 1.25, display: 'grid', gap: 0.75 }}>
                  <Stack direction="row" gap={1} flexWrap="wrap" alignItems="center">
                    <GameChip size="small" label={`${event.relativeMs} ms`} />
                    <GameChip size="small" label={event.event} />
                    <GameChip size="small" label={event.path || '(unknown path)'} />
                  </Stack>
                  <Typography variant="caption" color="text.secondary">
                    {event.timestamp}
                  </Typography>
                  {event.details && <JsonBlock value={event.details} />}
                </Paper>
              ))}
            </Box>
          )}
        </Box>
      </Drawer>
    </>
  )
}
