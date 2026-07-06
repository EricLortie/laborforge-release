import React, { useMemo, useState } from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import ConversationIcon from '@mui/icons-material/Chat'
import ContentIcon from '@mui/icons-material/Description'
import DoneAllIcon from '@mui/icons-material/DoneAll'
import FeedbackIcon from '@mui/icons-material/FeedbackOutlined'
import FilterIcon from '@mui/icons-material/FilterList'
import DecisionIcon from '@mui/icons-material/GavelOutlined'
import InboxIcon from '@mui/icons-material/Inbox'
import CollapseIcon from '@mui/icons-material/KeyboardArrowDown'
import ExpandIcon from '@mui/icons-material/KeyboardArrowRight'
import NotificationsIcon from '@mui/icons-material/Notifications'
import CollaborationIcon from '@mui/icons-material/People'
import SystemIcon from '@mui/icons-material/Settings'
import AgentIcon from '@mui/icons-material/SmartToy'
import TaskIcon from '@mui/icons-material/Warning'
import {
  Badge,
  Box,
  Button,
  CircularProgress,
  Collapse,
  Divider,
  IconButton,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  MenuItem,
  Stack,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import {
  CrossEcosystemGroup,
  CrossEcosystemNotificationItem,
  NotificationPreset,
  useCrossEcosystemNotifications,
} from '../../hooks/useCrossEcosystemNotifications'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { transformEcosystemUrl } from '../../utils/resourceUrls'
import { GameChip, GameMenu, GameTooltip } from '../game'

/**
 * EcosystemGroupedNotifications
 *
 * "All my ecosystems" mode for the sidebar notifications panel. Groups
 * notifications by ecosystem, lets the user filter by preset (Required
 * Decisions / Reported Feedback), status (unread only), category, and
 * recency. Each group is collapsible; counts stay visible on the header.
 *
 * Design intent: keep users updated on cross-ecosystem reported feedback
 * and required decisions without forcing them to visit each ecosystem in
 * turn. The single-ecosystem panel still exists and is the default; this
 * component renders inside the same sidebar when the user flips the
 * "All ecosystems" toggle.
 */

const CATEGORY_ICONS: Record<string, React.ReactElement> = {
  task: <TaskIcon fontSize="small" />,
  agent: <AgentIcon fontSize="small" />,
  workflow: <WorkflowIcon fontSize="small" />,
  conversation: <ConversationIcon fontSize="small" />,
  content: <ContentIcon fontSize="small" />,
  system: <SystemIcon fontSize="small" />,
  collaboration: <CollaborationIcon fontSize="small" />,
}

function formatTimeAgo(dateString: string): string {
  const date = new Date(dateString)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMins / 60)
  const diffDays = Math.floor(diffHours / 24)
  if (diffMins < 1) return 'Just now'
  if (diffMins < 60) return `${diffMins}m`
  if (diffHours < 24) return `${diffHours}h`
  if (diffDays < 7) return `${diffDays}d`
  return date.toLocaleDateString()
}

const SINCE_OPTIONS: Array<{ value: number | null; label: string }> = [
  { value: null, label: 'Any time' },
  { value: 1, label: 'Last hour' },
  { value: 24, label: 'Last 24h' },
  { value: 24 * 3, label: 'Last 3 days' },
  { value: 24 * 7, label: 'Last 7 days' },
]

const PRESET_META: Record<NotificationPreset, { label: string; icon: React.ReactElement; tooltip: string }> = {
  'required-decisions': {
    label: 'Decisions',
    icon: <DecisionIcon fontSize="small" />,
    tooltip: 'Approval requests, high/critical priority items, escalations',
  },
  'reported-feedback': {
    label: 'Feedback',
    icon: <FeedbackIcon fontSize="small" />,
    tooltip: 'Feedback reports, bug reports, content and system events',
  },
}

export interface EcosystemGroupedNotificationsProps {
  onCloseSidebar?: () => void
  onUnreadCountChanged?: () => void
}

