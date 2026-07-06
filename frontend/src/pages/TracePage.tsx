import React from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import BackIcon from '@mui/icons-material/ArrowBack'
import { Box, Stack, Typography } from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { useOptionalEcosystem } from '../components/EcosystemProvider'
import { GameAlert, GameButton } from '../components/game'
import { TraceWaterfallViewer } from '../components/tracing/TraceWaterfallViewer'
import { useDocumentTitle } from '../hooks/useDocumentTitle'

/**
 * TracePage — standalone route for the OTEL span-waterfall viewer.
 *
 * Wraps `TraceWaterfallViewer` (which fetches `GET /api/logging/traces/{id}`) in
 * a page shell so a `trace` id can be opened directly by URL. Previously the
 * waterfall was only reachable embedded inside `InlineErrorInvestigationCard`,
 * and `NavigableLink`'s `/logging/trace/{id}` link 404'd for want of a route.
 *
 * Complements the DB-spine `TraceDrawer` (`GET /api/traces/{id}`, opened from
 * activity rows): the drawer reconstructs the correlated cross-subsystem story,
 * this page renders the timed span hierarchy. They cross-link both ways.
 *
 * Route: /logging/trace/:traceId  (and /ecosystem/:slug/logging/trace/:traceId)
 */
export default function TracePage() {
  const navigate = useNavigate()
  const { traceId } = useParams<{ traceId: string }>()
  const ecosystem = useOptionalEcosystem()

  useDocumentTitle(traceId ? `Trace ${traceId.slice(0, 8)}…` : 'Trace', {
    scope: ecosystem?.name,
  })

  return (
    <Box sx={{ p: { xs: 2, md: 3 }, maxWidth: 1400, mx: 'auto', width: '100%' }}>
      {/* Header */}
      <Stack direction="row" alignItems="center" spacing={1.5} sx={{ mb: 2 }}>
        <GameButton
          size="sm"
          variant="ghost"
          startIcon={<BackIcon sx={{ fontSize: 18 }} />}
          onClick={() => navigate(-1)}
        >
          Back
        </GameButton>
        <AccountTreeIcon sx={{ color: 'var(--game-primary)', fontSize: 28 }} />
        <Typography variant="h4" sx={{ fontWeight: 800, color: 'var(--game-text-primary)' }}>
          Span Waterfall
        </Typography>
        {traceId && (
          <Typography
            component="span"
            sx={{
              fontFamily: 'var(--game-font-mono, monospace)',
              fontSize: '0.8rem',
              color: 'var(--game-text-secondary)',
              wordBreak: 'break-all',
            }}
          >
            {traceId}
          </Typography>
        )}
      </Stack>

      {traceId ? (
        <TraceWaterfallViewer traceId={traceId} />
      ) : (
        <GameAlert severity="error">No trace id supplied in the URL.</GameAlert>
      )}
    </Box>
  )
}
