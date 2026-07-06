import React, {
  ReactNode,
  createContext,
  useCallback,
  useContext,
  useState
} from 'react'
import { LiveKitRoom, RoomAudioRenderer } from '@livekit/components-react'
import { api } from '../../api'
/**
 * LiveKit Voice Provider
 *
 * Context provider that manages LiveKit room connection and state.
 * Wraps children with LiveKitRoom from @livekit/components-react.
 *
 * @example
 * ```tsx
 * <LiveKitVoiceProvider
 *   agentId={agent.id}
 *   ecosystemId={ecosystem.id}
 *   onConnected={(session) => console.log('Connected', session)}
 * >
 *   <ChatMessages />
 *   <LiveKitVoiceButton />
 * </LiveKitVoiceProvider>
 * ```
 */



/** Voice session info returned from API */
export interface VoiceSessionInfo {
  session_id: string
  room_name: string
  token: string
  livekit_url: string
  agent_id: number
  ecosystem_id: number
  user_id?: number
  conversation_id?: number
}

/** LiveKit voice context state */
export interface LiveKitVoiceContextValue {
  /** Whether voice is connected */
  isConnected: boolean
  /** Whether currently connecting */
  isConnecting: boolean
  /** Current session info */
  session: VoiceSessionInfo | null
  /** Error message if any */
  error: string | null
  /** Connect to voice session */
  connect: () => Promise<void>
  /** Disconnect from voice session */
  disconnect: () => void
}

const LiveKitVoiceContext = createContext<LiveKitVoiceContextValue | null>(null)

/** Props for LiveKitVoiceProvider */
export interface LiveKitVoiceProviderProps {
  children: ReactNode
  /** Agent ID to connect to */
  agentId: number
  /** Ecosystem ID */
  ecosystemId: number
  /** Agent slug (for public sessions) */
  agentSlug?: string
  /** Whether to use public endpoint (no auth) */
  isPublic?: boolean
  /** Existing conversation ID */
  conversationId?: number
  /** Callback when connected */
  onConnected?: (session: VoiceSessionInfo) => void
  /** Callback when disconnected */
  onDisconnected?: () => void
  /** Callback on error */
  onError?: (error: string) => void
}

/**
 * LiveKit Voice Provider Component
 *
 * Provides voice context to child components and handles
 * LiveKit room connection/disconnection lifecycle.
 */
export function LiveKitVoiceProvider({
  children,
  agentId,
  ecosystemId,
  agentSlug,
  isPublic = false,
  conversationId,
  onConnected,
  onDisconnected,
  onError,
}: LiveKitVoiceProviderProps) {
  const [isConnected, setIsConnected] = useState(false)
  const [isConnecting, setIsConnecting] = useState(false)
  const [session, setSession] = useState<VoiceSessionInfo | null>(null)
  const [error, setError] = useState<string | null>(null)

  /**
   * Create voice session via API
   */
  const createSession = useCallback(async (): Promise<VoiceSessionInfo> => {
    if (isPublic && agentSlug) {
      // Public session endpoint
      const response = await api.post(`/api/voice/livekit/sessions/public/${agentSlug}`, {
        ecosystem_id: ecosystemId,
        conversation_id: conversationId,
      })
      return response.data
    } else {
      // Authenticated session endpoint
      const response = await api.post('/api/voice/livekit/sessions', {
        agent_id: agentId,
        conversation_id: conversationId,
      })
      return response.data
    }
  }, [agentId, ecosystemId, agentSlug, isPublic, conversationId])

  /**
   * Connect to voice session
   */
  const connect = useCallback(async () => {
    if (isConnecting || isConnected) {
      return
    }

    try {
      setIsConnecting(true)
      setError(null)

      const sessionInfo = await createSession()
      setSession(sessionInfo)
      setIsConnected(true)

      onConnected?.(sessionInfo)
    } catch (e) {
      const errorMessage = e instanceof Error ? e.message : 'Failed to create voice session'
      setError(errorMessage)
      onError?.(errorMessage)
    } finally {
      setIsConnecting(false)
    }
  }, [isConnecting, isConnected, createSession, onConnected, onError])

  /**
   * Disconnect from voice session
   */
  const disconnect = useCallback(() => {
    setSession(null)
    setIsConnected(false)
    setError(null)
    onDisconnected?.()
  }, [onDisconnected])

  /**
   * Handle room disconnection
   */
  const handleDisconnected = useCallback(() => {
    setSession(null)
    setIsConnected(false)
    onDisconnected?.()
  }, [onDisconnected])

  const contextValue: LiveKitVoiceContextValue = {
    isConnected,
    isConnecting,
    session,
    error,
    connect,
    disconnect,
  }

  // Render children without LiveKit wrapper if not connected
  if (!session) {
    return (
      <LiveKitVoiceContext.Provider value={contextValue}>
        {children}
      </LiveKitVoiceContext.Provider>
    )
  }

  // Render with LiveKit room wrapper when connected
  return (
    <LiveKitVoiceContext.Provider value={contextValue}>
      <LiveKitRoom
        serverUrl={session.livekit_url}
        token={session.token}
        connect={true}
        audio={true}
        video={false}
        onDisconnected={handleDisconnected}
        onError={(e) => {
          setError(e.message)
          onError?.(e.message)
        }}
        options={{
          adaptiveStream: true,
          dynacast: true,
          publishDefaults: {
            audioPreset: { maxBitrate: 64000 },
          },
        }}
      >
        {/* Audio renderer for playing remote audio tracks */}
        <RoomAudioRenderer />
        {children}
      </LiveKitRoom>
    </LiveKitVoiceContext.Provider>
  )
}

/**
 * Hook to access LiveKit voice context
 *
 * @throws Error if used outside of LiveKitVoiceProvider
 */
export function useLiveKitVoiceContext(): LiveKitVoiceContextValue {
  const context = useContext(LiveKitVoiceContext)
  if (!context) {
    throw new Error('useLiveKitVoiceContext must be used within a LiveKitVoiceProvider')
  }
  return context
}

export default LiveKitVoiceProvider
