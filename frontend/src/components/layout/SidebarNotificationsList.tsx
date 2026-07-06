import React, { useEffect, useState } from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import ConversationIcon from '@mui/icons-material/Chat'
import ContentIcon from '@mui/icons-material/Description'
import DoneAllIcon from '@mui/icons-material/DoneAll'
import GroupedIcon from '@mui/icons-material/Layers'
import NotificationsIcon from '@mui/icons-material/Notifications'
import CollaborationIcon from '@mui/icons-material/People'
import SystemIcon from '@mui/icons-material/Settings'
import AgentIcon from '@mui/icons-material/SmartToy'
import SingleIcon from '@mui/icons-material/ViewStream'
import TaskIcon from '@mui/icons-material/Warning'
import {
  Box,
  Button,
  CircularProgress,
  Divider,
  IconButton,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { useNotifications } from '../../contexts/NotificationsContext'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { transformEcosystemUrl } from '../../utils/resourceUrls'
import { useEcosystem } from '../EcosystemProvider'
import { EcosystemGroupedNotifications } from '../notifications/EcosystemGroupedNotifications'
import { GameTooltip } from '../game'

type SidebarViewMode = 'this-ecosystem' | 'all-ecosystems'

// Persist the user's preferred mode across sessions. The key is deliberately
// per-user-device rather than per-ecosystem, since the toggle governs a
// sidebar view that crosses ecosystems by design.
const VIEW_MODE_STORAGE_KEY = 'laborforge.sidebar.notifications.viewMode'

function loadInitialMode(): SidebarViewMode {
  if (typeof window === 'undefined') return 'this-ecosystem'
  try {
    const stored = window.localStorage.getItem(VIEW_MODE_STORAGE_KEY)
    if (stored === 'all-ecosystems' || stored === 'this-ecosystem') return stored
  } catch {
    // localStorage unavailable (private mode, SSR, etc.) — fall back to default
  }
  return 'this-ecosystem'
}
/**
 * SidebarNotificationsList
 *
 * Notifications list panel that renders in the sidebar content area.
 * Similar pattern to SidebarChatLauncher.
 */

interface ResourceRef {
  type?: string;
  id?: number | string;
  urlPath?: string;
  displayName?: string;
}

interface Notification {
  id: number;
  type: string;
  category: string;
  priority: string;
  title: string;
  message: string;
  is_read: boolean;
  created_at: string;
  ecosystem_id?: number | null;
  data?: Record<string, any>;
  resource_refs?: Record<string, ResourceRef>;
  action_url?: string;
}

const CATEGORY_ICONS: Record<string, React.ReactElement> = {
  task: <TaskIcon fontSize="small" />,
  agent: <AgentIcon fontSize="small" />,
  workflow: <WorkflowIcon fontSize="small" />,
  conversation: <ConversationIcon fontSize="small" />,
  content: <ContentIcon fontSize="small" />,
  system: <SystemIcon fontSize="small" />,
  collaboration: <CollaborationIcon fontSize="small" />,
};

const formatTimeAgo = (dateString: string): string => {
  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  const diffHours = Math.floor(diffMins / 60);
  const diffDays = Math.floor(diffHours / 24);

  if (diffMins < 1) return 'Just now';
  if (diffMins < 60) return `${diffMins}m`;
  if (diffHours < 24) return `${diffHours}h`;
  if (diffDays < 7) return `${diffDays}d`;
  return date.toLocaleDateString();
};

interface SidebarNotificationsListProps {
  onClose: () => void;
}

export function SidebarNotificationsList({ onClose }: SidebarNotificationsListProps) {
  const theme = useTheme();
  const navigate = useNavigate();
  const { id: ecosystemId, slug } = useEcosystem();
  const { unreadCount, refreshUnreadCount } = useNotifications();

  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [loading, setLoading] = useState(true);
  const [viewMode, setViewMode] = useState<SidebarViewMode>(loadInitialMode);

  // Persist viewMode changes
  useEffect(() => {
    try {
      window.localStorage.setItem(VIEW_MODE_STORAGE_KEY, viewMode);
    } catch {
      // Ignore localStorage write errors
    }
  }, [viewMode]);

  const fetchNotifications = async () => {
    if (!ecosystemId) return;
    try {
      setLoading(true);
      const response = await api.get('/api/notifications', {
        params: { ecosystem_id: ecosystemId, limit: 15, unread_only: false },
      });
      setNotifications(response.data);
    } catch (error) {
      console.error('Failed to fetch notifications:', error);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchNotifications();
  }, [ecosystemId]);

  const handleMarkAsRead = async (notificationId: number) => {
    try {
      await api.post(`/api/notifications/${notificationId}/read`, null, {
        params: { ecosystem_id: ecosystemId },
      });
      setNotifications(prev =>
        prev.map(n => n.id === notificationId ? { ...n, is_read: true } : n)
      );
      refreshUnreadCount();
    } catch (error) {
      console.error('Failed to mark notification as read:', error);
    }
  };

  const handleMarkAllAsRead = async () => {
    try {
      await api.post('/api/notifications/read-all', null, {
        params: { ecosystem_id: ecosystemId },
      });
      setNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
      refreshUnreadCount();
    } catch (error) {
      console.error('Failed to mark all as read:', error);
    }
  };

  /**
   * Resolve a click target for a notification.
   *
   * Priority:
   *   1. Explicit `action_url` on the notification row (older producers).
   *   2. A resource_ref with a `urlPath` — the backend already generates
   *      standardized relative paths (e.g. "conversation/<slug>") for
   *      conversation/agent/task/workflow/content/memory refs.
   *   3. Top-level `data.conversation_id` as a last-resort fallback.
   *
   * The resolved path is prefixed with `/ecosystem/{slug}/` if it's a
   * relative resource path, or left as-is if it's already absolute.
   */
  const resolveClickTarget = (notification: Notification): string | null => {
    if (notification.action_url) {
      return slug
        ? transformEcosystemUrl(notification.action_url, slug, ecosystemId)
        : notification.action_url;
    }

    const refs = notification.resource_refs || {};
    const candidate =
      refs.conversation ||
      refs.task ||
      refs.workflow ||
      refs.content ||
      refs.agent ||
      null;

    if (candidate?.urlPath && slug) {
      const path = candidate.urlPath.startsWith('/')
        ? candidate.urlPath
        : `/ecosystem/${slug}/${candidate.urlPath.replace(/^\//, '')}`;
      return path;
    }

    const convId = notification.data?.conversation_id;
    if (convId && slug) {
      return `/ecosystem/${slug}/conversation/${convId}`;
    }

    return null;
  };

  const handleNotificationClick = (notification: Notification) => {
    if (!notification.is_read) {
      handleMarkAsRead(notification.id);
    }
    const target = resolveClickTarget(notification);
    if (target) {
      navigateWithIntent(navigate, target);
      onClose();
    }
  };

  const handleViewAll = () => {
    navigateWithIntent(navigate, `/ecosystem/${slug}/notifications`);
    onClose();
  };

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          p: 2,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <IconButton onClick={onClose} size="small">
          <ArrowBackIcon />
        </IconButton>
        <NotificationsIcon sx={{ color: 'var(--game-primary, #00F0FF)' }} />
        <Typography variant="h6" fontWeight={600} sx={{ flex: 1 }}>
          Notifications
        </Typography>
        {unreadCount > 0 && viewMode === 'this-ecosystem' && (
          <Box
            sx={{
              bgcolor: 'var(--game-warning, #FFD700)',
              color: '#000',
              borderRadius: '10px',
              px: 1,
              py: 0.25,
              fontSize: '0.75rem',
              fontWeight: 600,
            }}
          >
            {unreadCount}
          </Box>
        )}
      </Box>

      {/* View-mode toggle. Persists across sessions via localStorage. */}
      <Box sx={{ px: 2, py: 1, borderBottom: 1, borderColor: 'divider' }}>
        <ToggleButtonGroup
          value={viewMode}
          exclusive
          size="small"
          fullWidth
          onChange={(_, next) => {
            if (next) setViewMode(next as SidebarViewMode);
          }}
          sx={{
            '& .MuiToggleButton-root': {
              textTransform: 'none',
              fontSize: '0.72rem',
              py: 0.5,
              letterSpacing: '0.02em',
            },
          }}
        >
          <ToggleButton value="this-ecosystem">
            <GameTooltip title="Notifications for the ecosystem you're currently viewing." arrow>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
                <SingleIcon fontSize="small" />
                This ecosystem
              </Box>
            </GameTooltip>
          </ToggleButton>
          <ToggleButton value="all-ecosystems">
            <GameTooltip
              title="Grouped view across every ecosystem you're a member of. Includes preset filters for required decisions and reported feedback."
              arrow
            >
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
                <GroupedIcon fontSize="small" />
                All my ecosystems
              </Box>
            </GameTooltip>
          </ToggleButton>
        </ToggleButtonGroup>
      </Box>

      {viewMode === 'all-ecosystems' ? (
        <EcosystemGroupedNotifications
          onCloseSidebar={onClose}
          onUnreadCountChanged={() => void refreshUnreadCount()}
        />
      ) : (
        <>
          {/* Mark all as read */}
          {unreadCount > 0 && (
            <Box sx={{ px: 2, py: 1, borderBottom: 1, borderColor: 'divider' }}>
              <Button
                size="small"
                startIcon={<DoneAllIcon />}
                onClick={handleMarkAllAsRead}
                sx={{ fontSize: '0.75rem' }}
              >
                Mark all as read
              </Button>
            </Box>
          )}

          {/* Notification List */}
          <Box sx={{ flex: 1, overflow: 'auto' }}>
            {loading ? (
              <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
                <CircularProgress size={24} />
              </Box>
            ) : notifications.length === 0 ? (
              <Box sx={{ textAlign: 'center', py: 6, px: 2 }}>
                <NotificationsIcon sx={{ fontSize: 40, color: 'text.disabled', mb: 1 }} />
                <Typography variant="body2" color="text.secondary">
                  No notifications yet
                </Typography>
              </Box>
            ) : (
              <List disablePadding>
                {notifications.map((notification, index) => (
                  <React.Fragment key={notification.id}>
                    <ListItemButton
                      onClick={() => handleNotificationClick(notification)}
                      sx={{
                        py: 1.5,
                        px: 2,
                        bgcolor: notification.is_read ? 'transparent' : alpha(theme.palette.primary.main, 0.05),
                        borderLeft: notification.is_read ? 'none' : `3px solid var(--game-warning, #FFD700)`,
                      }}
                    >
                      <ListItemIcon sx={{ minWidth: 36 }}>
                        {CATEGORY_ICONS[notification.category] || <NotificationsIcon fontSize="small" />}
                      </ListItemIcon>
                      <ListItemText
                        primary={
                          <Typography
                            variant="body2"
                            fontWeight={notification.is_read ? 400 : 600}
                            sx={{
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                            }}
                          >
                            {notification.title}
                          </Typography>
                        }
                        secondary={
                          <Typography variant="caption" color="text.secondary">
                            {formatTimeAgo(notification.created_at)}
                          </Typography>
                        }
                      />
                    </ListItemButton>
                    {index < notifications.length - 1 && <Divider />}
                  </React.Fragment>
                ))}
              </List>
            )}
          </Box>

          {/* Footer */}
          <Box sx={{ p: 2, borderTop: 1, borderColor: 'divider' }}>
            <Button fullWidth variant="outlined" onClick={handleViewAll}>
              View All Notifications
            </Button>
          </Box>
        </>
      )}
    </Box>
  );
}
