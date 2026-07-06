import React from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import EventNoteIcon from '@mui/icons-material/EventNote'
import { Box, IconButton, Skeleton, Stack, Typography } from '@mui/material'
import { GameAlert, GameButton, GameChip, GamePanel, GameStatusDot } from '../game'
import type { ActivityEvent } from '../../types/activity'
import { formatRelativeTime } from '../../utils/dateUtils'
import {
  activityCategoryColor,
  activityCategoryLabel,
  activityStatusTone,
  humanize,
} from './activityMeta'
/**
 * RecentActivityCard
 *
 * A compact, reusable "recent activity" feed built on GameTheme primitives
 * (GamePanel + GameStatusDot + GameChip). Purely presentational — it takes a
 * list of ActivityEvents and render callbacks, so it can be dropped on the
 * dashboard, an agent page, or anywhere a glanceable activity feed belongs.
 * Data fetching + scoping live in the caller (e.g. RecentActivityPanel).
 *
 * There is deliberately no GameTheme "feed" primitive to reuse — the public
 * ActivityFeedCard is coupled to the public discover URLs and the
 * ActivityTableItem shape (no trace_id) — so this composes the primitives
 * directly against the authenticated `/api/activity` row shape.
 */

export interface RecentActivityCardProps {
  events: ActivityEvent[]
  loading?: boolean
  error?: string | null
  title?: string
  subtitle?: string
  /** Resolve agent_id → display name; falls back to "Agent #id". */
  agentNameById?: Map<number, string>
  /** "View all" action — e.g. navigate to the full Activity page. */
  onViewAll?: () => void
  /** Open a row's trace (e.g. a TraceDrawer). Shown only when a row has trace_id. */
  onOpenTrace?: (traceId: string) => void
  /** Max rows to render. */
  maxRows?: number
}

const ROW_BORDER = '1px solid var(--game-border, rgba(255,255,255,0.06))'

export default function RecentActivityCard({
  events,
  loading,
  error,
  title = 'Recent Activity',
  subtitle,
  agentNameById,
  onViewAll,
  onOpenTrace,
  maxRows = 8,
}: RecentActivityCardProps) {
  const rows = events.slice(0, maxRows)

  return (
    <GamePanel
      title={title}
      subtitle={subtitle}
      icon={<EventNoteIcon />}
      variant="default"
      glowColor="var(--game-primary)"
      noPadding
      maxHeight={480}
      agentId="recent-activity-panel"
      agentSection="activity"
      actions={
        onViewAll ? (
          <GameButton variant="ghost" size="sm" onClick={onViewAll} agentId="recent-activity-view-all">
            View all
          </GameButton>
        ) : undefined
      }
    >
      {error ? (
        <Box sx={{ p: 2 }}>
          <GameAlert severity="error" variant="standard">
            {error}
          </GameAlert>
        </Box>
      ) : loading ? (
        <Box>
          {Array.from({ length: Math.min(maxRows, 5) }).map((_, i) => (
            <Box key={i} sx={{ px: 2, py: 1.25, borderBottom: ROW_BORDER }}>
              <Skeleton variant="text" width="70%" sx={{ bgcolor: 'var(--game-surface-2, rgba(255,255,255,0.06))' }} />
              <Skeleton variant="text" width="40%" sx={{ bgcolor: 'var(--game-surface-2, rgba(255,255,255,0.04))' }} />
            </Box>
          ))}
        </Box>
      ) : rows.length === 0 ? (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 4, px: 2 }}>
          <GameAlert severity="info" variant="standard">
            No recent activity in this window.
          </GameAlert>
        </Box>
      ) : (
        <Box role="list">
          {rows.map((e) => {
            const agentLabel = e.agent_id == null ? null : agentNameById?.get(e.agent_id) ?? `Agent #${e.agent_id}`
            return (
              <Box
                key={e.event_id}
                role="listitem"
                sx={{
                  display: 'flex',
                  alignItems: 'flex-start',
                  gap: 1.25,
                  px: 2,
                  py: 1.25,
                  borderBottom: ROW_BORDER,
                  '&:last-of-type': { borderBottom: 'none' },
                  transition: 'background-color 120ms ease',
                  '&:hover': { backgroundColor: 'var(--game-surface-2, rgba(255,255,255,0.03))' },
                }}
              >
                <GameStatusDot tone={activityStatusTone(e.status)} size="sm" />
                <Box sx={{ flex: 1, minWidth: 0 }}>
                  <Typography
                    variant="body2"
                    sx={{
                      fontWeight: 600,
                      color: 'var(--game-text-primary)',
                      lineHeight: 1.35,
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    }}
                    title={e.title}
                  >
                    {e.title}
                  </Typography>
                  <Stack direction="row" spacing={1} alignItems="center" sx={{ mt: 0.25, flexWrap: 'wrap' }}>
                    <GameChip
                      label={activityCategoryLabel(e.category)}
                      size="sm"
                      variant="soft"
                      color={activityCategoryColor(e.category)}
                    />
                    {agentLabel && (
                      <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                        {agentLabel}
                      </Typography>
                    )}
                    <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                      · {humanize(e.event_type)}
                    </Typography>
                  </Stack>
                </Box>
                <Stack direction="row" spacing={0.25} alignItems="center" sx={{ flexShrink: 0, pt: 0.25 }}>
                  {e.timestamp && (
                    <Typography
                      variant="caption"
                      sx={{ color: 'var(--game-text-muted)', whiteSpace: 'nowrap' }}
                      title={new Date(e.timestamp).toLocaleString()}
                    >
                      {formatRelativeTime(e.timestamp)}
                    </Typography>
                  )}
                  {e.trace_id && onOpenTrace && (
                    <IconButton
                      size="small"
                      title="Expand trace"
                      onClick={() => onOpenTrace(e.trace_id as string)}
                      sx={{ color: 'var(--game-text-muted)', '&:hover': { color: 'var(--game-primary)' } }}
                    >
                      <AccountTreeIcon sx={{ fontSize: 16 }} />
                    </IconButton>
                  )}
                </Stack>
              </Box>
            )
          })}
        </Box>
      )}
    </GamePanel>
  )
}
