import React from 'react'
import { Box, Typography } from '@mui/material'
import type { Artifact, LiveViewportArtifact as LiveViewportArtifactType } from '../../types/artifacts'
import { isLiveViewportArtifact } from '../../types/artifacts'
import { useViewportSession } from '../../stores/viewportStore'
import type { ViewportStatus } from '../../stores/viewportStore'

/**
 * Live Agent View artifact — a watchable viewport for an agent session.
 *
 * Presentational: reads the latest frame + recent actions + coarse status from
 * the viewportStore (keyed by data.session_id). Frames arrive over the existing
 * chat SSE/metadata channel as `viewport_frame` events and are ingested into
 * the store by the SSE parser. See
 * docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md.
 */

interface LiveViewportArtifactProps {
  artifact: Artifact
}

const STATUS_COLOR: Record<ViewportStatus, string> = {
  idle: 'var(--game-text-muted)',
  working: 'var(--game-success)',
  blocked: 'var(--game-danger)',
  waiting: 'var(--game-degraded)',
  done: 'var(--game-text-secondary)',
}

const STATUS_LABEL: Record<ViewportStatus, string> = {
  idle: 'Idle',
  working: 'Working',
  blocked: 'Blocked',
  waiting: 'Waiting',
  done: 'Done',
}

function formatAction(action: { action: string; target?: string }): string {
  return action.target ? `${action.action} → ${action.target}` : action.action
}

export const LiveViewportArtifact: React.FC<LiveViewportArtifactProps> = ({ artifact }) => {
  const a = artifact as LiveViewportArtifactType
  const sessionId = a?.data?.session_id ?? ''
  // Hook is called unconditionally (before any early return) per rules-of-hooks.
  const session = useViewportSession(sessionId)

  if (!isLiveViewportArtifact(artifact)) return null

  const latest = session?.latestFrame
  const status: ViewportStatus = session?.status ?? 'idle'
  const actions = session?.recentActions ?? []
  const lastAction = actions.length ? actions[actions.length - 1] : undefined

  const frameW = latest?.width
  const frameH = latest?.height
  const coords = lastAction?.coords
  const showCursor = Boolean(coords && frameW && frameH)
  const cursorX =
    showCursor && coords && frameW ? Math.max(0, Math.min(100, (coords[0] / frameW) * 100)) : 0
  const cursorY =
    showCursor && coords && frameH ? Math.max(0, Math.min(100, (coords[1] / frameH) * 100)) : 0

  return (
    <Box
      data-testid="live-viewport"
      sx={{
        borderRadius: 'var(--game-radius-md)',
        border: '1px solid var(--game-border-subtle)',
        overflow: 'hidden',
        background: 'var(--game-surface-medium)',
      }}
    >
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          px: 1.5,
          py: 1,
        }}
      >
        <Typography
          sx={{
            fontFamily: 'var(--game-font-heading)',
            color: 'var(--game-text-primary)',
            fontSize: 14,
            fontWeight: 600,
          }}
        >
          {a.title || 'Live agent view'}
        </Typography>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
          <Box
            component="span"
            data-testid="live-viewport-status"
            data-status={status}
            sx={{
              width: 8,
              height: 8,
              borderRadius: '50%',
              background: STATUS_COLOR[status],
            }}
          />
          <Typography sx={{ color: 'var(--game-text-secondary)', fontSize: 12 }}>
            {STATUS_LABEL[status]}
          </Typography>
        </Box>
      </Box>

      <Box
        sx={{
          position: 'relative',
          width: '100%',
          aspectRatio: '16 / 10',
          background: 'var(--game-surface-light)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {latest ? (
          <>
            <img
              data-testid="live-viewport-frame"
              src={latest.frameRef}
              alt={a.title || 'Agent viewport'}
              style={{ width: '100%', height: '100%', objectFit: 'contain', display: 'block' }}
            />
            {showCursor && (
              <Box
                data-testid="live-viewport-cursor"
                sx={{
                  position: 'absolute',
                  left: `${cursorX}%`,
                  top: `${cursorY}%`,
                  width: 18,
                  height: 18,
                  marginLeft: '-9px',
                  marginTop: '-9px',
                  borderRadius: '50%',
                  border: '2px solid var(--game-success)',
                  boxShadow: '0 0 0 2px rgba(0,0,0,0.35)',
                  pointerEvents: 'none',
                }}
              />
            )}
          </>
        ) : (
          <Typography
            data-testid="live-viewport-empty"
            sx={{ color: 'var(--game-text-muted)', fontSize: 13, px: 2, textAlign: 'center' }}
          >
            Waiting for the agent to start…
          </Typography>
        )}
      </Box>

      {lastAction && (
        <Box sx={{ px: 1.5, py: 0.75, borderTop: '1px solid var(--game-border-subtle)' }}>
          <Typography
            data-testid="live-viewport-action"
            sx={{
              color: 'var(--game-text-secondary)',
              fontSize: 12,
              fontFamily: 'var(--game-font-body)',
            }}
          >
            {formatAction(lastAction)}
          </Typography>
        </Box>
      )}
    </Box>
  )
}

export default LiveViewportArtifact
