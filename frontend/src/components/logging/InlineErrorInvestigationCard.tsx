import React, { useMemo, useState } from 'react'
import BugReportIcon from '@mui/icons-material/BugReport'
import CloseIcon from '@mui/icons-material/Close'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import {
  Alert,
  Box,
  Button,
  Collapse,
  Divider,
  Drawer,
  IconButton,
  Paper,
  Stack,
  Typography
} from '@mui/material'
import { api } from '../../api'
import { TraceWaterfallViewer } from '../tracing/TraceWaterfallViewer'


function extractId(label: string, text: string): string | null {
  const re = new RegExp(`${label}\\s*:\\s*([a-zA-Z0-9\\-]{8,64})`, 'i')
  const m = re.exec(text || '')
  return m?.[1] || null
}

export function extractErrorCorrelationFromText(text: string): {
  logId?: string
  traceId?: string
} {
  const logId = extractId('log_id', text) || extractId('error_id', text) || undefined
  const traceId = extractId('trace_id', text) || undefined
  return { logId, traceId }
}

export const InlineErrorInvestigationCard: React.FC<{
  text: string
  ecosystemSlug: string
  conversationId?: number
}> = ({ text, ecosystemSlug, conversationId }) => {
  const { logId, traceId } = useMemo(() => extractErrorCorrelationFromText(text), [text])
  const [expanded, setExpanded] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [drawerMode, setDrawerMode] = useState<'trace' | 'log'>('trace')
  const [logDetails, setLogDetails] = useState<any>(null)
  const [loadingDetails, setLoadingDetails] = useState(false)
  const hasAny = Boolean(logId || traceId)

  if (!hasAny) return null

  const openTrace = () => {
    if (!traceId) return
    setDrawerMode('trace')
    setDrawerOpen(true)
  }

  const openLog = async () => {
    if (!logId) return
    setDrawerMode('log')
    setDrawerOpen(true)
    try {
      setLoadingDetails(true)
      const res = await api.get(`/api/logging/details/${logId}`)
      setLogDetails(res.data)
    } catch (e) {
      setLogDetails({ error: 'Failed to load log details' })
    } finally {
      setLoadingDetails(false)
    }
  }

  return (
    <>
      <Alert
        severity="error"
        icon={<BugReportIcon />}
        sx={{ mt: 1.5 }}
        action={
          <Button size="small" onClick={() => setExpanded(v => !v)} color="inherit">
            {expanded ? 'Hide' : 'Investigate'}
          </Button>
        }
      >
        <Typography variant="body2" sx={{ fontWeight: 700 }}>
          Error has diagnostics attached
        </Typography>
        <Typography variant="caption" color="text.secondary">
          {logId ? `log_id=${logId}` : ''}{logId && traceId ? ' · ' : ''}{traceId ? `trace_id=${traceId}` : ''}
        </Typography>

        <Collapse in={expanded}>
          <Divider sx={{ my: 1.5 }} />
          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            {traceId && (
              <Button size="small" variant="contained" onClick={openTrace}>
                Show trace
              </Button>
            )}
            {logId && (
              <Button size="small" variant="outlined" onClick={openLog}>
                Show log details
              </Button>
            )}
            {conversationId != null && (
              <Button
                size="small"
                variant="text"
                endIcon={<OpenInNewIcon fontSize="small" />}
                onClick={() => window.open(`/ecosystem/${ecosystemSlug}/conversation/${conversationId}`, '_blank')}
              >
                Open conversation
              </Button>
            )}
          </Stack>
        </Collapse>
      </Alert>

      <Drawer
        anchor="right"
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        PaperProps={{ sx: { width: { xs: '100%', sm: 560, md: 760 }, p: 2 } }}
      >
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 2, mb: 1 }}>
          <Box>
            <Typography variant="h6" sx={{ fontWeight: 900 }}>
              {drawerMode === 'trace' ? 'Request trace' : 'Log details'}
            </Typography>
            <Typography variant="caption" color="text.secondary" sx={{ fontFamily: 'monospace' }}>
              {drawerMode === 'trace' ? traceId : logId}
            </Typography>
          </Box>
          <IconButton onClick={() => setDrawerOpen(false)}>
            <CloseIcon />
          </IconButton>
        </Box>

        {drawerMode === 'trace' && traceId && (
          <TraceWaterfallViewer traceId={traceId} />
        )}

        {drawerMode === 'log' && (
          <Paper variant="outlined" sx={{ p: 2 }}>
            {loadingDetails ? (
              <Typography>Loading…</Typography>
            ) : (
              <pre style={{ margin: 0, whiteSpace: 'pre-wrap', wordBreak: 'break-word', fontSize: 12 }}>
                {JSON.stringify(logDetails, null, 2)}
              </pre>
            )}
          </Paper>
        )}
      </Drawer>
    </>
  )
}


