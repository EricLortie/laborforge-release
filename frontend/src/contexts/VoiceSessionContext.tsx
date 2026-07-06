import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { useGameVoice } from '../components/game-chat/useGameVoice'
import { useSession } from '../components/SessionManager'
import { useToast } from '../components/ToastContext'
import { useLiveKitAudioAnalysisFromRoom } from '../hooks/useLiveKitAudioAnalysisFromRoom'
import { useLiveKitVoice } from '../hooks/useLiveKitVoice'
import type { AudioAnalysisData } from '../types/audioVisualizer'
import { buildPublicAgentChatPath } from '../utils/publicChatRoutes'

export type VoiceBackend = 'livekit' | 'websocket'
export type VoiceSurface = 'full-chat' | 'sidebar-chat' | 'inline-footer' | 'landing' | 'other'

export interface VoiceSessionRequest {
  backend: VoiceBackend
  agentId: number
  agentName: string
  conversationId: number
  conversationSlug?: string
  ecosystemId: number
  ecosystemSlug?: string
  agentSlug?: string
  agentAvatarUrl?: string | null
  isPublic: boolean
  chatPath?: string
  surface?: VoiceSurface
}

export interface VoiceEvent {
  seq: number
  text: string
}

export interface VoicePageStateSummary {
  active: boolean
  backend?: VoiceBackend
  conversationId?: number
  conversationSlug?: string
  agentName?: string
  ecosystemSlug?: string
  isPublic?: boolean
  connectionState?: string
  chatPath?: string
  surface?: VoiceSurface
}

interface VoiceSessionContextValue {
  activeSession: VoiceSessionRequest | null
  pageStateSummary?: VoicePageStateSummary
  connectionState: 'disconnected' | 'connecting' | 'connected' | 'reconnecting' | 'error'
  isConnected: boolean
  isConnecting: boolean
  isRecording: boolean
  isProcessing: boolean
  isSpeaking: boolean
  isMuted: boolean
  audioLevel: number
  error: string | null
  audioElement: HTMLAudioElement | null
  /**
   * Pre-analysed LiveKit audio data for visualizers. Null on the WebSocket
   * backend (consumers should fall back to `audioElement` there) and null
   * when no LiveKit room is connected.
   */
  liveKitAudioData: AudioAnalysisData | null
  transcript: string
  response: string
  transcriptEvent: VoiceEvent
  responseEvent: VoiceEvent
  ttsStartSeq: number
  ttsEndSeq: number
  toolUsages: ReturnType<typeof useGameVoice>['toolUsages']
  processingStatus: ReturnType<typeof useGameVoice>['processingStatus'] | 'idle'
  statusMessage: string
  isOnFullChatRoute: boolean
  startSession: (request: VoiceSessionRequest) => Promise<void>
  disconnect: (reason?: string) => Promise<void>
  retry: () => Promise<void>
  goToChat: () => void
  toggleMute: () => void
  startRecording: () => Promise<void>
  stopRecording: () => Promise<void>
  toggleRecording: () => Promise<void>
  interruptSpeaking: () => void
  matchesSession: (request: Pick<
    VoiceSessionRequest,
    'backend' | 'agentId' | 'conversationId' | 'ecosystemId' | 'isPublic'
  >) => boolean
}

const STORAGE_KEY = 'persistent_voice_session_v1'

const VoiceSessionContext = createContext<VoiceSessionContextValue | undefined>(undefined)

function safeParse<T>(raw: string | null): T | null {
  if (!raw) return null
  try {
    return JSON.parse(raw) as T
  } catch {
    return null
  }
}

function buildFallbackChatPath(session: VoiceSessionRequest): string {
  if (session.chatPath) return session.chatPath
  if (session.isPublic) {
    return buildPublicAgentChatPath(session.agentSlug)
  }
  if (session.ecosystemSlug) {
    return `/ecosystem/${session.ecosystemSlug}/chat`
  }
  return '/discover'
}

function extractTenantSlug(pathname: string): string | undefined {
  const match = pathname.match(/^\/ecosystem\/([^/]+)/)
  return match?.[1] ? decodeURIComponent(match[1]) : undefined
}

function isSameSession(
  current: VoiceSessionRequest | null,
  next: Pick<VoiceSessionRequest, 'backend' | 'agentId' | 'conversationId' | 'ecosystemId' | 'isPublic'>
): boolean {
  if (!current) return false
  return (
    current.backend === next.backend &&
    current.agentId === next.agentId &&
    current.conversationId === next.conversationId &&
    current.ecosystemId === next.ecosystemId &&
    current.isPublic === next.isPublic
  )
}

