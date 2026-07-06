import { useCallback, useEffect, useState } from 'react'
import { ConnectionState, Room, RoomEvent } from 'livekit-client'
import { api } from '../api'
/**
 * LiveKit Voice Session Hook
 *
 * Manages LiveKit voice session lifecycle:
 * - Creating sessions via API
 * - Connecting to LiveKit rooms
 * - Handling connection state
 * - Cleanup on unmount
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

/** LiveKit voice session state */
export interface LiveKitVoiceState {
  /** Whether currently connected to a room */
  isConnected: boolean
  /** Whether currently connecting */
  isConnecting: boolean
  /** Connection error if any */
  error: Error | null
  /** Current session info */
  session: VoiceSessionInfo | null
  /** LiveKit Room instance */
  room: Room | null
  /** Connect to voice session */
  connect: (agentId: number, conversationId?: number) => Promise<void>
  /** Connect to public voice session (no auth) */
  connectPublic: (agentSlug: string, ecosystemId: number, conversationId?: number) => Promise<void>
  /** Disconnect from voice session */
  disconnect: () => Promise<void>
  /** Toggle mute state */
  toggleMute: () => void
  /** Whether microphone is muted */
  isMuted: boolean
}

/** Options for the LiveKit voice hook */
export interface UseLiveKitVoiceOptions {
  /** Auto-connect when options are provided */
  autoConnect?: boolean
  /** Agent ID for auto-connect */
  agentId?: number
  /** Ecosystem ID (required for public sessions) */
  ecosystemId?: number
  /** Agent slug for public sessions */
  agentSlug?: string
  /** Whether this is a public (no-auth) session */
  isPublic?: boolean
  /** Existing conversation ID */
  conversationId?: number
  /** Extra session metadata persisted with the voice session */
  sessionMetadata?: Record<string, unknown>
  /** Callback when connected */
  onConnected?: (session: VoiceSessionInfo) => void
  /** Callback when disconnected */
  onDisconnected?: () => void
  /** Callback on error */
  onError?: (error: Error) => void
}

/**
 * Hook for managing LiveKit voice sessions.
 *
 * @example
 * ```tsx
 * function VoiceChat({ agentId }) {
 *   const {
 *     isConnected,
 *     isConnecting,
 *     connect,
 *     disconnect,
 *     toggleMute,
 *     isMuted,
 *     error,
 *   } = useLiveKitVoice({ agentId });
 *
 *   return (
 *     <button onClick={isConnected ? disconnect : () => connect(agentId)}>
 *       {isConnecting ? 'Connecting...' : isConnected ? 'Disconnect' : 'Connect'}
 *     </button>
 *   );
 * }
 * ```
 */
