import React, { useEffect, useMemo, useState } from 'react'
import ReadIcon from '@mui/icons-material/CheckCircle'
import FilterIcon from '@mui/icons-material/FilterList'
import ExpandIcon from '@mui/icons-material/KeyboardArrowDown'
import CollapseIcon from '@mui/icons-material/KeyboardArrowUp'
import NotificationsIcon from '@mui/icons-material/Notifications'
import UnreadIcon from '@mui/icons-material/RadioButtonUnchecked'
import SettingsIcon from '@mui/icons-material/Settings'
import { Box, Collapse, IconButton, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import {
  GameAlert,
  GameBadge,
  GameButton,
  GameCard,
  GamePanel,
  GameTabs,
  GameTooltip
} from '../components/game'
import { NotificationDetailsPanel } from '../components/notifications/NotificationDetailsPanel'
import { NotificationItem } from '../components/notifications/NotificationItem'
import {
  normalizeNotificationMessage,
  normalizeNotificationTitle,
  resolveNotificationEcosystemLabel,
} from '../components/notifications/notificationDisplay'
import { useNotifications } from '../contexts/NotificationsContext'
import { buildResourceUrl, transformEcosystemUrl } from '../utils/resourceUrls'

/**
 * NotificationsPage
 *
 * Game-themed notification management center with:
 * - Real-time WebSocket updates
 * - Category and status filtering
 * - Grouped notifications with expandable event history
 * - Responsive layout with detail panel
 */

interface Notification {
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
  resource_refs?: Record<string, any>
  action_url?: string
  action_buttons?: Array<{ label: string; action: string; value?: string; style?: string }>
  is_read: boolean
  read_at?: string | null
  created_at: string
  updated_at?: string | null
  group_key?: string | null
  group_count?: number
}

const CATEGORY_TABS = [
  { value: 'all', label: 'All' },
  { value: 'system', label: 'System' },
  { value: 'agent', label: 'Agent' },
  { value: 'task', label: 'Task' },
  { value: 'workflow', label: 'Workflow' },
  { value: 'conversation', label: 'Chat' },
  { value: 'content', label: 'Content' },
]

const STATUS_TABS = [
  { value: 'all', label: 'All' },
  { value: 'unread', label: 'Unread' },
  { value: 'read', label: 'Read' },
]

export default function NotificationsPage() {
  const navigate = useNavigate()
  const { id: ecosystemId, slug, name: ecosystemName } = useEcosystem()
  const { unreadCount: unreadCountFromContext, eventTick } = useNotifications()

  const [notifications, setNotifications] = useState<Notification[]>([])
  const [loading, setLoading] = useState(true)
  const [unreadCount, setUnreadCount] = useState(0)
  const [selectedNotification, setSelectedNotification] = useState<Notification | null>(null)
  const [expandedGroupKeys, setExpandedGroupKeys] = useState<Set<string>>(new Set())

  // Filters
  const [categoryFilter, setCategoryFilter] = useState('all')
  const [statusFilter, setStatusFilter] = useState('all')

  // Pagination
  const [page, setPage] = useState(1)
  const [hasMore, setHasMore] = useState(true)
  const perPage = 30

  const fetchNotifications = async (reset = false) => {
    if (!ecosystemId) return

    try {
      setLoading(true)
      const currentPage = reset ? 1 : page

      const response = await api.get('/api/notifications', {
        params: {
          ecosystem_id: ecosystemId,
          limit: perPage,
          offset: (currentPage - 1) * perPage,
          unread_only: statusFilter === 'unread',
          category: categoryFilter !== 'all' ? categoryFilter : undefined,
        },
      })

      const newNotifications = response.data
      if (reset) {
        setNotifications(newNotifications)
        setPage(1)
      } else {
        setNotifications((prev) => [...prev, ...newNotifications])
      }

      setHasMore(newNotifications.length === perPage)
      setUnreadCount(unreadCountFromContext)
    } catch (error) {
      console.error('Failed to fetch notifications:', error)
    } finally {
      setLoading(false)
    }
  }

  // Real-time updates
  useEffect(() => {
    if (!ecosystemId) return
    // Only auto-refresh on default view to avoid disrupting filtered views
    if (page === 1 && categoryFilter === 'all' && statusFilter === 'all') {
      fetchNotifications(true)
    } else {
      setUnreadCount(unreadCountFromContext)
    }
  }, [eventTick])

  // Fetch on filter change
  useEffect(() => {
    fetchNotifications(true)
  }, [ecosystemId, categoryFilter, statusFilter])

  const markAsRead = async (notificationId: number) => {
    try {
      await api.post(`/api/notifications/${notificationId}/read`, null, {
        params: { ecosystem_id: ecosystemId },
      })

      setNotifications((prev) =>
        prev.map((n) => (n.id === notificationId ? { ...n, is_read: true } : n))
      )
      setUnreadCount((prev) => Math.max(0, prev - 1))
    } catch (error) {
      console.error('Failed to mark notification as read:', error)
    }
  }

  const handleSelectNotification = async (notification: Notification) => {
    setSelectedNotification(notification)
    if (!notification.is_read) {
      await markAsRead(notification.id)
    }
  }

  const markAllAsRead = async () => {
    try {
      await api.post('/api/notifications/read-all', null, {
        params: { ecosystem_id: ecosystemId },
      })

      setNotifications((prev) => prev.map((n) => ({ ...n, is_read: true })))
      setUnreadCount(0)
    } catch (error) {
      console.error('Failed to mark all as read:', error)
    }
  }

  const toggleGroupExpanded = (key: string) => {
    setExpandedGroupKeys((prev) => {
      const next = new Set(prev)
      if (next.has(key)) {
        next.delete(key)
      } else {
        next.add(key)
      }
      return next
    })
  }

  const navigateToGroupEvent = async (latest: Notification, ev: any) => {
    if (!latest.is_read) {
      await markAsRead(latest.id)
    }

    const actionUrl = ev?.action_url ?? ev?.actionUrl
    if (actionUrl && slug) {
      navigate(transformEcosystemUrl(actionUrl, slug, ecosystemId))
      return
    }

    const ctx = ev?.context || {}
    if (ctx.conversation_id && slug) {
      navigate(buildResourceUrl('conversation', ctx.conversation_id, slug))
      return
    }
    if (ctx.task_id && slug) {
      navigate(buildResourceUrl('task', ctx.task_id, slug))
      return
    }
    if (ctx.workflow_id && slug) {
      navigate(buildResourceUrl('workflow', ctx.workflow_id, slug))
      return
    }

    await handleSelectNotification(latest)
  }

  // Group notifications by group_key
  const groupedNotifications = useMemo(() => {
    const groups = new Map<string, Notification[]>()
    for (const n of notifications) {
      const key = n.group_key || `__id__:${n.id}`
      if (!groups.has(key)) groups.set(key, [])
      groups.get(key)!.push(n)
    }

    return Array.from(groups.entries())
      .map(([key, list]) => {
        const latest = list.reduce((acc, cur) => {
          const curTs = new Date(cur.updated_at || cur.created_at).getTime()
          const accTs = new Date(acc.updated_at || acc.created_at).getTime()
          return curTs > accTs ? cur : acc
        }, list[0])
        return { key, latest, list }
      })
      .sort((a, b) => {
        const aTs = new Date(a.latest.updated_at || a.latest.created_at).getTime()
        const bTs = new Date(b.latest.updated_at || b.latest.created_at).getTime()
        return bTs - aTs
      })
  }, [notifications])

  const loadMore = () => {
    if (!loading && hasMore) {
      setPage((p) => p + 1)
      fetchNotifications(false)
    }
  }

  return (
    <Box sx={{ p: 3 }}>
      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'flex-start',
          justifyContent: 'space-between',
          gap: 2,
          mb: 3,
          flexWrap: 'wrap',
        }}
      >
        <Box>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 0.5 }}>
            <NotificationsIcon sx={{ color: 'var(--game-primary)', fontSize: 28 }} />
            <Typography
              variant="h4"
              sx={{
                fontFamily: 'var(--game-font-heading)',
                fontWeight: 700,
                color: 'var(--game-text-primary)',
              }}
            >
              Notifications
            </Typography>
            {unreadCount > 0 && (
              <GameBadge variant="filled" severity="warning" size="sm">
                {unreadCount} unread
              </GameBadge>
            )}
          </Box>
          <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
            Stay updated on ecosystem activity, agent events, and system alerts
          </Typography>
        </Box>

        <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center' }}>
          {unreadCount > 0 && (
            <GameButton variant="secondary" size="sm" startIcon={<ReadIcon />} onClick={markAllAsRead}>
              Mark all read
            </GameButton>
          )}
          <GameTooltip title="Notification Settings">
            <IconButton
              onClick={() => navigate(`/ecosystem/${slug}/settings/notifications`)}
              sx={{
                color: 'var(--game-text-secondary)',
                '&:hover': { color: 'var(--game-primary)' },
              }}
            >
              <SettingsIcon />
            </IconButton>
          </GameTooltip>
        </Box>
      </Box>

      {/* Filters */}
      <GameCard variant="ghost" size="sm" sx={{ mb: 3, p: 2 }}>
        <Box
          sx={{
            display: 'flex',
            flexDirection: { xs: 'column', md: 'row' },
            gap: 3,
            alignItems: { md: 'center' },
          }}
        >
          <Box sx={{ flex: 1 }}>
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
              Category
            </Typography>
            <GameTabs
              tabs={CATEGORY_TABS}
              value={categoryFilter}
              onChange={setCategoryFilter}
              size="sm"
              variant="pills"
            />
          </Box>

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
              Status
            </Typography>
            <GameTabs
              tabs={STATUS_TABS}
              value={statusFilter}
              onChange={setStatusFilter}
              size="sm"
              variant="pills"
            />
          </Box>
        </Box>
      </GameCard>

      {/* Main Content */}
      <Box
        sx={{
          display: 'grid',
          gridTemplateColumns: { xs: '1fr', lg: '1fr 400px' },
          gap: 3,
          alignItems: 'start',
        }}
      >
        {/* Notification List */}
        <GamePanel
          title="Activity Feed"
          subtitle={
            groupedNotifications.length > 0
              ? `${groupedNotifications.length} notification${groupedNotifications.length !== 1 ? 's' : ''}`
              : undefined
          }
          variant="default"
          glowColor="var(--game-primary)"
        >
          {loading && notifications.length === 0 ? (
            <Box sx={{ py: 6, textAlign: 'center' }}>
              <Typography sx={{ color: 'var(--game-text-muted)' }}>Loading...</Typography>
            </Box>
          ) : groupedNotifications.length === 0 ? (
            <Box sx={{ py: 6, textAlign: 'center' }}>
              <GameAlert severity="info" variant="outlined">
                {categoryFilter !== 'all' || statusFilter !== 'all'
                  ? 'No notifications match your filters'
                  : "You're all caught up!"}
              </GameAlert>
            </Box>
          ) : (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5 }}>
              {groupedNotifications.map(({ key, latest }) => {
                const groupEvents = Array.isArray(latest.data?._group_events)
                  ? latest.data._group_events
                  : []
                const resolvedEcosystemLabel = resolveNotificationEcosystemLabel(latest, {
                  id: ecosystemId,
                  name: ecosystemName || undefined,
                })
                const hasExpandableEvents =
                  Boolean(latest.group_key) &&
                  Boolean(latest.group_count && latest.group_count > 1) &&
                  groupEvents.length > 1

                const isExpanded = expandedGroupKeys.has(key)
                const isSelected = selectedNotification?.id === latest.id

                return (
                  <Box
                    key={key}
                    sx={{
                      borderRadius: 2,
                      border: isSelected
                        ? '1px solid var(--game-primary)'
                        : '1px solid transparent',
                      bgcolor: isSelected ? 'rgba(0, 240, 255, 0.05)' : 'transparent',
                      transition: 'all 0.2s ease',
                    }}
                  >
                    <NotificationItem
                      notification={latest as any}
                      onClick={() => handleSelectNotification(latest)}
                      selected={isSelected}
                    />

                    {/* Expand/Collapse for grouped events */}
                    {hasExpandableEvents && (
                      <Box
                        sx={{
                          px: 2,
                          pb: 1,
                          display: 'flex',
                          justifyContent: 'flex-end',
                        }}
                      >
                        <GameButton
                          variant="ghost"
                          size="sm"
                          endIcon={isExpanded ? <CollapseIcon /> : <ExpandIcon />}
                          onClick={(e) => {
                            e?.stopPropagation()
                            toggleGroupExpanded(key)
                          }}
                        >
                          {isExpanded ? 'Hide' : `Show ${groupEvents.length} events`}
                        </GameButton>
                      </Box>
                    )}

                    {/* Expanded event history */}
                    <Collapse in={isExpanded && hasExpandableEvents}>
                      <Box
                        sx={{
                          mx: 2,
                          mb: 2,
                          p: 1.5,
                          borderRadius: 1.5,
                          bgcolor: 'var(--game-surface-dark)',
                          border: '1px solid var(--game-border-subtle)',
                        }}
                      >
                        <Typography
                          variant="caption"
                          sx={{
                            display: 'block',
                            mb: 1,
                            color: 'var(--game-text-muted)',
                            fontWeight: 600,
                            textTransform: 'uppercase',
                          }}
                        >
                          Event History
                        </Typography>
                        {groupEvents
                          .slice(-10)
                          .reverse()
                          .map((ev: any, idx: number) => (
                            <Box
                              key={`${key}-ev-${idx}`}
                              onClick={(e) => {
                                e.stopPropagation()
                                navigateToGroupEvent(latest, ev)
                              }}
                              sx={{
                                px: 1.5,
                                py: 1,
                                borderRadius: 1,
                                cursor: 'pointer',
                                borderBottom:
                                  idx < Math.min(groupEvents.length, 10) - 1
                                    ? '1px solid var(--game-border-subtle)'
                                    : 'none',
                                '&:hover': {
                                  bgcolor: 'rgba(255, 255, 255, 0.03)',
                                },
                              }}
                            >
                              <Box
                                sx={{
                                  display: 'flex',
                                  justifyContent: 'space-between',
                                  gap: 1,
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
                                    ev?.title || latest.title,
                                    resolvedEcosystemLabel
                                  )}
                                </Typography>
                                <Typography
                                  variant="caption"
                                  sx={{ color: 'var(--game-text-muted)', whiteSpace: 'nowrap' }}
                                >
                                  {ev?.at ? new Date(ev.at).toLocaleString() : ''}
                                </Typography>
                              </Box>
                              {ev?.message && (
                                <Typography
                                  variant="caption"
                                  sx={{
                                    display: 'block',
                                    mt: 0.25,
                                    color: 'var(--game-text-secondary)',
                                    overflow: 'hidden',
                                    textOverflow: 'ellipsis',
                                    whiteSpace: 'nowrap',
                                  }}
                                >
                                  {normalizeNotificationMessage(ev.message, resolvedEcosystemLabel)}
                                </Typography>
                              )}
                            </Box>
                          ))}
                      </Box>
                    </Collapse>
                  </Box>
                )
              })}

              {/* Load More */}
              {hasMore && (
                <Box sx={{ textAlign: 'center', py: 2 }}>
                  <GameButton
                    variant="ghost"
                    size="sm"
                    onClick={loadMore}
                    loading={loading}
                  >
                    Load more
                  </GameButton>
                </Box>
              )}
            </Box>
          )}
        </GamePanel>

        {/* Details Panel (desktop) */}
        <Box sx={{ display: { xs: 'none', lg: 'block' }, position: 'sticky', top: 24 }}>
          {selectedNotification ? (
            <NotificationDetailsPanel
              notification={selectedNotification}
              ecosystemSlug={slug || 'admin'}
              ecosystemName={ecosystemName || undefined}
              ecosystemId={ecosystemId}
              onClose={() => setSelectedNotification(null)}
            />
          ) : (
            <GameCard variant="outlined" size="md" sx={{ p: 4, textAlign: 'center' }}>
              <NotificationsIcon
                sx={{ fontSize: 48, color: 'var(--game-text-muted)', mb: 2, opacity: 0.5 }}
              />
              <Typography
                variant="h6"
                sx={{
                  fontFamily: 'var(--game-font-heading)',
                  color: 'var(--game-text-secondary)',
                  mb: 0.5,
                }}
              >
                No notification selected
              </Typography>
              <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
                Click a notification to view details
              </Typography>
            </GameCard>
          )}
        </Box>
      </Box>

      {/* Mobile Details Modal - handled via detail panel's mobile mode */}
    </Box>
  )
}
