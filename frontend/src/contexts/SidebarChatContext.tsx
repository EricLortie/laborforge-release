import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState
} from 'react'
import { useEcosystem } from '../components/EcosystemProvider'
/**
 * SidebarChatContext
 *
 * Persistent, cross-navigation state for the "sidebar chat" experience.
 *
 * This is intentionally scoped to the current ecosystem (keyed by ecosystem ID)
 * and persists to sessionStorage so route changes and soft reloads keep the
 * active chat session.
 */


export interface SidebarChatState {
  isOpen: boolean;
  /** When true, the sidebar should show the chat launcher (agent selection / mode selection). */
  launcherOpen: boolean;
  agentId: number | null;
  agentName: string | null;
  conversationId: number | null;
  /** Ecosystem context the conversation belongs to (may differ from currently-browsed ecosystem). */
  chatEcosystemId: number | null;
}

interface SidebarChatContextValue {
  state: SidebarChatState;
  openLauncher: () => void;
  closeLauncher: () => void;
  toggleLauncher: () => void;
  openChat: (args: { agentId: number; agentName: string; conversationId?: number | null; chatEcosystemId?: number | null }) => void;
  closeChat: () => void;
  setConversationId: (conversationId: number | null) => void;
  setAgent: (agent: { agentId: number; agentName: string } | null) => void;
  setChatEcosystemId: (ecosystemId: number | null) => void;
  reset: () => void;
}

const DEFAULT_STATE: SidebarChatState = {
  isOpen: false,
  launcherOpen: false,
  agentId: null,
  agentName: null,
  conversationId: null,
  chatEcosystemId: null,
};

function normalizeHydratedState(persisted: SidebarChatState | null): SidebarChatState {
  if (!persisted) return DEFAULT_STATE;
  // IMPORTANT UX RULE:
  // The app should never *load* with the sidebar chat already open (or launcher open).
  // We still keep the last agent/conversation cached so reopen is instant.
  return {
    ...DEFAULT_STATE,
    ...persisted,
    isOpen: false,
    launcherOpen: false,
  };
}

function getStorageKey(ecosystemId: number | null | undefined) {
  return ecosystemId ? `sidebar_chat_state_v1_ecosystem_${ecosystemId}` : `sidebar_chat_state_v1_ecosystem_unknown`;
}

function safeParseJson<T>(raw: string | null): T | null {
  if (!raw) return null;
  try {
    return JSON.parse(raw) as T;
  } catch {
    return null;
  }
}

const SidebarChatContext = createContext<SidebarChatContextValue | undefined>(undefined);

export function SidebarChatProvider({ children }: { children: React.ReactNode }) {
  const { id: ecosystemId } = useEcosystem();

  const storageKey = useMemo(() => getStorageKey(ecosystemId), [ecosystemId]);

  const [state, setState] = useState<SidebarChatState>(() => {
    const persisted = safeParseJson<SidebarChatState>(sessionStorage.getItem(storageKey));
    return normalizeHydratedState(persisted);
  });

  // When ecosystem changes, load persisted state for that ecosystem.
  useEffect(() => {
    const persisted = safeParseJson<SidebarChatState>(sessionStorage.getItem(storageKey));
    setState(prev => {
      // If switching ecosystems and nothing is stored, reset.
      return normalizeHydratedState(persisted);
    });
  }, [storageKey]);

  // Persist to sessionStorage (best-effort)
  useEffect(() => {
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(state));
    } catch {
      // ignore (storage quota / disabled)
    }
  }, [state, storageKey]);

  const openChat = useCallback((args: { agentId: number; agentName: string; conversationId?: number | null; chatEcosystemId?: number | null }) => {
    setState(prev => ({
      ...prev,
      isOpen: true,
      launcherOpen: false,
      agentId: args.agentId,
      agentName: args.agentName,
      // IMPORTANT UX RULE:
      // If the user switches agents (or chat ecosystem), do not carry over the previous conversationId.
      // That old conversation likely belongs to a different agent/ecosystem and will 404, causing noisy banners.
      // - If caller explicitly provides conversationId (including null), honor it.
      // - If not provided:
      //    - keep existing conversationId only when agent + ecosystem match
      //    - otherwise clear so the session creator will make a new conversation
      chatEcosystemId: args.chatEcosystemId ?? prev.chatEcosystemId ?? null,
      conversationId:
        args.conversationId !== undefined
          ? args.conversationId
          : ((prev.agentId === args.agentId) && ((args.chatEcosystemId ?? prev.chatEcosystemId ?? null) === (prev.chatEcosystemId ?? null)))
            ? prev.conversationId
            : null,
    }));
  }, []);

  const closeChat = useCallback(() => {
    setState(prev => ({
      ...prev,
      isOpen: false,
    }));
  }, []);

  const openLauncher = useCallback(() => {
    setState(prev => ({
      ...prev,
      isOpen: false,
      launcherOpen: true,
    }));
  }, []);

  const closeLauncher = useCallback(() => {
    setState(prev => ({
      ...prev,
      launcherOpen: false,
    }));
  }, []);

  const toggleLauncher = useCallback(() => {
    setState(prev => ({
      ...prev,
      isOpen: false,
      launcherOpen: !prev.launcherOpen,
    }));
  }, []);

  const setConversationId = useCallback((conversationId: number | null) => {
    setState(prev => ({ ...prev, conversationId }));
  }, []);

  const setChatEcosystemId = useCallback((chatEcosystemId: number | null) => {
    setState(prev => ({ ...prev, chatEcosystemId }));
  }, []);

  const setAgent = useCallback((agent: { agentId: number; agentName: string } | null) => {
    if (!agent) {
      setState(prev => ({ ...prev, agentId: null, agentName: null, conversationId: null, chatEcosystemId: null }));
      return;
    }
    setState(prev => ({ ...prev, agentId: agent.agentId, agentName: agent.agentName }));
  }, []);

  const reset = useCallback(() => {
    setState(DEFAULT_STATE);
    try {
      sessionStorage.removeItem(storageKey);
    } catch {
      // ignore
    }
  }, [storageKey]);

  const value = useMemo<SidebarChatContextValue>(
    () => ({
      state,
      openLauncher,
      closeLauncher,
      toggleLauncher,
      openChat,
      closeChat,
      setConversationId,
      setAgent,
      setChatEcosystemId,
      reset,
    }),
    [state, openLauncher, closeLauncher, toggleLauncher, openChat, closeChat, setConversationId, setAgent, setChatEcosystemId, reset]
  );

  return <SidebarChatContext.Provider value={value}>{children}</SidebarChatContext.Provider>;
}

export function useSidebarChat() {
  const ctx = useContext(SidebarChatContext);
  if (!ctx) throw new Error('useSidebarChat must be used within SidebarChatProvider');
  return ctx;
}


