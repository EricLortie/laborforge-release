import React, { useEffect, useState } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import {
  Box,
  Button,
  CircularProgress,
  Divider,
  IconButton,
  SwipeableDrawer,
  Typography,
  useTheme
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { useNotifications } from '../../contexts/NotificationsContext'
import { useEcosystem } from '../EcosystemProvider'
import { NotificationItem } from './NotificationItem'
/**
 * NotificationFlyout Component
 * 
 * Features:
 * - Shows up to 10 recent notifications
 * - Scrollable list
 * - "View All Notifications" button at bottom
 * - Real-time WebSocket updates
 * - Click notification to mark as read
 * - "Mark all as read" action
 */



interface Notification {
  id: number;
  type: string;
  category: string;
  priority: string;
  title: string;
  message: string;
  data: any;
  resource_refs?: Record<string, any>;
  action_url?: string;
  action_buttons?: Array<{ label: string; action: string; value?: string; style?: string }>;
  is_read: boolean;
  created_at: string;
}

interface NotificationFlyoutProps {
  open: boolean;
  onClose: () => void;
}

export const NotificationFlyout: React.FC<NotificationFlyoutProps> = ({
  open,
  onClose,
}) => {
  const theme = useTheme();
  const navigate = useNavigate();
  const { id: ecosystemId, slug } = useEcosystem();
  const { unreadCount, eventTick } = useNotifications();
  
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [loading, setLoading] = useState(true);

  // Fetch notifications
  const fetchNotifications = async () => {
    if (!ecosystemId) return;
    
    try {
      setLoading(true);
      const response = await api.get('/api/notifications', {
        params: {
          ecosystem_id: ecosystemId,
          limit: 10, // Only show 10 in flyout
          unread_only: false,
        },
      });
      
      setNotifications(response.data);
    } catch (error) {
      console.error('Failed to fetch notifications:', error);
    } finally {
      setLoading(false);
    }
  };

  // Re-fetch list on open and whenever a notification event arrives (single WS in NotificationsProvider).
  useEffect(() => {
    if (!open) return;
    fetchNotifications();
  }, [open, ecosystemId, eventTick]);

  // Fetch on open
  useEffect(() => {
    if (open) {
      fetchNotifications();
    }
  }, [open, ecosystemId]);

  const markAsRead = async (notificationId: number) => {
    try {
      await api.post(`/api/notifications/${notificationId}/read`, null, {
        params: { ecosystem_id: ecosystemId },
      });

      setNotifications(prev =>
        prev.map(n => n.id === notificationId ? { ...n, is_read: true } : n)
      );
    } catch (error) {
      console.error('Failed to mark notification as read:', error);
    }
  };

  const markAllAsRead = async () => {
    try {
      await api.post('/api/notifications/read-all', null, {
        params: { ecosystem_id: ecosystemId },
      });

      setNotifications(prev => prev.map(n => ({ ...n, is_read: true })));
    } catch (error) {
      console.error('Failed to mark all as read:', error);
    }
  };

  const handleViewAll = () => {
    navigate(`/ecosystem/${slug}/notifications`);
    onClose();
  };

  return (
    <SwipeableDrawer
      anchor="bottom"
      open={open}
      onClose={onClose}
      onOpen={() => {}} // Required for SwipeableDrawer
      disableSwipeToOpen
      sx={{
        '& .MuiDrawer-paper': {
          height: { xs: '85vh', sm: '70vh' },
          maxHeight: '85vh',
          borderTopLeftRadius: 16,
          borderTopRightRadius: 16,
          bgcolor: 'background.paper',
          pb: 'max(16px, var(--safe-area-inset-bottom))',
        },
      }}
    >
      {/* Swipe indicator */}
      <Box
        sx={{
          position: 'absolute',
          top: 8,
          left: '50%',
          transform: 'translateX(-50%)',
          width: 40,
          height: 4,
          bgcolor: 'divider',
          borderRadius: 2,
          zIndex: 1,
        }}
      />

      {/* Header */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          p: 2,
          borderBottom: 1,
          borderColor: 'divider',
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5 }}>
          <Typography variant="h6" fontWeight={600}>
            Notifications
          </Typography>
          {unreadCount > 0 && (
            <Box
              sx={{
                bgcolor: 'error.main',
                color: 'error.contrastText',
                borderRadius: '12px',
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

        <Box sx={{ display: 'flex', gap: 1 }}>
          {unreadCount > 0 && (
            <Button
              size="small"
              onClick={markAllAsRead}
              sx={{ fontSize: '0.75rem' }}
            >
              Mark all read
            </Button>
          )}
          <IconButton onClick={onClose} size="small">
            <CloseIcon />
          </IconButton>
        </Box>
      </Box>

      {/* Notification List */}
      <Box sx={{ flex: 1, overflow: 'auto' }}>
        {loading ? (
          <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', py: 4 }}>
            <CircularProgress />
          </Box>
        ) : notifications.length === 0 ? (
          <Box sx={{ textAlign: 'center', py: 8 }}>
            <Typography variant="h6" color="text.secondary" gutterBottom>
              No notifications
            </Typography>
            <Typography variant="body2" color="text.secondary">
              You're all caught up!
            </Typography>
          </Box>
        ) : (
          <>
            {notifications.map((notification, index) => (
              <React.Fragment key={notification.id}>
                <NotificationItem
                  notification={notification}
                  onClick={() => !notification.is_read && markAsRead(notification.id)}
                  compact
                />
                {index < notifications.length - 1 && <Divider />}
              </React.Fragment>
            ))}
          </>
        )}
      </Box>

      {/* Footer: View All Button */}
      {notifications.length > 0 && (
        <>
          <Divider />
          <Box sx={{ p: 2 }}>
            <Button
              fullWidth
              variant="outlined"
              onClick={handleViewAll}
              sx={{
                borderRadius: 2,
                py: 1.5,
                fontWeight: 600,
              }}
            >
              View All Notifications
            </Button>
          </Box>
        </>
      )}
    </SwipeableDrawer>
  );
};