export function EcosystemGroupedNotifications({
  onCloseSidebar,
  onUnreadCountChanged,
}: EcosystemGroupedNotificationsProps) {
  const theme = useTheme()
  const navigate = useNavigate()

  // Filter state
  const [unreadOnly, setUnreadOnly] = useState<boolean>(true)
  const [preset, setPreset] = useState<NotificationPreset | null>(null)
  const [category, setCategory] = useState<string | null>(null)
  const [sinceHours, setSinceHours] = useState<number | null>(null)
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null)
  const [collapsedGroups, setCollapsedGroups] = useState<Record<number, boolean>>({})

  const { data, isLoading, refetch, isFetching } = useCrossEcosystemNotifications({
    unread_only: unreadOnly,
    preset: preset || undefined,
    category: category || undefined,
    since_hours: sinceHours || undefined,
    per_ecosystem_limit: 15,
  })

  const groups = useMemo(() => data?.groups || [], [data?.groups])
  const totalUnread = data?.total_unread ?? 0
  const totalItems = data?.total_items ?? 0
  const hasActiveFilters = unreadOnly || preset !== null || category !== null || sinceHours !== null

  const handleResetFilters = () => {
    setUnreadOnly(false)
    setPreset(null)
    setCategory(null)
    setSinceHours(null)
  }

  const handleToggleGroup = (ecosystemId: number) => {
    setCollapsedGroups(prev => ({ ...prev, [ecosystemId]: !prev[ecosystemId] }))
  }

  const markAsRead = async (item: CrossEcosystemNotificationItem) => {
    try {
      await api.post(`/api/notifications/${item.id}/read`, null, {
        params: { ecosystem_id: item.ecosystem_id },
      })
      onUnreadCountChanged?.()
      void refetch()
    } catch (err) {
      console.error('Failed to mark cross-ecosystem notification as read:', err)
    }
  }

  const resolveClickTarget = (
    item: CrossEcosystemNotificationItem,
    ecosystemSlug: string,
  ): string | null => {
    if (item.action_url) {
      return transformEcosystemUrl(item.action_url, ecosystemSlug, item.ecosystem_id)
    }
    const convId = item.data?.conversation_id
    if (convId) return `/ecosystem/${ecosystemSlug}/conversation/${convId}`
    // Fall back to the ecosystem's notifications page — the user can drill in from there.
    return `/ecosystem/${ecosystemSlug}/notifications`
  }

  const handleItemClick = (item: CrossEcosystemNotificationItem, group: CrossEcosystemGroup) => {
    if (!item.is_read) void markAsRead(item)
    const target = resolveClickTarget(item, group.ecosystem_slug)
    if (target) {
      navigateWithIntent(navigate, target)
      onCloseSidebar?.()
    }
  }

  const renderFilterChips = () => (
    <Stack direction="row" spacing={0.75} sx={{ flexWrap: 'wrap', gap: 0.75 }}>
      <GameChip
        size="small"
        label="Unread"
        color={unreadOnly ? 'primary' : 'default'}
        variant={unreadOnly ? 'filled' : 'outlined'}
        onClick={() => setUnreadOnly(v => !v)}
      />
      {(['required-decisions', 'reported-feedback'] as NotificationPreset[]).map(key => {
        const meta = PRESET_META[key]
        const active = preset === key
        return (
          <GameTooltip key={key} title={meta.tooltip} arrow>
            <GameChip
              size="small"
              icon={meta.icon as React.ReactElement}
              label={meta.label}
              color={active ? 'warning' : 'default'}
              variant={active ? 'filled' : 'outlined'}
              onClick={() => setPreset(active ? null : key)}
            />
          </GameTooltip>
        )
      })}
      <GameChip
        size="small"
        icon={<FilterIcon fontSize="small" />}
        label={
          sinceHours
            ? SINCE_OPTIONS.find(o => o.value === sinceHours)?.label || 'Time'
            : category
              ? `Category: ${category}`
              : 'More filters'
        }
        variant="outlined"
        onClick={(e) => setMenuAnchor(e.currentTarget)}
      />
      {hasActiveFilters && (
        <GameChip size="small" label="Clear" variant="outlined" onClick={handleResetFilters} />
      )}
    </Stack>
  )

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Summary bar */}
      <Box sx={{ px: 2, py: 1.5, borderBottom: 1, borderColor: 'divider' }}>
        <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
          <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 600, letterSpacing: '0.04em', textTransform: 'uppercase' }}>
            Across {data?.ecosystem_count ?? 0} ecosystem{data?.ecosystem_count === 1 ? '' : 's'}
          </Typography>
          <Box sx={{ flex: 1 }} />
          {totalUnread > 0 && (
            <Box
              sx={{
                bgcolor: 'var(--game-warning, #FFD700)',
                color: '#000',
                borderRadius: '10px',
                px: 1,
                py: 0.25,
                fontSize: '0.72rem',
                fontWeight: 700,
              }}
            >
              {totalUnread} unread
            </Box>
          )}
          {isFetching && <CircularProgress size={14} thickness={6} />}
        </Stack>
        {renderFilterChips()}
      </Box>

      {/* More-filters menu */}
      <GameMenu anchorEl={menuAnchor} open={Boolean(menuAnchor)} onClose={() => setMenuAnchor(null)}>
        <Typography variant="overline" sx={{ px: 2, pt: 1, color: 'text.disabled' }}>
          Recency
        </Typography>
        {SINCE_OPTIONS.map(opt => (
          <MenuItem
            key={opt.label}
            selected={sinceHours === opt.value}
            onClick={() => {
              setSinceHours(opt.value)
              setMenuAnchor(null)
            }}
          >
            {opt.label}
          </MenuItem>
        ))}
        <Divider />
        <Typography variant="overline" sx={{ px: 2, pt: 1, color: 'text.disabled' }}>
          Category
        </Typography>
        {[null, 'task', 'agent', 'workflow', 'conversation', 'content', 'collaboration', 'system'].map(cat => (
          <MenuItem
            key={cat ?? 'all'}
            selected={category === cat}
            onClick={() => {
              setCategory(cat)
              setMenuAnchor(null)
            }}
          >
            {cat ?? 'All categories'}
          </MenuItem>
        ))}
      </GameMenu>

      {/* Scrollable grouped list */}
      <Box sx={{ flex: 1, overflow: 'auto' }}>
        {isLoading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
            <CircularProgress size={24} />
          </Box>
        ) : groups.length === 0 ? (
          <Box sx={{ textAlign: 'center', py: 6, px: 2 }}>
            <InboxIcon sx={{ fontSize: 40, color: 'text.disabled', mb: 1 }} />
            <Typography variant="body2" color="text.secondary">
              {totalItems === 0 && !hasActiveFilters
                ? 'No notifications in your ecosystems.'
                : 'No notifications match the current filters.'}
            </Typography>
            {hasActiveFilters && (
              <Button size="small" onClick={handleResetFilters} sx={{ mt: 1 }}>
                Clear filters
              </Button>
            )}
          </Box>
        ) : (
          <List disablePadding>
            {groups.map((group) => {
              const isCollapsed = collapsedGroups[group.ecosystem_id] === true
              const accent = group.brand_palette?.primary || 'var(--game-primary, #00F0FF)'
              return (
                <Box key={group.ecosystem_id}>
                  <Box
                    onClick={() => handleToggleGroup(group.ecosystem_id)}
                    sx={{
                      position: 'sticky',
                      top: 0,
                      zIndex: 2,
                      bgcolor: alpha(theme.palette.background.paper, 0.95),
                      backdropFilter: 'blur(4px)',
                      display: 'flex',
                      alignItems: 'center',
                      gap: 1,
                      px: 2,
                      py: 1,
                      cursor: 'pointer',
                      borderBottom: 1,
                      borderColor: 'divider',
                      '&:hover': { bgcolor: alpha(theme.palette.action.hover, 0.4) },
                    }}
                  >
                    <Box sx={{ width: 4, height: 16, bgcolor: accent, borderRadius: 1 }} />
                    <Typography
                      variant="caption"
                      sx={{
                        fontWeight: 700,
                        letterSpacing: '0.06em',
                        textTransform: 'uppercase',
                        color: 'text.primary',
                        flex: 1,
                      }}
                    >
                      {group.ecosystem_name}
                    </Typography>
                    <Badge
                      badgeContent={group.unread_count > 0 ? group.unread_count : null}
                      color="warning"
                      sx={{
                        '& .MuiBadge-badge': {
                          fontSize: '0.65rem',
                          height: 16,
                          minWidth: 16,
                          fontWeight: 700,
                        },
                      }}
                    >
                      <Typography variant="caption" color="text.secondary" sx={{ pr: group.unread_count > 0 ? 1.5 : 0 }}>
                        {group.total_count}
                      </Typography>
                    </Badge>
                    <IconButton
                      size="small"
                      sx={{ ml: 0.5 }}
                      onClick={(e) => {
                        e.stopPropagation()
                        handleToggleGroup(group.ecosystem_id)
                      }}
                    >
                      {isCollapsed ? <ExpandIcon fontSize="small" /> : <CollapseIcon fontSize="small" />}
                    </IconButton>
                  </Box>

                  <Collapse in={!isCollapsed} timeout="auto" unmountOnExit>
                    {group.items.map((item, idx) => (
                      <React.Fragment key={item.id}>
                        <ListItemButton
                          onClick={() => handleItemClick(item, group)}
                          sx={{
                            py: 1.25,
                            pl: 2.5,
                            pr: 2,
                            bgcolor: item.is_read ? 'transparent' : alpha(theme.palette.primary.main, 0.05),
                            borderLeft: item.is_read
                              ? 'none'
                              : `3px solid ${item.priority === 'critical' || item.priority === 'high' ? 'var(--game-warning, #FFD700)' : accent}`,
                          }}
                        >
                          <ListItemIcon sx={{ minWidth: 32 }}>
                            {CATEGORY_ICONS[item.category] || <NotificationsIcon fontSize="small" />}
                          </ListItemIcon>
                          <ListItemText
                            primary={
                              <Typography
                                variant="body2"
                                fontWeight={item.is_read ? 400 : 600}
                                sx={{
                                  overflow: 'hidden',
                                  textOverflow: 'ellipsis',
                                  whiteSpace: 'nowrap',
                                }}
                              >
                                {item.title}
                              </Typography>
                            }
                            secondary={
                              <Stack direction="row" spacing={0.75} alignItems="center" sx={{ mt: 0.25 }}>
                                <Typography variant="caption" color="text.secondary">
                                  {formatTimeAgo(item.updated_at || item.created_at)}
                                </Typography>
                                {(item.priority === 'critical' || item.priority === 'high') && (
                                  <GameChip
                                    size="small"
                                    label={item.priority}
                                    color={item.priority === 'critical' ? 'error' : 'warning'}
                                    sx={{ height: 16, fontSize: '0.6rem', textTransform: 'uppercase', fontWeight: 700 }}
                                  />
                                )}
                                {(item.group_count ?? 1) > 1 && (
                                  <GameChip
                                    size="small"
                                    label={`\u00d7${item.group_count}`}
                                    sx={{ height: 16, fontSize: '0.6rem' }}
                                  />
                                )}
                              </Stack>
                            }
                          />
                        </ListItemButton>
                        {idx < group.items.length - 1 && <Divider />}
                      </React.Fragment>
                    ))}
                    {group.total_count > group.items.length && (
                      <Box sx={{ px: 2.5, py: 0.75, display: 'flex', justifyContent: 'flex-end' }}>
                        <Button
                          size="small"
                          onClick={(e) => {
                            e.stopPropagation()
                            navigateWithIntent(
                              navigate,
                              `/ecosystem/${group.ecosystem_slug}/notifications`,
                            )
                            onCloseSidebar?.()
                          }}
                          sx={{ fontSize: '0.7rem', textTransform: 'none' }}
                        >
                          View all {group.total_count} in {group.ecosystem_name}
                        </Button>
                      </Box>
                    )}
                  </Collapse>
                </Box>
              )
            })}
          </List>
        )}
      </Box>

      {/* Footer */}
      {totalUnread > 0 && !unreadOnly && (
        <Box sx={{ p: 1.5, borderTop: 1, borderColor: 'divider' }}>
          <Button
            fullWidth
            size="small"
            startIcon={<DoneAllIcon />}
            onClick={async () => {
              // Mark-all across ecosystems: iterate groups and call each ecosystem's read-all.
              try {
                const unreadGroups = groups.filter(g => g.unread_count > 0)
                await Promise.all(
                  unreadGroups.map(g =>
                    api.post('/api/notifications/read-all', null, {
                      params: { ecosystem_id: g.ecosystem_id },
                    }),
                  ),
                )
                onUnreadCountChanged?.()
                void refetch()
              } catch (err) {
                console.error('Failed to mark all as read across ecosystems:', err)
              }
            }}
          >
            Mark all as read across ecosystems
          </Button>
        </Box>
      )}
    </Box>
  )
}

export default EcosystemGroupedNotifications
