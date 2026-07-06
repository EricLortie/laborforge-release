import React, { useMemo, useState } from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import ConversationIcon from '@mui/icons-material/Chat'
import ContentIcon from '@mui/icons-material/Description'
import CollaborationIcon from '@mui/icons-material/People'
import SystemIcon from '@mui/icons-material/Settings'
import AgentIcon from '@mui/icons-material/SmartToy'
import TaskIcon from '@mui/icons-material/Warning'
import DegradationIcon from '@mui/icons-material/WarningAmber'
import { Box, CircularProgress, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { buildUrlFromReference, transformEcosystemUrl, type ResourceReference } from '../../utils/resourceUrls'
import MarkdownRenderer from '../chat/MarkdownRenderer'
import { useEcosystem } from '../EcosystemProvider'
import { GameBadge, GameButton } from '../game'
import {
  normalizeNotificationMessage,
  normalizeNotificationTitle,
  resolveNotificationEcosystemLabel,
} from './notificationDisplay'
import { useToast } from '../ToastContext'

/**
 * NotificationItem Component
 *
 * Game-themed notification display with:
 * - Category icons and priority colors
 * - Colored left accent border
 * - Title + message + timestamp
 * - Action buttons for approve/deny workflows
 * - Resource reference chips
 */

interface NotificationItemProps {
  notification: {
    id: number
    group_count?: number
    type: string
    category: string
    priority: string
    title: string
    message: string
    data: any
    resource_refs?: Record<string, ResourceReference>
    action_url?: string
    action_buttons?: Array<{ label: string; action: string; value?: string; style?: string }>
    is_read: boolean
    created_at: string
  }
  onClick?: () => void
  compact?: boolean
  selected?: boolean
}

const CATEGORY_ICONS: Record<string, React.ReactElement> = {
  task: <TaskIcon fontSize="small" />,
  agent: <AgentIcon fontSize="small" />,
  workflow: <WorkflowIcon fontSize="small" />,
  conversation: <ConversationIcon fontSize="small" />,
  content: <ContentIcon fontSize="small" />,
  system: <SystemIcon fontSize="small" />,
  collaboration: <CollaborationIcon fontSize="small" />,
  degradation: <DegradationIcon fontSize="small" />,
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

export const NotificationItem: React.FC<NotificationItemProps> = ({
  notification,
  onClick,
  compact = false,
  selected = false,
}) => {
  const navigate = useNavigate()
  const { id: ecosystemId, slug: ecosystemSlug, name: ecosystemName } = useEcosystem()
  const { showToast } = useToast()
  const [processingAction, setProcessingAction] = useState<string | null>(null)

  const categoryIcon = CATEGORY_ICONS[notification.category] || CATEGORY_ICONS.system
  const priorityColor = PRIORITY_COLORS[notification.priority] || PRIORITY_COLORS.normal

  const resolvedEcosystemLabel = useMemo(
    () =>
      resolveNotificationEcosystemLabel(notification, {
        id: ecosystemId,
        name: ecosystemName,
      }),
    [notification, ecosystemId, ecosystemName]
  )

  const displayTitle = useMemo(() => {
    return normalizeNotificationTitle(notification.title, resolvedEcosystemLabel)
  }, [notification.title, resolvedEcosystemLabel])

  const displayMessage = useMemo(() => {
    return normalizeNotificationMessage(notification.message, resolvedEcosystemLabel)
  }, [notification.message, resolvedEcosystemLabel])

  const relatedRefs = useMemo(() => {
    const refs: Record<string, ResourceReference> =
      (notification as any)?.resource_refs ||
      (notification?.data?.resource_refs as Record<string, ResourceReference> | undefined) ||
      {}

    const order = ['agent', 'requesting_agent', 'conversation', 'task', 'workflow', 'content', 'memory']

    const labelByKey: Record<string, string> = {
      agent: 'Agent',
      requesting_agent: 'Agent',
      conversation: 'Chat',
      task: 'Task',
      workflow: 'Workflow',
      content: 'Content',
      memory: 'Memory',
    }

    return order
      .map((k) => ({ key: k, ref: refs[k] }))
      .filter((x) => Boolean(x.ref && x.ref.displayName))
      .map((x) => ({
        key: x.key,
        label: `${labelByKey[x.key] || 'Related'}: ${x.ref!.displayName}`,
        ref: x.ref!,
      }))
  }, [notification])

  const handleClick = () => {
    onClick?.()
  }

  const handleActionClick = async (
    e: React.MouseEvent,
    button: { label: string; action: string; value?: string; style?: string }
  ) => {
    e.stopPropagation()

    if (button.action === 'approve' || button.action === 'deny') {
      await handleApprovalAction(button.action, button.value || '')
      return
    }

    if (button.action === 'agent_review') {
      console.log('Agent review action - this notification is intended for an agent reviewer')
      return
    }

    if (notification.action_url) {
      // Transform URL in case backend sent ecosystem ID instead of slug
      const url = ecosystemSlug
        ? transformEcosystemUrl(notification.action_url, ecosystemSlug, ecosystemId)
        : notification.action_url
      navigate(url)
    }
  }

  const handleApprovalAction = async (action: 'approve' | 'deny', threadId: string) => {
    const conversationId = notification.data?.conversation_id
    const workflowRequestId = notification.data?.request_id || notification.data?.workflow_request_id
    const notificationId = notification.id

    if (!conversationId && !workflowRequestId) {
      console.error('Missing approval execution context for approval action')
      return
    }

    try {
      setProcessingAction(action)

      if (conversationId) {
        await api.post(`/api/conversations/${conversationId}/resume`, null, {
          params: {
            action: action,
            thread_id: threadId,
            notification_id: notificationId,
            ecosystem_id: ecosystemId,
          },
        })
      } else if (workflowRequestId) {
        await api.post(`/api/workflows/approval-requests/${workflowRequestId}/decision`, {
          action,
        }, {
          params: { ecosystem_id: ecosystemId },
        })
      }

      showToast(`Tool execution ${action}d successfully`, 'success')

      try {
        await api.post(`/api/notifications/${notificationId}/read`, null, {
          params: { ecosystem_id: ecosystemId },
        })
      } catch (readError) {
        console.warn('Failed to mark notification as read:', readError)
      }

      if (notification.data?.action_url) {
        navigate(notification.data.action_url)
      }
    } catch (error: any) {
      console.error(`Failed to ${action} tool execution:`, error)
      const errorMessage =
        error.response?.data?.detail || error.message || `Failed to ${action} tool execution`
      showToast(errorMessage, 'error')
    } finally {
      setProcessingAction(null)
    }
  }

  const formatTimestamp = (timestamp: string) => {
    const date = new Date(timestamp)
    const now = new Date()
    const diffMs = now.getTime() - date.getTime()
    const diffMins = Math.floor(diffMs / 60000)
    const diffHours = Math.floor(diffMs / 3600000)
    const diffDays = Math.floor(diffMs / 86400000)

    if (diffMins < 1) return 'Just now'
    if (diffMins < 60) return `${diffMins}m ago`
    if (diffHours < 24) return `${diffHours}h ago`
    if (diffDays < 7) return `${diffDays}d ago`
    return date.toLocaleDateString()
  }

  return (
    <Box
      onClick={handleClick}
      sx={{
        position: 'relative',
        p: compact ? 1.5 : 2,
        cursor: onClick ? 'pointer' : 'default',
        borderLeft: `3px solid ${priorityColor}`,
        bgcolor: notification.is_read ? 'transparent' : 'rgba(0, 240, 255, 0.03)',
        borderRadius: 1,
        transition: 'all 0.2s ease',
        '&:hover': onClick
          ? {
              bgcolor: 'rgba(255, 255, 255, 0.03)',
            }
          : {},
      }}
    >
      {/* Icon + Title + Timestamp Row */}
      <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1.5 }}>
        {/* Category Icon */}
        <Box
          sx={{
            color: priorityColor,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: 32,
            height: 32,
            borderRadius: 1,
            bgcolor: `${priorityColor}15`,
            flexShrink: 0,
            mt: 0.25,
          }}
        >
          {categoryIcon}
        </Box>

        {/* Content */}
        <Box sx={{ flex: 1, minWidth: 0 }}>
          {/* Title + Timestamp */}
          <Box
            sx={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'flex-start',
              gap: 1,
              mb: 0.5,
            }}
          >
            <Typography
              variant="subtitle2"
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontWeight: notification.is_read ? 500 : 700,
                color: 'var(--game-text-primary)',
                lineHeight: 1.3,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                display: '-webkit-box',
                WebkitLineClamp: 2,
                WebkitBoxOrient: 'vertical',
              }}
            >
              {displayTitle}
            </Typography>

            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-muted)',
                whiteSpace: 'nowrap',
                fontSize: '0.7rem',
                fontFamily: 'monospace',
              }}
            >
              {formatTimestamp(notification.created_at)}
            </Typography>
          </Box>

          {/* Group count badge */}
          {Boolean(notification.group_count && notification.group_count > 1) && (
            <Box sx={{ mb: 0.75 }}>
              <GameBadge variant="outlined" severity="info" size="sm">
                {notification.group_count} events
              </GameBadge>
            </Box>
          )}

          {/* Message preview */}
          <Box
            sx={{
              color: 'var(--game-text-secondary)',
              fontSize: compact ? '0.8rem' : '0.85rem',
              lineHeight: 1.5,
              position: 'relative',
              maxHeight: compact ? 48 : 72,
              overflow: 'hidden',
              '& p': { m: 0 },
              '& code': {
                bgcolor: 'var(--game-surface-dark)',
                px: 0.5,
                borderRadius: 0.5,
                fontSize: '0.8em',
              },
            }}
          >
            <MarkdownRenderer content={displayMessage} source="tool" />
            {/* Fade overlay */}
            <Box
              sx={{
                pointerEvents: 'none',
                position: 'absolute',
                left: 0,
                right: 0,
                bottom: 0,
                height: 20,
                background:
                  'linear-gradient(to bottom, transparent 0%, var(--game-surface-medium, #1a1a2e) 100%)',
              }}
            />
          </Box>

          {/* Resource reference chips */}
          {!compact && relatedRefs.length > 0 && ecosystemSlug && (
            <Box sx={{ mt: 1.5, display: 'flex', gap: 0.75, flexWrap: 'wrap' }}>
              {relatedRefs.slice(0, 4).map((x) => (
                <Box
                  key={x.key}
                  onClick={(e) => {
                    e.stopPropagation()
                    navigate(buildUrlFromReference(x.ref, ecosystemSlug))
                  }}
                  sx={{
                    cursor: 'pointer',
                    '&:hover .game-badge': {
                      borderColor: 'var(--game-primary)',
                      color: 'var(--game-primary)',
                    },
                  }}
                >
                  <GameBadge variant="outlined" severity="info" size="sm">
                    {x.label}
                  </GameBadge>
                </Box>
              ))}
            </Box>
          )}

          {/* Action Buttons */}
          {notification.action_buttons && notification.action_buttons.length > 0 && (
            <Box sx={{ mt: 1.5, display: 'flex', gap: 1, flexWrap: 'wrap' }}>
              {notification.action_buttons.map((button, idx) => {
                const isProcessing = processingAction === button.action
                const variant =
                  button.style === 'primary'
                    ? 'primary'
                    : button.style === 'danger'
                      ? 'danger'
                      : 'secondary'

                return (
                  <GameButton
                    key={idx}
                    size="sm"
                    variant={variant}
                    disabled={processingAction !== null}
                    onClick={(e) => handleActionClick(e, button)}
                    startIcon={isProcessing ? <CircularProgress size={12} /> : undefined}
                  >
                    {button.label}
                  </GameButton>
                )
              })}
            </Box>
          )}
        </Box>
      </Box>

      {/* Unread Indicator */}
      {!notification.is_read && (
        <Box
          sx={{
            position: 'absolute',
            top: 8,
            right: 8,
            width: 8,
            height: 8,
            borderRadius: '50%',
            bgcolor: priorityColor,
            boxShadow: `0 0 8px ${priorityColor}`,
          }}
        />
      )}
    </Box>
  )
}

export default NotificationItem
