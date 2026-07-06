import React from 'react'
import CloseIcon from '@mui/icons-material/Close'
import LaunchIcon from '@mui/icons-material/Launch'
import { Box, IconButton, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { buildResourceUrl, transformEcosystemUrl } from '../../utils/resourceUrls'
import MarkdownRenderer from '../chat/MarkdownRenderer'
import { GameBadge, GameButton, GameCard, GamePanel } from '../game'
import {
  normalizeNotificationMessage,
  normalizeNotificationTitle,
  resolveNotificationEcosystemLabel,
} from './notificationDisplay'

export interface NotificationDetails {
  id: number
  user_id?: number | null
  agent_id?: number | null
  ecosystem_id?: number | null
  type: string
  category: string
  priority: string
  title: string
  message: string
  data: any
  action_url?: string
  is_read: boolean
  created_at: string
}

interface NotificationDetailsPanelProps {
  notification: NotificationDetails
  ecosystemSlug: string
  ecosystemName?: string
  ecosystemId?: number
  onClose?: () => void
}

const PRIORITY_COLORS: Record<string, string> = {
  critical: 'var(--game-error, #f44336)',
  high: 'var(--game-warning, #ff9800)',
  normal: 'var(--game-primary, #00f0ff)',
  low: 'var(--game-text-muted, #9e9e9e)',
}

const PRIORITY_SEVERITY: Record<string, 'error' | 'warning' | 'info' | 'success'> = {
  critical: 'error',
  high: 'warning',
  normal: 'info',
  low: 'info',
}

export const NotificationDetailsPanel: React.FC<NotificationDetailsPanelProps> = ({
  notification,
  ecosystemSlug,
  ecosystemName,
  ecosystemId,
  onClose,
}) => {
  const navigate = useNavigate()
  const data = notification.data || {}
  const groupEvents: any[] = Array.isArray(data?._group_events) ? data._group_events : []
  const priorityColor = PRIORITY_COLORS[notification.priority] || PRIORITY_COLORS.normal
  const resolvedEcosystemLabel = resolveNotificationEcosystemLabel(notification, {
    id: ecosystemId,
    name: ecosystemName,
  })
  const displayTitle = normalizeNotificationTitle(notification.title, resolvedEcosystemLabel)
  const displayMessage = normalizeNotificationMessage(notification.message, resolvedEcosystemLabel)

  // Build context links
  const links: Array<{ label: string; onClick: () => void }> = []

  const conversationId = data.conversation_id ?? data.conversationId
  if (conversationId) {
    links.push({
      label: 'Open Conversation',
      onClick: () => navigateWithIntent(navigate, buildResourceUrl('conversation', conversationId, ecosystemSlug)),
    })
  }

  const taskId = data.task_id ?? data.taskId
  if (taskId) {
    links.push({
      label: 'Open Task',
      onClick: () => navigateWithIntent(navigate, buildResourceUrl('task', taskId, ecosystemSlug)),
    })
  }

  const workflowId = data.workflow_id ?? data.workflowId
  if (workflowId) {
    links.push({
      label: 'Open Workflow',
      onClick: () => navigate(buildResourceUrl('workflow', workflowId, ecosystemSlug)),
    })
  }

  const rawActionUrl = notification.action_url ?? data.action_url ?? data.actionUrl
  if (rawActionUrl) {
    links.push({
      label: 'View Related',
      onClick: () => navigate(transformEcosystemUrl(rawActionUrl, ecosystemSlug)),
    })
  }

  return (
    <GamePanel
      title="Details"
      variant="default"
      glowColor={priorityColor}
      actions={
        onClose && (
          <IconButton
            size="small"
            onClick={onClose}
            sx={{ color: 'var(--game-text-muted)' }}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        )
      }
    >
      {/* Header */}
      <Box sx={{ mb: 2 }}>
        <Box
          sx={{
            display: 'flex',
            alignItems: 'flex-start',
            justifyContent: 'space-between',
            gap: 1,
            mb: 1,
          }}
        >
          <Typography
            variant="h6"
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 700,
              color: 'var(--game-text-primary)',
              lineHeight: 1.3,
            }}
          >
            {displayTitle}
          </Typography>
        </Box>

        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', alignItems: 'center' }}>
          <GameBadge variant="outlined" severity={PRIORITY_SEVERITY[notification.priority]} size="sm">
            {notification.priority}
          </GameBadge>
          <GameBadge variant="outlined" severity="info" size="sm">
            {notification.category}
          </GameBadge>
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)', fontFamily: 'monospace' }}
          >
            {new Date(notification.created_at).toLocaleString()}
          </Typography>
        </Box>
      </Box>

      {/* Message */}
      <Box
        sx={{
          p: 2,
          borderRadius: 1.5,
          bgcolor: 'var(--game-surface-dark)',
          border: '1px solid var(--game-border-subtle)',
          mb: 2,
          color: 'var(--game-text-primary)',
          '& p': { m: 0 },
          '& code': {
            bgcolor: 'rgba(0, 0, 0, 0.3)',
            px: 0.5,
            borderRadius: 0.5,
          },
        }}
      >
        <MarkdownRenderer content={displayMessage} source="tool" />
      </Box>

      {/* Context Links */}
      {links.length > 0 && (
        <Box sx={{ mb: 2 }}>
          <Typography
            variant="caption"
            sx={{
              display: 'block',
              mb: 1,
              color: 'var(--game-text-muted)',
              fontWeight: 600,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
            }}
          >
            Quick Actions
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
            {links.map((l) => (
              <GameButton
                key={l.label}
                size="sm"
                variant="secondary"
                onClick={l.onClick}
                endIcon={<LaunchIcon fontSize="small" />}
              >
                {l.label}
              </GameButton>
            ))}
          </Box>
        </Box>
      )}

      {/* Grouped Events */}
      {groupEvents.length > 1 && (
        <Box sx={{ mb: 2 }}>
          <Typography
            variant="caption"
            sx={{
              display: 'block',
              mb: 1,
              color: 'var(--game-text-muted)',
              fontWeight: 600,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
            }}
          >
            Event History ({groupEvents.length} events)
          </Typography>
          <GameCard variant="ghost" size="sm" sx={{ maxHeight: 300, overflow: 'auto' }}>
            {groupEvents
              .slice(-20)
              .reverse()
              .map((ev, idx) => {
                const ctx = ev?.context || {}
                const rowLinks: Array<{ label: string; onClick: () => void }> = []

                const eventActionUrl = ev?.action_url ?? ev?.actionUrl
                if (eventActionUrl) {
                  rowLinks.push({
                    label: 'Open',
                    onClick: () => navigate(transformEcosystemUrl(eventActionUrl, ecosystemSlug)),
                  })
                }
                if (ctx.conversation_id) {
                  rowLinks.push({
                    label: 'Chat',
                    onClick: () =>
                      navigate(buildResourceUrl('conversation', ctx.conversation_id, ecosystemSlug)),
                  })
                }
                if (ctx.task_id) {
                  rowLinks.push({
                    label: 'Task',
                    onClick: () => navigate(buildResourceUrl('task', ctx.task_id, ecosystemSlug)),
                  })
                }

                const hasPrimaryNav = rowLinks.length > 0

                return (
                  <Box
                    key={`event-${idx}`}
                    onClick={() => rowLinks[0]?.onClick()}
                    sx={{
                      px: 1.5,
                      py: 1.25,
                      cursor: hasPrimaryNav ? 'pointer' : 'default',
                      borderBottom:
                        idx < Math.min(groupEvents.length, 20) - 1
                          ? '1px solid var(--game-border-subtle)'
                          : 'none',
                      '&:hover': hasPrimaryNav
                        ? { bgcolor: 'rgba(255, 255, 255, 0.03)' }
                        : undefined,
                    }}
                  >
                    <Box
                      sx={{
                        display: 'flex',
                        justifyContent: 'space-between',
                        gap: 1,
                        mb: 0.5,
                      }}
                    >
                              <Typography
                        variant="body2"
                        sx={{
                          fontWeight: 600,
                          color: 'var(--game-text-primary)',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                                {normalizeNotificationTitle(
                                  ev?.title || notification.title,
                                  resolvedEcosystemLabel
                                )}
                      </Typography>
                      <Typography
                        variant="caption"
                        sx={{
                          color: 'var(--game-text-muted)',
                          whiteSpace: 'nowrap',
                          fontFamily: 'monospace',
                          fontSize: '0.65rem',
                        }}
                      >
                        {ev?.at ? new Date(ev.at).toLocaleString() : ''}
                      </Typography>
                    </Box>
                    {ev?.message && (
                      <Typography
                        variant="caption"
                        sx={{
                          display: 'block',
                          color: 'var(--game-text-secondary)',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                        }}
                      >
                        {normalizeNotificationMessage(ev.message, resolvedEcosystemLabel)}
                      </Typography>
                    )}
                    {rowLinks.length > 0 && (
                      <Box sx={{ mt: 1, display: 'flex', gap: 0.75 }}>
                        {rowLinks.map((l) => (
                          <GameButton
                            key={l.label}
                            size="sm"
                            variant="ghost"
                            onClick={(e) => {
                              e?.stopPropagation()
                              l.onClick()
                            }}
                          >
                            {l.label}
                          </GameButton>
                        ))}
                      </Box>
                    )}
                  </Box>
                )
              })}
          </GameCard>
          {data?._group_events_truncated && (
            <Typography
              variant="caption"
              sx={{ display: 'block', mt: 1, color: 'var(--game-text-muted)' }}
            >
              Showing the most recent events
            </Typography>
          )}
        </Box>
      )}

      {/* Technical Details (collapsible/debug) */}
      <Box>
        <Typography
          variant="caption"
          sx={{
            display: 'block',
            mb: 1,
            color: 'var(--game-text-muted)',
            fontWeight: 600,
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
          }}
        >
          Technical Details
        </Typography>
        <Box
          component="pre"
          sx={{
            m: 0,
            p: 1.5,
            borderRadius: 1,
            bgcolor: 'var(--game-surface-dark)',
            border: '1px solid var(--game-border-subtle)',
            color: 'var(--game-text-secondary)',
            fontSize: '0.7rem',
            fontFamily: 'monospace',
            overflow: 'auto',
            maxHeight: 200,
            '&::-webkit-scrollbar': {
              width: 6,
              height: 6,
            },
            '&::-webkit-scrollbar-thumb': {
              bgcolor: 'var(--game-border-medium)',
              borderRadius: 3,
            },
          }}
        >
          {JSON.stringify(
            {
              id: notification.id,
              type: notification.type,
              user_id: notification.user_id,
              agent_id: notification.agent_id,
              is_read: notification.is_read,
              data: notification.data,
            },
            null,
            2
          )}
        </Box>
      </Box>
    </GamePanel>
  )
}

export default NotificationDetailsPanel
