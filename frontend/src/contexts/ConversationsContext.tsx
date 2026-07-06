import React, {
  createContext,
  useContext,
  useEffect,
  useMemo,
  useState
} from 'react'
import { api } from '../api'
import { useEcosystem } from '../components/EcosystemProvider'
import { useCoalescedFetcher } from '../hooks/useCoalescedFetcher'


interface ConversationsContextValue {
  unreadCount: number;
  refreshUnreadCount: () => Promise<void>;
}

const ConversationsContext = createContext<ConversationsContextValue>({
  unreadCount: 0,
  refreshUnreadCount: async () => {},
});

export function useConversations() {
  return useContext(ConversationsContext);
}

export const ConversationsProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { id: ecosystemId } = useEcosystem();

  const [unreadCount, setUnreadCount] = useState(0);

  // Coalesce rapid duplicate refresh calls — see useCoalescedFetcher docblock.
  // Without this, the burst of mount + ecosystemId-effect + post-mutation calls
  // produces ~3 near-identical HTTP requests per navigation; this caps it at 2.
  const refreshUnreadCount = useCoalescedFetcher(async () => {
    if (!ecosystemId) return;
    try {
      const resp = await api.get('/api/conversations/unread-count', { params: { ecosystem_id: ecosystemId } });
      setUnreadCount(resp.data?.count || 0);
    } catch {
      // Best-effort; don't spam console for intermittent errors
    }
  });

  useEffect(() => {
    if (!ecosystemId) return;
    refreshUnreadCount();

    // Poll every 30 seconds to keep count fresh
    // (WebSocket support can be added later for real-time updates)
    const interval = window.setInterval(() => {
      refreshUnreadCount();
    }, 30000);

    return () => {
      window.clearInterval(interval);
    };
  }, [ecosystemId, refreshUnreadCount]);

  const value = useMemo(
    () => ({ unreadCount, refreshUnreadCount }),
    [unreadCount, refreshUnreadCount]
  );

  return <ConversationsContext.Provider value={value}>{children}</ConversationsContext.Provider>;
};
