import React from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import { Box, CircularProgress, Divider, Link, Stack, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { GameButton, GameChip, GameDialog, GameStatusDot } from '../game'
import { useTrace } from '../../hooks/useActivity'
import type {
  TraceLog,
  TraceMessage,
  TraceToolCall,
} from '../../types/activity'
import { activityStatusTone, humanize } from './activityMeta'
/**
 * TraceDrawer
 *
 * Opens from any activity row's `trace_id` and reconstructs the whole operation
 * from `GET /api/traces/{id}` — the cross-subsystem correlation spine (events +
 * the turn's messages + tool calls + logs + LLM cost + federation hops). This is
 * the Phase-4 payoff surfaced in the UI: one id, the full story.
 *
 * Controlled by `traceId` (null = closed). Rendered once at the page level and
 * driven by drawer state, so the underlying query stays disabled until opened.
 */

interface TraceDrawerProps {
  traceId: string | null
  onClose: () => void
}

const mono = {
  fontFamily: 'var(--game-font-mono, monospace)',
  fontSize: '0.78rem',
  color: 'var(--game-text-secondary)',
  wordBreak: 'break-all' as const,
}

function SectionHeading({ label, count }: { label: string; count: number }) {
  return (
    <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
      <Typography
        variant="overline"
        sx={{ color: 'var(--game-text-secondary)', letterSpacing: '0.08em', fontWeight: 700 }}
      >
        {label}
      </Typography>
      <GameChip label={String(count)} size="sm" variant="soft" color={count ? 'primary' : 'default'} />
    </Stack>
  )
}

function Row({ children }: { children: React.ReactNode }) {
  return (
    <Box
      sx={{
        py: 0.75,
        px: 1,
        borderRadius: 1,
        '&:nth-of-type(odd)': { backgroundColor: 'var(--game-surface-2, rgba(255,255,255,0.03))' },
      }}
    >
      {children}
    </Box>
  )
}

export default function TraceDrawer({ traceId, onClose }: TraceDrawerProps) {
  const navigate = useNavigate()
  const { data, isLoading, isError, error } = useTrace(traceId)

  const shortId = traceId ? `${traceId.slice(0, 8)}…${traceId.slice(-4)}` : ''
  const summary = data?.summary

  return (
    <GameDialog
      open={!!traceId}
      onClose={onClose}
      size="lg"
      variant="info"
      title={
        <Stack direction="row" alignItems="center" spacing={1}>
          <AccountTreeIcon fontSize="small" />
          <span>Trace</span>
          <Typography component="span" sx={mono}>
            {shortId}
          </Typography>
        </Stack>
      }
      description="The full cross-subsystem operation joined by trace_id."
      actions={<GameButton variant="secondary" onClick={onClose}>Close</GameButton>}
    >
      {isLoading && (
        <Stack alignItems="center" justifyContent="center" sx={{ py: 6 }} spacing={2}>
          <CircularProgress size={28} sx={{ color: 'var(--game-primary)' }} />
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
            Reconstructing trace…
          </Typography>
        </Stack>
      )}

      {isError && (
        <Typography variant="body2" sx={{ color: 'var(--game-danger, #ff3366)', py: 3 }}>
          {(error as Error)?.message || 'Unable to load this trace.'}
        </Typography>
      )}

      {data && !isLoading && !data.found && (
        <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)', py: 3 }}>
          No correlated rows found for this trace. Older activity predates the
          trace spine and cannot be expanded.
        </Typography>
      )}

      {data && data.found && (
        <Stack spacing={2.5} sx={{ pt: 1 }}>
          {/* Summary strip */}
          {summary && (
            <Stack direction="row" flexWrap="wrap" gap={1}>
              <GameChip label={`${summary.events} events`} size="sm" variant="soft" color="primary" />
              <GameChip label={`${summary.messages} messages`} size="sm" variant="soft" color="info" />
              <GameChip label={`${summary.tool_calls} tool calls`} size="sm" variant="soft" color="secondary" />
              <GameChip label={`${summary.logs} logs`} size="sm" variant="soft" color="default" />
              <GameChip
                label={`$${summary.cost_usd.toFixed(4)} · ${summary.cost_records} records`}
                size="sm"
                variant="soft"
                color="success"
              />
              {summary.federated && (
                <GameChip label="Federated" size="sm" variant="outlined" color="warning" />
              )}
            </Stack>
          )}

          {data.ecosystems?.length > 0 && (
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
              Ecosystems touched: {data.ecosystems.join(', ')}
            </Typography>
          )}

          {/* Cross-links to the timed span hierarchy. The in-app waterfall is
              always reachable; the Jaeger deep-link only exists when the OTEL
              exporter is enabled. */}
          <Stack direction="row" alignItems="center" spacing={2} flexWrap="wrap">
            {traceId && (
              <GameButton
                size="sm"
                variant="ghost"
                startIcon={<AccountTreeIcon sx={{ fontSize: 16 }} />}
                onClick={() => navigate(`/logging/trace/${traceId}`)}
              >
                View span waterfall
              </GameButton>
            )}
            {data.otel_deep_link && (
              <Link
                href={data.otel_deep_link}
                target="_blank"
                rel="noopener noreferrer"
                sx={{ display: 'inline-flex', alignItems: 'center', gap: 0.5, color: 'var(--game-primary)', fontSize: '0.85rem' }}
              >
                Open in trace viewer <OpenInNewIcon sx={{ fontSize: 14 }} />
              </Link>
            )}
          </Stack>

          {/* Tool calls */}
          {data.tool_calls && data.tool_calls.length > 0 && (
            <Box>
              <Divider sx={{ mb: 1.5, borderColor: 'var(--game-border, rgba(255,255,255,0.08))' }} />
              <SectionHeading label="Tool calls" count={data.tool_calls.length} />
              {data.tool_calls.map((t: TraceToolCall) => (
                <Row key={`tool-${t.id}`}>
                  <Stack direction="row" alignItems="center" spacing={1} flexWrap="wrap">
                    <GameStatusDot tone={t.success === false ? 'error' : 'success'} size="sm" />
                    <Typography variant="body2" sx={{ fontWeight: 600, color: 'var(--game-text-primary)' }}>
                      {t.tool_name || 'tool'}
                    </Typography>
                    {typeof t.duration_ms === 'number' && (
                      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                        {t.duration_ms} ms
                      </Typography>
                    )}
                    {t.error_message && (
                      <Typography variant="caption" sx={{ color: 'var(--game-danger, #ff3366)' }}>
                        {t.error_message}
                      </Typography>
                    )}
                  </Stack>
                </Row>
              ))}
            </Box>
          )}

          {/* Messages */}
          {data.messages && data.messages.length > 0 && (
            <Box>
              <Divider sx={{ mb: 1.5, borderColor: 'var(--game-border, rgba(255,255,255,0.08))' }} />
              <SectionHeading label="Messages" count={data.messages.length} />
              {data.messages.map((m: TraceMessage) => (
                <Row key={`msg-${m.id}`}>
                  <Stack direction="row" spacing={1} alignItems="baseline">
                    <GameChip
                      label={m.role || m.sender || 'message'}
                      size="sm"
                      variant="outlined"
                      color="info"
                    />
                    <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                      {m.preview || <em>(no preview)</em>}
                    </Typography>
                  </Stack>
                </Row>
              ))}
            </Box>
          )}

          {/* Logs */}
          {data.logs && data.logs.length > 0 && (
            <Box>
              <Divider sx={{ mb: 1.5, borderColor: 'var(--game-border, rgba(255,255,255,0.08))' }} />
              <SectionHeading label="Logs" count={data.logs.length} />
              {data.logs.map((l: TraceLog) => (
                <Row key={`log-${l.id}`}>
                  <Stack direction="row" spacing={1} alignItems="baseline" flexWrap="wrap">
                    <Typography
                      component="span"
                      sx={{ ...mono, fontWeight: 700, color: l.level === 'ERROR' ? 'var(--game-danger, #ff3366)' : 'var(--game-text-muted)' }}
                    >
                      {(l.level || 'INFO').toUpperCase()}
                    </Typography>
                    {l.category && (
                      <Typography component="span" sx={{ ...mono }}>
                        {l.category}
                      </Typography>
                    )}
                    <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                      {l.message}
                    </Typography>
                  </Stack>
                </Row>
              ))}
            </Box>
          )}

          {/* Federation hops */}
          {data.federation && data.federation.hops.length > 0 && (
            <Box>
              <Divider sx={{ mb: 1.5, borderColor: 'var(--game-border, rgba(255,255,255,0.08))' }} />
              <SectionHeading label="Federation hops" count={data.federation.hops.length} />
              {data.federation.hops.map((h, i) => (
                <Row key={`hop-${h.federation_trace_id}-${i}`}>
                  <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap">
                    <GameChip label={`hop ${h.hop_number ?? '?'}`} size="sm" variant="soft" color="warning" />
                    <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                      {h.from_instance_id ?? '?'} → {h.to_instance_id ?? '?'}
                    </Typography>
                    {h.status && (
                      <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                        {humanize(h.status)}
                      </Typography>
                    )}
                  </Stack>
                </Row>
              ))}
            </Box>
          )}
        </Stack>
      )}
    </GameDialog>
  )
}