export function VoiceSessionProvider({ children }: { children: React.ReactNode }) {
  const location = useLocation()
  const navigate = useNavigate()
  const { isAuthenticated } = useSession()
  const { showToast } = useToast()
  const [activeSession, setActiveSession] = useState<VoiceSessionRequest | null>(() =>
    typeof window !== 'undefined'
      ? safeParse<VoiceSessionRequest>(window.sessionStorage.getItem(STORAGE_KEY))
      : null
  )
  const activeSessionRef = useRef(activeSession)
  const [transcriptEvent, setTranscriptEvent] = useState<VoiceEvent>({ seq: 0, text: '' })
  const [responseEvent, setResponseEvent] = useState<VoiceEvent>({ seq: 0, text: '' })
  const [ttsStartSeq, setTtsStartSeq] = useState(0)
  const [ttsEndSeq, setTtsEndSeq] = useState(0)
  const lastTranscriptRef = useRef('')
  const lastResponseRef = useRef('')
  const lastSpeakingRef = useRef(false)

  useEffect(() => {
    activeSessionRef.current = activeSession
  }, [activeSession])

  useEffect(() => {
    try {
      if (activeSession) {
        window.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(activeSession))
      } else {
        window.sessionStorage.removeItem(STORAGE_KEY)
      }
    } catch {
      // ignore storage failures
    }
  }, [activeSession])

  const websocketEnabled = activeSession?.backend === 'websocket'
  const liveKitEnabled = activeSession?.backend === 'livekit'

  // Must be referentially stable: useLiveKitVoice's createSession depends on sessionMetadata;
  // a fresh object every render was recreating `connect` and re-firing auto-connect (500 spam).
  const liveKitSessionMetadata = useMemo(
    () =>
      liveKitEnabled && activeSession
        ? {
            surface: activeSession.surface || 'other',
            chat_path: buildFallbackChatPath(activeSession),
            is_public: activeSession.isPublic,
          }
        : undefined,
    [liveKitEnabled, activeSession]
  )

  const websocketVoice = useGameVoice({
    agentId: websocketEnabled ? activeSession.agentId : 0,
    ecosystemId: websocketEnabled ? activeSession.ecosystemId : 0,
    agentName: websocketEnabled ? activeSession.agentName : 'Voice',
    isPublicAgent: websocketEnabled ? activeSession.isPublic : false,
    conversationId: websocketEnabled ? activeSession.conversationId : null,
    disabled: !websocketEnabled,
  })

  const liveKitVoice = useLiveKitVoice({
    autoConnect: liveKitEnabled,
    agentId: liveKitEnabled ? activeSession.agentId : undefined,
    ecosystemId: liveKitEnabled ? activeSession.ecosystemId : undefined,
    agentSlug: liveKitEnabled ? activeSession.agentSlug : undefined,
    isPublic: liveKitEnabled ? activeSession.isPublic : false,
    conversationId: liveKitEnabled ? activeSession.conversationId : undefined,
    sessionMetadata: liveKitSessionMetadata,
  })

  // Drive the LiveKit visualizer from the active Room. Without this, the
  // GameLiveKitVoiceModeView agent visualizer would render quiescent (no
  // audio reactivity) because LiveKit doesn't surface a single audio element
  // — RoomAudioRenderer plays directly to the device. The hook polls
  // localParticipant + remoteParticipants audio levels and shapes them into
  // the same AudioAnalysisData the visualizer expects.
  const { audioData: liveKitAudioData } = useLiveKitAudioAnalysisFromRoom(
    liveKitVoice.room,
    { showLocal: true, showRemote: true },
  )

  const clearDerivedState = useCallback(() => {
    lastTranscriptRef.current = ''
    lastResponseRef.current = ''
    lastSpeakingRef.current = false
    setTranscriptEvent({ seq: 0, text: '' })
    setResponseEvent({ seq: 0, text: '' })
    setTtsStartSeq(0)
    setTtsEndSeq(0)
  }, [])

  const disconnectCurrentTransport = useCallback(async () => {
    const session = activeSessionRef.current
    if (!session) return
    if (session.backend === 'livekit') {
      await liveKitVoice.disconnect()
      return
    }
    websocketVoice.disconnect()
  }, [liveKitVoice, websocketVoice])

  const disconnect = useCallback(
    async (reason?: string) => {
      setActiveSession(null)
      clearDerivedState()
      await disconnectCurrentTransport()
      if (reason) {
        showToast(reason, 'info')
      }
    },
    [clearDerivedState, disconnectCurrentTransport, showToast]
  )

  useEffect(() => {
    if (!websocketEnabled) {
      lastTranscriptRef.current = ''
      lastResponseRef.current = ''
      lastSpeakingRef.current = false
      return
    }

    const nextTranscript = websocketVoice.transcript.trim()
    if (nextTranscript && nextTranscript !== lastTranscriptRef.current) {
      lastTranscriptRef.current = nextTranscript
      setTranscriptEvent((prev) => ({ seq: prev.seq + 1, text: nextTranscript }))
    }
  }, [websocketEnabled, websocketVoice.transcript])

  useEffect(() => {
    if (!websocketEnabled) {
      lastResponseRef.current = ''
      return
    }

    const nextResponse = websocketVoice.agentResponse.trim()
    if (nextResponse && nextResponse !== lastResponseRef.current) {
      lastResponseRef.current = nextResponse
      setResponseEvent((prev) => ({ seq: prev.seq + 1, text: nextResponse }))
    }
  }, [websocketEnabled, websocketVoice.agentResponse])

  useEffect(() => {
    if (!websocketEnabled) {
      lastSpeakingRef.current = false
      return
    }

    if (!lastSpeakingRef.current && websocketVoice.isSpeaking) {
      setTtsStartSeq((prev) => prev + 1)
    }
    if (lastSpeakingRef.current && !websocketVoice.isSpeaking) {
      setTtsEndSeq((prev) => prev + 1)
    }
    lastSpeakingRef.current = websocketVoice.isSpeaking
  }, [websocketEnabled, websocketVoice.isSpeaking])

  useEffect(() => {
    const session = activeSession
    if (!session) return

    const pathname = location.pathname
    const onTenantRoute = pathname.startsWith('/ecosystem/')
    const tenantSlug = extractTenantSlug(pathname)

    if (session.isPublic && onTenantRoute) {
      void disconnect('Voice session ended because you moved into an authenticated workspace.')
      return
    }

    if (!session.isPublic && !onTenantRoute) {
      void disconnect('Voice session ended because you left the workspace.')
      return
    }

    if (!session.isPublic && session.ecosystemSlug && tenantSlug && tenantSlug !== session.ecosystemSlug) {
      void disconnect('Voice session ended because you switched ecosystems.')
      return
    }

    if (!session.isPublic && !isAuthenticated) {
      void disconnect('Voice session ended because your authenticated workspace is no longer available.')
    }
  }, [activeSession, disconnect, isAuthenticated, location.pathname])

  const startSession = useCallback(
    async (request: VoiceSessionRequest) => {
      const nextSession: VoiceSessionRequest = {
        ...request,
        chatPath: buildFallbackChatPath(request),
        surface: request.surface || 'other',
      }
      const currentSession = activeSessionRef.current
      const sameSession = isSameSession(currentSession, nextSession)

      if (!sameSession && currentSession) {
        await disconnectCurrentTransport()
        clearDerivedState()
      }

      setActiveSession(nextSession)

      if (!sameSession) {
        return
      }

      if (nextSession.backend === 'livekit' && !liveKitVoice.isConnected && !liveKitVoice.isConnecting) {
        if (nextSession.isPublic && nextSession.agentSlug) {
          await liveKitVoice.connectPublic(
            nextSession.agentSlug,
            nextSession.ecosystemId,
            nextSession.conversationId
          )
        } else {
          await liveKitVoice.connect(nextSession.agentId, nextSession.conversationId)
        }
        return
      }

      if (nextSession.backend === 'websocket') {
        if (websocketVoice.connectionState === 'error') {
          await websocketVoice.retry()
        } else if (websocketVoice.connectionState === 'disconnected') {
          await websocketVoice.connect()
        }
      }
    },
    [
      clearDerivedState,
      disconnectCurrentTransport,
      liveKitVoice,
      websocketVoice,
    ]
  )

  const retry = useCallback(async () => {
    const session = activeSessionRef.current
    if (!session) return
    if (session.backend === 'livekit') {
      await startSession(session)
      return
    }
    await websocketVoice.retry()
  }, [startSession, websocketVoice.retry])

  // Depend on connection state and stable connect — not the whole `websocketVoice` object (new each render)
  // and never auto-retry on 'error' (previously: effect + error + unstable deps = retry() every frame → 500 spam).
  const wsState = websocketVoice.connectionState
  const wsConnect = websocketVoice.connect
  useEffect(() => {
    if (!activeSession || activeSession.backend !== 'websocket') return
    if (wsState === 'connected' || wsState === 'connecting' || wsState === 'reconnecting') return
    if (wsState === 'error') return
    if (wsState === 'disconnected') {
      void wsConnect()
    }
  }, [activeSession, wsState, wsConnect])

  const goToChat = useCallback(() => {
    const session = activeSessionRef.current
    if (!session) return
    navigate(buildFallbackChatPath(session))
  }, [navigate])

  const matchesSession = useCallback(
    (
      request: Pick<
        VoiceSessionRequest,
        'backend' | 'agentId' | 'conversationId' | 'ecosystemId' | 'isPublic'
      >
    ) => isSameSession(activeSessionRef.current, request),
    []
  )

  const connectionState: VoiceSessionContextValue['connectionState'] = liveKitEnabled
    ? liveKitVoice.error
      ? 'error'
      : liveKitVoice.isConnecting
        ? 'connecting'
        : liveKitVoice.isConnected
          ? 'connected'
          : 'disconnected'
    : websocketEnabled
      ? websocketVoice.connectionState
      : 'disconnected'

  const isOnFullChatRoute = useMemo(() => {
    if (!activeSession) return false
    return buildFallbackChatPath(activeSession) === `${location.pathname}${location.search}`
  }, [activeSession, location.pathname, location.search])

  const pageStateSummary = useMemo<VoicePageStateSummary | undefined>(() => {
    if (!activeSession) return undefined
    return {
      active: true,
      backend: activeSession.backend,
      conversationId: activeSession.conversationId,
      conversationSlug: activeSession.conversationSlug,
      agentName: activeSession.agentName,
      ecosystemSlug: activeSession.ecosystemSlug,
      isPublic: activeSession.isPublic,
      connectionState,
      chatPath: buildFallbackChatPath(activeSession),
      surface: activeSession.surface,
    }
  }, [activeSession, connectionState])

  const value = useMemo<VoiceSessionContextValue>(
    () => ({
      activeSession,
      pageStateSummary,
      connectionState,
      isConnected: liveKitEnabled ? liveKitVoice.isConnected : websocketEnabled ? websocketVoice.connectionState === 'connected' : false,
      isConnecting: liveKitEnabled ? liveKitVoice.isConnecting : websocketEnabled ? websocketVoice.connectionState === 'connecting' || websocketVoice.connectionState === 'reconnecting' : false,
      isRecording: websocketEnabled ? websocketVoice.isRecording : false,
      isProcessing: websocketEnabled ? websocketVoice.isProcessing : false,
      isSpeaking: websocketEnabled ? websocketVoice.isSpeaking : false,
      isMuted: liveKitEnabled ? liveKitVoice.isMuted : false,
      audioLevel: websocketEnabled ? websocketVoice.audioLevel : 0,
      error: liveKitEnabled ? liveKitVoice.error?.message || null : websocketEnabled ? websocketVoice.error : null,
      audioElement: websocketEnabled ? websocketVoice.audioElement : null,
      liveKitAudioData: liveKitEnabled ? liveKitAudioData : null,
      transcript: websocketEnabled ? websocketVoice.transcript : '',
      response: websocketEnabled ? websocketVoice.agentResponse : '',
      transcriptEvent,
      responseEvent,
      ttsStartSeq,
      ttsEndSeq,
      toolUsages: websocketEnabled ? websocketVoice.toolUsages : [],
      processingStatus: websocketEnabled ? websocketVoice.processingStatus : 'idle',
      statusMessage: websocketEnabled ? websocketVoice.statusMessage : '',
      isOnFullChatRoute,
      startSession,
      disconnect,
      retry,
      goToChat,
      toggleMute: () => {
        if (liveKitEnabled) {
          liveKitVoice.toggleMute()
        }
      },
      startRecording: async () => {
        if (websocketEnabled) {
          await websocketVoice.startRecording()
        }
      },
      stopRecording: async () => {
        if (websocketEnabled) {
          await websocketVoice.stopRecording()
        }
      },
      toggleRecording: async () => {
        if (websocketEnabled) {
          await websocketVoice.toggleRecording()
        }
      },
      interruptSpeaking: () => {
        if (websocketEnabled) {
          websocketVoice.interruptSpeaking()
        }
      },
      matchesSession,
    }),
    [
      activeSession,
      connectionState,
      disconnect,
      goToChat,
      isOnFullChatRoute,
      liveKitAudioData,
      liveKitEnabled,
      liveKitVoice,
      matchesSession,
      pageStateSummary,
      responseEvent,
      retry,
      startSession,
      transcriptEvent,
      ttsEndSeq,
      ttsStartSeq,
      websocketEnabled,
      websocketVoice,
    ]
  )

  return <VoiceSessionContext.Provider value={value}>{children}</VoiceSessionContext.Provider>
}

export function useVoiceSession(): VoiceSessionContextValue {
  const context = useContext(VoiceSessionContext)
  if (!context) {
    throw new Error('useVoiceSession must be used within VoiceSessionProvider')
  }
  return context
}
