import React from 'react'
import LaunchIcon from '@mui/icons-material/Launch'
import TimelineIcon from '@mui/icons-material/Timeline'
import { Alert, Box, Button, Stack, Typography } from '@mui/material'

interface TracingPanelProps {
  ecosystemId?: string
  agentId?: string
  height?: number
}

// Phoenix's UI port in the dev compose. Production deployments using a managed
// collector (Tempo, Honeycomb, Grafana Cloud) will use a different URL; for
// now the in-app panel points at the dev URL since that's the audience this
// component serves.
const PHOENIX_UI_URL = `${window.location.protocol}//${window.location.hostname}:17006`

export const TracingPanel: React.FC<TracingPanelProps> = ({ height = 600 }) => {
  return (
    <Box
      sx={{
        height,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        p: 4,
      }}
    >
      <Stack spacing={3} alignItems="center" sx={{ maxWidth: 560, textAlign: 'center' }}>
        <TimelineIcon sx={{ fontSize: 64, opacity: 0.6 }} />
        <Typography variant="h6">Tracing lives in Phoenix</Typography>
        <Typography variant="body2" color="text.secondary">
          Distributed traces — agent turns, LLM calls, MCP tool invocations,
          workflows — are exported to Arize Phoenix via OTLP. The Phoenix UI
          has timeline rendering, GenAI semconv decoding, and span search
          built in; we point at it rather than re-rendering it here.
        </Typography>
        <Alert severity="info" sx={{ textAlign: 'left' }}>
          Filter on <code>service.name = laborforge-api</code> (or{' '}
          <code>laborforge-worker</code>, <code>laborforge-worker-low</code>,{' '}
          <code>laborforge-celery-beat</code>) to scope by service, and{' '}
          <code>laborforge.ecosystem_id</code> to scope by tenant.
        </Alert>
        <Button
          variant="contained"
          color="primary"
          startIcon={<LaunchIcon />}
          href={PHOENIX_UI_URL}
          target="_blank"
          rel="noopener noreferrer"
        >
          Open Phoenix UI
        </Button>
      </Stack>
    </Box>
  )
}