export function useLiveKitVoice(options: UseLiveKitVoiceOptions = {}): LiveKitVoiceState {
  const {
    autoConnect = false,
    agentId,
    ecosystemId,
    agentSlug,
    isPublic = false,
    conversationId,
    sessionMetadata,
    onConnected,
    onDisconnected,
    onError,
  } = options

  const [isConnected, setIsConnected] = useState(false)
  const [isConnecting, setIsConnecting] = useState(false)
  const [error, setError] = useState<Error | null>(null)
  const [session, setSession] = useState<VoiceSessionInfo | null>(null)
  const [room, setRoom] = useState<Room | null>(null)
  const [isMuted, setIsMuted] = useState(false)

  /**
   * Create a voice session via API
   */
  const createSession = useCallback(
    async (agentIdParam: number, conversationIdParam?: number): Promise<VoiceSessionInfo> => {
      const response = await api.post('/api/voice/livekit/sessions', {
        agent_id: agentIdParam,
        conversation_id: conversationIdParam,
        metadata: sessionMetadata,
      })
      return response.data
    },
    [sessionMetadata]
  )

  /**
   * Create a public voice session via API
   */
  const createPublicSession = useCallback(
    async (
      agentSlugParam: string,
      ecosystemIdParam: number,
      conversationIdParam?: number
    ): Promise<VoiceSessionInfo> => {
      const response = await api.post(`/api/voice/livekit/sessions/public/${agentSlugParam}`, {
        ecosystem_id: ecosystemIdParam,
        conversation_id: conversationIdParam,
        metadata: sessionMetadata,
      })
      return response.data
    },
    [sessionMetadata]
  )

  /**
   * Connect to a LiveKit room
   */
  const connectToRoom = useCallback(
    async (sessionInfo: VoiceSessionInfo): Promise<Room> => {
      const newRoom = new Room({
        adaptiveStream: true,
        dynacast: true,
        // Audio-only settings for voice chat
        videoCaptureDefaults: { resolution: undefined },
        audioCaptureDefaults: {
          noiseSuppression: true,
          echoCancellation: true,
          autoGainControl: true,
        },
      })

      // Set up event listeners
      newRoom.on(RoomEvent.Connected, () => {
        setIsConnected(true)
        setIsConnecting(false)
      })

      newRoom.on(RoomEvent.Disconnected, () => {
        setIsConnected(false)
        setSession(null)
        onDisconnected?.()
      })

      newRoom.on(RoomEvent.MediaDevicesError, (e) => {
        const mediaError = new Error(`Media device error: ${e}`)
        setError(mediaError)
        onError?.(mediaError)
      })

      newRoom.on(RoomEvent.ConnectionStateChanged, (state) => {
        if (state === ConnectionState.Disconnected) {
          setIsConnected(false)
        }
      })

      // Connect to room
      await newRoom.connect(sessionInfo.livekit_url, sessionInfo.token, {
        autoSubscribe: true,
      })

      // Enable microphone
      await newRoom.localParticipant.setMicrophoneEnabled(true)

      return newRoom
    },
    [onDisconnected, onError]
  )

  /**
   * Connect to voice session (authenticated)
   */
  const connect = useCallback(
    async (agentIdParam: number, conversationIdParam?: number) => {
      if (isConnecting || isConnected) {
        return
      }

      try {
        setIsConnecting(true)
        setError(null)

        // Create session via API
        const sessionInfo = await createSession(agentIdParam, conversationIdParam)
        setSession(sessionInfo)

        // Connect to LiveKit room
        const newRoom = await connectToRoom(sessionInfo)
        setRoom(newRoom)

        onConnected?.(sessionInfo)
      } catch (e) {
        const connectError = e instanceof Error ? e : new Error('Connection failed')
        setError(connectError)
        setIsConnecting(false)
        onError?.(connectError)
      }
    },
    [isConnecting, isConnected, createSession, connectToRoom, onConnected, onError]
  )

  /**
   * Connect to public voice session (no auth)
   */
  const connectPublic = useCallback(
    async (agentSlugParam: string, ecosystemIdParam: number, conversationIdParam?: number) => {
      if (isConnecting || isConnected) {
        return
      }

      try {
        setIsConnecting(true)
        setError(null)

        // Create public session via API
        const sessionInfo = await createPublicSession(
          agentSlugParam,
          ecosystemIdParam,
          conversationIdParam
        )
        setSession(sessionInfo)

        // Connect to LiveKit room
        const newRoom = await connectToRoom(sessionInfo)
        setRoom(newRoom)

        onConnected?.(sessionInfo)
      } catch (e) {
        const connectError = e instanceof Error ? e : new Error('Connection failed')
        setError(connectError)
        setIsConnecting(false)
        onError?.(connectError)
      }
    },
    [isConnecting, isConnected, createPublicSession, connectToRoom, onConnected, onError]
  )

  /**
   * Disconnect from voice session
   */
  const disconnect = useCallback(async () => {
    if (room) {
      await room.disconnect()
      setRoom(null)
    }
    setIsConnected(false)
    setSession(null)
    setIsMuted(false)
  }, [room])

  /**
   * Toggle microphone mute state
   */
  const toggleMute = useCallback(() => {
    if (room?.localParticipant) {
      const newMuted = !isMuted
      room.localParticipant.setMicrophoneEnabled(!newMuted)
      setIsMuted(newMuted)
    }
  }, [room, isMuted])

  // Auto-connect if options are provided
  useEffect(() => {
    if (autoConnect && agentId && !isConnected && !isConnecting) {
      if (isPublic && agentSlug && ecosystemId) {
        connectPublic(agentSlug, ecosystemId, conversationId)
      } else {
        connect(agentId, conversationId)
      }
    }
  }, [
    autoConnect,
    agentId,
    ecosystemId,
    agentSlug,
    isPublic,
    conversationId,
    isConnected,
    isConnecting,
    connect,
    connectPublic,
  ])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (room) {
        room.disconnect()
      }
    }
  }, [room])

  return {
    isConnected,
    isConnecting,
    error,
    session,
    room,
    connect,
    connectPublic,
    disconnect,
    toggleMute,
    isMuted,
  }
}

export default useLiveKitVoice
