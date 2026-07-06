import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState
} from 'react'
import { api } from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import { useCoalescedFetcher } from '../hooks/useCoalescedFetcher'

/**
 * Approval request data structure for toast notifications.
 */
export interface ApprovalRequestEvent {
  id: string
  approval_id: number
  conversation_id?: number
  thread_id?: string
  workflow_request_id?: string
  workflow_id?: number
  execution_id?: number
  title: string
  description: string
  urgency: 'low' | 'normal' | 'high' | 'critical'
  requesting_agent?: string
  expires_at?: string
}

interface NotificationsContextValue {
  unreadCount: number;
  refreshUnreadCount: () => Promise<void>;
  // Incrementing counter whenever a WS event arrives (consumers can refetch lists if desired)
  eventTick: number;
  /**
   * Severity-tiered ticks for auto-open / pulse behavior.
   *
   * `critical`: bumped when a notification with priority='critical' arrives.
   *   UI convention: auto-expand the sidebar notifications panel.
   * `high`: bumped when priority='high' arrives.
   *   UI convention: pulse the bell icon, don't auto-expand.
   * Anything else ('normal' / 'low') is silent — only the unread dot updates.
   */
  criticalEventTick: number;
  highEventTick: number;
  // Approval request handler - set by ApprovalToastProvider
  onApprovalRequest?: (event: ApprovalRequestEvent) => void;
  setApprovalRequestHandler: (handler: (event: ApprovalRequestEvent) => void) => void;
}

const NotificationsContext = createContext<NotificationsContextValue>({
  unreadCount: 0,
  refreshUnreadCount: async () => {},
  eventTick: 0,
  criticalEventTick: 0,
  highEventTick: 0,
  setApprovalRequestHandler: () => {},
});

export function useNotifications() {
  return useContext(NotificationsContext);
}

