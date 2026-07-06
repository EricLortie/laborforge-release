import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState
} from 'react'
/**
 * PublicSidebarChatContext
 *
 * Public analogue to SidebarChatContext used in the authenticated shell.
 *
 * Key differences:
 * - Not scoped to a logged-in ecosystem context (public users can browse multiple ecosystems)
 * - Uses public chat endpoints (ChatSessionService with isPublicAgent=true)
 */


export interface PublicSidebarChatState {
  isOpen: boolean
  /** When true, the public sidebar should show the chat launcher (agent/mode selection). */
  launcherOpen: boolean
  agentId: number | null
  agentName: string | null
  agentSlug: string | null
  agentAvatarUrl: string | null
  agentDescription: string | null
  isPlatformAgent: boolean
  conversationId: number | null
  chatEcosystemId: number | null
  chatEcosystemSlug: string | null
  chatEcosystemName: string | null
}

export interface OpenChatArgs {
  agentId: number
  agentName: string
  agentSlug?: string
  agentAvatarUrl?: string | null
  agentDescription?: string | null
  isPlatformAgent?: boolean
  chatEcosystemId: number | null
  chatEcosystemSlug?: string | null
  chatEcosystemName?: string | null
  conversationId?: number | null
}

interface PublicSidebarChatContextValue {
  state: PublicSidebarChatState
  openLauncher: () => void
  closeLauncher: () => void
  toggleLauncher: () => void
  openChat: (args: OpenChatArgs) => void
  closeChat: () => void
  setConversationId: (conversationId: number | null) => void
  setChatEcosystemId: (ecosystemId: number | null) => void
  reset: () => void
}

const DEFAULT_STATE: PublicSidebarChatState = {
  isOpen: false,
  launcherOpen: false,
  agentId: null,
  agentName: null,
  agentSlug: null,
  agentAvatarUrl: null,
  agentDescription: null,
  isPlatformAgent: false,
  conversationId: null,
  chatEcosystemId: null,
  chatEcosystemSlug: null,
  chatEcosystemName: null,
}

const STORAGE_KEY = 'public_sidebar_chat_state_v1'

function safeParseJson<T>(raw: string | null): T | null {
  if (!raw) return null
  try {
    return JSON.parse(raw) as T
  } catch {
    return null
  }
}

function normalizeHydratedState(persisted: PublicSidebarChatState | null): PublicSidebarChatState {
  if (!persisted) return DEFAULT_STATE
  // Same UX rule as internal: never load with chat already open.
  return {
    ...DEFAULT_STATE,
    ...persisted,
    isOpen: false,
    launcherOpen: false,
  }
}

const PublicSidebarChatContext = createContext<PublicSidebarChatContextValue | undefined>(undefined)

export function PublicSidebarChatProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<PublicSidebarChatState>(() => {
    const persisted = safeParseJson<PublicSidebarChatState>(sessionStorage.getItem(STORAGE_KEY))
    return normalizeHydratedState(persisted)
  })

  useEffect(() => {
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state))
    } catch {
      // ignore
    }
  }, [state])

  const openChat = useCallback(
    (args: OpenChatArgs) => {
      setState((prev) => ({
        ...prev,
        isOpen: true,
        launcherOpen: false,
        agentId: args.agentId,
        agentName: args.agentName,
        agentSlug: args.agentSlug ?? null,
        agentAvatarUrl: args.agentAvatarUrl ?? null,
        agentDescription: args.agentDescription ?? null,
        isPlatformAgent: args.isPlatformAgent ?? false,
        chatEcosystemId: args.chatEcosystemId ?? null,
        chatEcosystemSlug: args.chatEcosystemSlug ?? null,
        chatEcosystemName: args.chatEcosystemName ?? null,
        conversationId: args.conversationId ?? prev.conversationId,
      }))
    },
    []
  )

  const closeChat = useCallback(() => {
    setState((prev) => ({
      ...prev,
      isOpen: false,
    }))
  }, [])

  const openLauncher = useCallback(() => {
    setState((prev) => ({
      ...prev,
      isOpen: false,
      launcherOpen: true,
    }))
  }, [])

  const closeLauncher = useCallback(() => {
    setState((prev) => ({
      ...prev,
      launcherOpen: false,
    }))
  }, [])

  const toggleLauncher = useCallback(() => {
    setState((prev) => ({
      ...prev,
      isOpen: false,
      launcherOpen: !prev.launcherOpen,
    }))
  }, [])

  const setConversationId = useCallback((conversationId: number | null) => {
    setState((prev) => ({ ...prev, conversationId }))
  }, [])

  const setChatEcosystemId = useCallback((chatEcosystemId: number | null) => {
    setState((prev) => ({ ...prev, chatEcosystemId }))
  }, [])

  const reset = useCallback(() => {
    setState(DEFAULT_STATE)
    try {
      sessionStorage.removeItem(STORAGE_KEY)
    } catch {
      // ignore
    }
  }, [])

  const value = useMemo<PublicSidebarChatContextValue>(
    () => ({
      state,
      openLauncher,
      closeLauncher,
      toggleLauncher,
      openChat,
      closeChat,
      setConversationId,
      setChatEcosystemId,
      reset,
    }),
    [
      state,
      openLauncher,
      closeLauncher,
      toggleLauncher,
      openChat,
      closeChat,
      setConversationId,
      setChatEcosystemId,
      reset,
    ]
  )

  return <PublicSidebarChatContext.Provider value={value}>{children}</PublicSidebarChatContext.Provider>
}

export function usePublicSidebarChat() {
  const ctx = useContext(PublicSidebarChatContext)
  if (!ctx) throw new Error('usePublicSidebarChat must be used within PublicSidebarChatProvider')
  return ctx
}

/**
 * Like usePublicSidebarChat, but returns null when no provider is mounted.
 * Use this from leaf components (floating buttons, banner actions) that can
 * reasonably render on a surface that hasn't wired up the provider. Those
 * components should gracefully no-op instead of white-screening the route.
 */
export function useOptionalPublicSidebarChat() {
  return useContext(PublicSidebarChatContext) ?? null
}