export const NotificationsProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { id: ecosystemId } = useEcosystem();
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<number | null>(null);
  const pingInterval = useRef<number | null>(null);
  // User-firehose WS: ecosystem-agnostic, drives severity-tier UI signals.
  const userWsRef = useRef<WebSocket | null>(null);
  const userReconnectTimer = useRef<number | null>(null);
  const userPingInterval = useRef<number | null>(null);
  const approvalHandlerRef = useRef<((event: ApprovalRequestEvent) => void) | null>(null);

  const [unreadCount, setUnreadCount] = useState(0);
  const [eventTick, setEventTick] = useState(0);
  const [criticalEventTick, setCriticalEventTick] = useState(0);
  const [highEventTick, setHighEventTick] = useState(0);

  const setApprovalRequestHandler = useCallback((handler: (event: ApprovalRequestEvent) => void) => {
    approvalHandlerRef.current = handler;
  }, []);

  // Coalesce rapid duplicate refresh calls. Without this the typical burst
  // (mount → WS open → N WS messages on initial sync, each calling
  // refreshUnreadCount) produces ~7 near-identical HTTP requests per nav;
  // the audit observed this directly. The coalescer caps the burst at 2
  // (one leading, one trailing) while still guaranteeing the latest count
  // wins because trailing-edge re-runs after the in-flight request settles.
  // See useCoalescedFetcher docblock for the exact semantics.
  const refreshUnreadCount = useCoalescedFetcher(async () => {
    if (!ecosystemId) return;
    try {
      const resp = await api.get('/api/notifications/unread-count', { params: { ecosystem_id: ecosystemId } });
      setUnreadCount(resp.data?.count || 0);
    } catch {
      // Best-effort; don't spam console for intermittent WS/refresh races
    }
  });

  const connectWebSocket = useCallback(() => {
    if (!ecosystemId) return;
    try {
      // Use cookie-based authentication (no token query param needed)
      const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${wsProtocol}//${window.location.host}/api/ws/notifications?ecosystem_id=${ecosystemId}`;
      const ws = new WebSocket(wsUrl);

      ws.onopen = () => {
        refreshUnreadCount();
        // Start ping interval to keep connection alive (prevents load balancer idle timeout)
        if (pingInterval.current) {
          window.clearInterval(pingInterval.current);
        }
        pingInterval.current = window.setInterval(() => {
          if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
            wsRef.current.send(JSON.stringify({ type: 'ping' }));
          }
        }, 20000); // Ping every 20 seconds
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          // Any notification event could affect the unread badge; refresh once per event.
          if (data?.type) {
            setEventTick((x) => x + 1);
            refreshUnreadCount();

            // Severity ticks are driven by the user-firehose WS (ecosystem-
            // agnostic) so the sidebar auto-open fires regardless of which
            // tab the user is viewing. Don't also fire them here — that
            // would double-tick when the notification's own ecosystem
            // matches the current one.

            // Handle approval request notifications - trigger approval toast
            // The ApprovalToastContext will filter based on user preferences
            if (
              data.type === 'notification' &&
              ['approval_request', 'tool_approval_required'].includes(data.notification?.type) &&
              approvalHandlerRef.current
            ) {
              const notification = data.notification;
              const notifData = notification.data || {};

              const urgency = notifData.urgency || notification.priority || 'normal';
              const approvalEvent: ApprovalRequestEvent & { approval_preferences?: any } = {
                id: `ws-${notification.id}-${Date.now()}`,
                approval_id: notification.id,
                conversation_id: notifData.conversation_id,
                thread_id: notifData.thread_id,
                workflow_request_id: notifData.request_id || notifData.workflow_request_id,
                workflow_id: notifData.workflow_id,
                execution_id: notifData.execution_id,
                title: notification.title || 'Approval Required',
                description: notification.message || notifData.action_description || '',
                urgency: urgency,
                requesting_agent: notifData.from_agent_name,
                expires_at: notifData.expires_at,
                // Pass approval preferences from WebSocket payload if available
                approval_preferences: notification.approval_preferences,
              };
              approvalHandlerRef.current(approvalEvent);
            }
          }
        } catch {
          // ignore invalid JSON
        }
      };

      ws.onclose = () => {
        // Clear ping interval
        if (pingInterval.current) {
          window.clearInterval(pingInterval.current);
          pingInterval.current = null;
        }
        // Reconnect with small backoff
        if (reconnectTimer.current) {
          window.clearTimeout(reconnectTimer.current);
        }
        reconnectTimer.current = window.setTimeout(() => {
          connectWebSocket();
        }, 5000);
      };

      ws.onerror = () => {
        // allow onclose to handle reconnect
      };

      wsRef.current = ws;
    } catch {
      // ignore; retry via timer
      if (reconnectTimer.current) {
        window.clearTimeout(reconnectTimer.current);
      }
      reconnectTimer.current = window.setTimeout(() => {
        connectWebSocket();
      }, 5000);
    }
  }, [ecosystemId, refreshUnreadCount]);

  useEffect(() => {
    if (!ecosystemId) return;
    connectWebSocket();
    refreshUnreadCount();

    return () => {
      if (pingInterval.current) {
        window.clearInterval(pingInterval.current);
        pingInterval.current = null;
      }
      if (reconnectTimer.current) {
        window.clearTimeout(reconnectTimer.current);
        reconnectTimer.current = null;
      }
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [ecosystemId, connectWebSocket, refreshUnreadCount]);

  /**
   * Ecosystem-agnostic user firehose WebSocket.
   *
   * Exists so cross-cutting UI signals (sidebar severity auto-open, bell
   * pulse) fire regardless of which ecosystem tab the user is viewing.
   * This connection stays up for the life of the session — it does not
   * depend on `ecosystemId` — so switching ecosystems never drops it.
   */
  const connectUserWebSocket = useCallback(() => {
    try {
      const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = `${wsProtocol}//${window.location.host}/api/ws/notifications/user`;
      const ws = new WebSocket(wsUrl);

      ws.onopen = () => {
        if (userPingInterval.current) {
          window.clearInterval(userPingInterval.current);
        }
        userPingInterval.current = window.setInterval(() => {
          if (userWsRef.current && userWsRef.current.readyState === WebSocket.OPEN) {
            userWsRef.current.send(JSON.stringify({ type: 'ping' }));
          }
        }, 20000);
      };

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data?.type === 'notification' && data.notification) {
            const priority = String(data.notification.priority || 'normal').toLowerCase();
            if (priority === 'critical') {
              setCriticalEventTick((x) => x + 1);
            } else if (priority === 'high') {
              setHighEventTick((x) => x + 1);
            }
          }
        } catch {
          // ignore invalid JSON
        }
      };

      ws.onclose = () => {
        if (userPingInterval.current) {
          window.clearInterval(userPingInterval.current);
          userPingInterval.current = null;
        }
        if (userReconnectTimer.current) {
          window.clearTimeout(userReconnectTimer.current);
        }
        userReconnectTimer.current = window.setTimeout(() => {
          connectUserWebSocket();
        }, 5000);
      };

      ws.onerror = () => {
        // allow onclose to handle reconnect
      };

      userWsRef.current = ws;
    } catch {
      if (userReconnectTimer.current) {
        window.clearTimeout(userReconnectTimer.current);
      }
      userReconnectTimer.current = window.setTimeout(() => {
        connectUserWebSocket();
      }, 5000);
    }
  }, []);

  useEffect(() => {
    connectUserWebSocket();
    return () => {
      if (userPingInterval.current) {
        window.clearInterval(userPingInterval.current);
        userPingInterval.current = null;
      }
      if (userReconnectTimer.current) {
        window.clearTimeout(userReconnectTimer.current);
        userReconnectTimer.current = null;
      }
      if (userWsRef.current) {
        userWsRef.current.close();
        userWsRef.current = null;
      }
    };
  }, [connectUserWebSocket]);

  const value = useMemo(
    () => ({
      unreadCount,
      refreshUnreadCount,
      eventTick,
      criticalEventTick,
      highEventTick,
      setApprovalRequestHandler,
    }),
    [
      unreadCount,
      refreshUnreadCount,
      eventTick,
      criticalEventTick,
      highEventTick,
      setApprovalRequestHandler,
    ]
  );

  return <NotificationsContext.Provider value={value}>{children}</NotificationsContext.Provider>;
};




