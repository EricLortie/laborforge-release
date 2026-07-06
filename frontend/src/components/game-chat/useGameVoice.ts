import { useCallback, useEffect, useRef, useState } from 'react'
import {
  VoiceService,
  type VoiceConfig,
  type VoiceProcessingStatus,
  type VoiceState,
  type VoiceToolUsage
} from '../../services/voiceService'
import { logger } from '../../utils/logger'

const log = logger.scope('useGameVoice')
/**
 * useGameVoice Hook
 *
 * React hook wrapping VoiceService for game-themed chat components.
 * Provides voice input with push-to-talk mode, audio level visualization,
 * and audio element reference for avatar animation sync.
 *
 * Phase 1: Core voice input integration
 */



/** Connection states for the voice service */
export type VoiceConnectionState =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'error'

/** Voice mode - how voice input is triggered */
export type VoiceMode = 'push-to-talk' | 'click-to-send' | 'realtime'

/** Configuration for the game voice hook */
export interface UseGameVoiceConfig {
  /** Agent ID to connect to */
  agentId: number
  /** Ecosystem ID for multi-tenant context */
  ecosystemId: number
  /** Agent name for display/logging */
  agentName: string
  /** Whether this is a public agent (no auth required) */
  isPublicAgent?: boolean
  /** Voice input mode */
  mode?: VoiceMode
  /** Conversation ID - required to connect */
  conversationId?: number | null
  /** Callback when transcript is received from STT */
  onTranscript?: (text: string) => void
  /** Callback when agent response text is received */
  onAgentResponse?: (text: string) => void
  /** Callback when TTS starts playing */
  onTtsStart?: () => void
  /** Callback when TTS finishes playing */
  onTtsEnd?: () => void
  /** Callback when tool usage is detected */
  onToolUsage?: (tools: VoiceToolUsage[]) => void
  /** Callback when processing starts (after user stops recording) */
  onProcessingStart?: () => void
  /** Callback when error occurs */
  onError?: (error: string) => void
  /** Whether voice is disabled */
  disabled?: boolean
  /** Enable auto-reconnect on connection loss (default: true) */
  autoReconnect?: boolean
  /** Maximum reconnect attempts (default: 3) */
  maxReconnectAttempts?: number
  /** Base delay between reconnect attempts in ms (default: 1000) */
  reconnectDelay?: number
  /** Callback when reconnecting */
  onReconnecting?: (attempt: number, maxAttempts: number) => void
  /** Callback when reconnect fails permanently */
  onReconnectFailed?: () => void
}

/** Return type for useGameVoice hook */
export interface UseGameVoiceReturn {
  /** Current connection state */
  connectionState: VoiceConnectionState
  /** Whether currently recording audio */
  isRecording: boolean
  /** Whether processing (STT or waiting for agent) */
  isProcessing: boolean
  /** Whether TTS audio is currently playing */
  isSpeaking: boolean
  /** Audio input level (0-1) for visualization */
  audioLevel: number
  /** Current error message if any */
  error: string | null
  /** Audio element reference for avatar animation sync */
  audioElement: HTMLAudioElement | null
  /** Current transcript from STT */
  transcript: string
  /** Current agent response text */
  agentResponse: string
  /** Current reconnect attempt (0 if not reconnecting) */
  reconnectAttempt: number
  /** Current tool usages from agent response */
  toolUsages: VoiceToolUsage[]
  /** Whether the agent used any tools */
  hasToolUsage: boolean
  /** Current processing status for granular UI feedback */
  processingStatus: VoiceProcessingStatus
  /** Human-readable status message */
  statusMessage: string

  // Actions
  /** Initialize and connect to voice service */
  connect: () => Promise<void>
  /** Disconnect from voice service */
  disconnect: () => void
  /** Start recording audio (push-to-talk: hold) */
  startRecording: () => Promise<void>
  /** Stop recording audio (push-to-talk: release) */
  stopRecording: () => Promise<void>
  /** Toggle recording state */
  toggleRecording: () => Promise<void>
  /** Interrupt any currently playing TTS audio */
  interruptSpeaking: () => void
  /** Reset state (disconnect + clear conversation) */
  reset: () => void
  /** Retry connection manually */
  retry: () => Promise<void>
  /** Clear current error */
  clearError: () => void
  /** Check if voice service is ready to use */
  isReady: boolean
}

/**
 * Hook for voice chat integration with game-themed components.
 *
 * Usage:
 * ```tsx
 * const {
 *   connectionState,
 *   isRecording,
 *   audioLevel,
 *   startRecording,
 *   stopRecording,
 * } = useGameVoice({
 *   agentId: 1,
 *   ecosystemId: 1,
 *   agentName: 'Assistant',
 *   conversationId: 123,
 *   onTranscript: (text) => addUserMessage(text),
 *   onAgentResponse: (text) => addAgentMessage(text),
 * })
 * ```
 */
export function useGameVoice({
  agentId,
  ecosystemId,
  agentName,
  isPublicAgent = false,
  mode = 'push-to-talk',
  conversationId,
  onTranscript,
  onAgentResponse,
  onTtsStart,
  onTtsEnd,
  onToolUsage,
  onProcessingStart,
  onError,
  disabled = false,
  autoReconnect = true,
  maxReconnectAttempts = 3,
  reconnectDelay = 1000,
  onReconnecting,
  onReconnectFailed,
}: UseGameVoiceConfig): UseGameVoiceReturn {
  // Connection and state
  const [connectionState, setConnectionState] = useState<VoiceConnectionState>('disconnected')
  const [isRecording, setIsRecording] = useState(false)
  const [isProcessing, setIsProcessing] = useState(false)
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [audioLevel, setAudioLevel] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [audioElement, setAudioElement] = useState<HTMLAudioElement | null>(null)
  const [transcript, setTranscript] = useState('')
  const [agentResponse, setAgentResponse] = useState('')
  const [reconnectAttempt, setReconnectAttempt] = useState(0)
  const [toolUsages, setToolUsages] = useState<VoiceToolUsage[]>([])
  const [hasToolUsage, setHasToolUsage] = useState(false)
  const [processingStatus, setProcessingStatus] = useState<VoiceProcessingStatus>('idle')
  const [statusMessage, setStatusMessage] = useState('')

  // Service refs
  const voiceServiceRef = useRef<VoiceService | null>(null)
  const isConnectingRef = useRef(false)
  const isReconnectingRef = useRef(false)
  const currentAttemptRef = useRef(0)
  const connectedConversationIdRef = useRef<number | null>(null)
  const reconnectTimeoutRef = useRef<NodeJS.Timeout | null>(null)
  const wasConnectedRef = useRef(false)
  // Track when connection was established to distinguish immediate failures from connection loss
  const connectedAtRef = useRef<number | null>(null)
  // Minimum time (ms) a connection must be active before we consider reconnecting on error
  const MIN_CONNECTED_TIME_FOR_RECONNECT = 2000

  // Callbacks refs to avoid stale closures
  const onTranscriptRef = useRef(onTranscript)
  const onAgentResponseRef = useRef(onAgentResponse)
  const onTtsStartRef = useRef(onTtsStart)
  const onTtsEndRef = useRef(onTtsEnd)
  const onToolUsageRef = useRef(onToolUsage)
  const onProcessingStartRef = useRef(onProcessingStart)
  const onErrorRef = useRef(onError)
  const onReconnectingRef = useRef(onReconnecting)
  const onReconnectFailedRef = useRef(onReconnectFailed)

  // Update refs when callbacks change
  useEffect(() => {
    onTranscriptRef.current = onTranscript
    onAgentResponseRef.current = onAgentResponse
    onTtsStartRef.current = onTtsStart
    onTtsEndRef.current = onTtsEnd
    onToolUsageRef.current = onToolUsage
    onProcessingStartRef.current = onProcessingStart
    onErrorRef.current = onError
    onReconnectingRef.current = onReconnecting
    onReconnectFailedRef.current = onReconnectFailed
  }, [onTranscript, onAgentResponse, onTtsStart, onTtsEnd, onToolUsage, onProcessingStart, onError, onReconnecting, onReconnectFailed])

  /**
   * Clear any pending reconnect timeout
   */
  const clearReconnectTimeout = useCallback(() => {
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current)
      reconnectTimeoutRef.current = null
    }
  }, [])

  /**
   * Clear error state
   */
  const clearError = useCallback(() => {
    setError(null)
    if (connectionState === 'error') {
      setConnectionState('disconnected')
    }
  }, [connectionState])

  /**
   * Disconnect from voice service and clean up
   */
  const disconnect = useCallback(() => {
    clearReconnectTimeout()
    if (voiceServiceRef.current) {
      voiceServiceRef.current.disconnect()
      voiceServiceRef.current = null
    }
    connectedConversationIdRef.current = null
    wasConnectedRef.current = false
    connectedAtRef.current = null
    setConnectionState('disconnected')
    setIsRecording(false)
    setIsProcessing(false)
    setIsSpeaking(false)
    setAudioLevel(0)
    setAudioElement(null)
    setReconnectAttempt(0)
  }, [clearReconnectTimeout])

  /**
   * Reset all state including conversation tracking
   */
  const reset = useCallback(() => {
    disconnect()
    setError(null)
    setTranscript('')
    setAgentResponse('')
  }, [disconnect])

  /**
   * Attempt to reconnect with exponential backoff
   */
  const attemptReconnect = useCallback((attempt: number) => {
    if (disabled || !conversationId || !autoReconnect) return

    // Prevent concurrent reconnection attempts
    if (isReconnectingRef.current && attempt <= currentAttemptRef.current) {
      return
    }

    // Clear any pending reconnect timeout
    if (reconnectTimeoutRef.current) {
      clearTimeout(reconnectTimeoutRef.current)
      reconnectTimeoutRef.current = null
    }

    if (attempt > maxReconnectAttempts) {
      log.warn('Max reconnect attempts reached')
      isReconnectingRef.current = false
      currentAttemptRef.current = 0
      setConnectionState('error')
      setReconnectAttempt(0)
      onReconnectFailedRef.current?.()
      return
    }

    isReconnectingRef.current = true
    currentAttemptRef.current = attempt
    setReconnectAttempt(attempt)
    setConnectionState('reconnecting')
    onReconnectingRef.current?.(attempt, maxReconnectAttempts)

    // Exponential backoff: delay * 2^(attempt-1)
    const delay = reconnectDelay * Math.pow(2, attempt - 1)
    if (process.env.NODE_ENV === 'development') {
      log.info(`Reconnecting in ${delay}ms (attempt ${attempt}/${maxReconnectAttempts})`)
    }

    reconnectTimeoutRef.current = setTimeout(async () => {
      try {
        isConnectingRef.current = true

        const voiceService = new VoiceService()
        voiceServiceRef.current = voiceService

        // Set up handlers (same as connect)
        voiceService.setOnStateChange((state: VoiceState) => {
          setIsRecording(state.isRecording)
          setIsProcessing(state.isProcessing)
          setAudioLevel(state.audioLevel)

          if (state.error) {
            // Only reconnect if we've been connected for a minimum time
            // This prevents infinite reconnect loops when initial connection fails
            const connectedLongEnough = connectedAtRef.current &&
              (Date.now() - connectedAtRef.current) >= MIN_CONNECTED_TIME_FOR_RECONNECT

            if (wasConnectedRef.current && connectedLongEnough && autoReconnect && !isReconnectingRef.current) {
              voiceServiceRef.current = null
              attemptReconnect(currentAttemptRef.current + 1)
            } else if (!isReconnectingRef.current) {
              setError(state.error)
              setConnectionState('error')
              onErrorRef.current?.(state.error)
            }
          } else if (state.isConnected) {
            wasConnectedRef.current = true
            connectedAtRef.current = Date.now()
            isReconnectingRef.current = false
            currentAttemptRef.current = 0
            setConnectionState('connected')
            setReconnectAttempt(0)
          }
        })

        voiceService.setOnTranscript((text: string) => {
          setTranscript(text)
          onTranscriptRef.current?.(text)
        })

        voiceService.setOnAgentResponse((text: string) => {
          setAgentResponse(text)
          onAgentResponseRef.current?.(text)
        })

        voiceService.setOnTtsStart(() => {
          setIsSpeaking(true)
          onTtsStartRef.current?.()
        })

        voiceService.setOnTtsEnd(() => {
          setIsSpeaking(false)
          onTtsEndRef.current?.()
        })

        voiceService.setOnToolUsage((tools: VoiceToolUsage[]) => {
          setToolUsages(tools)
          setHasToolUsage(tools.length > 0)
          onToolUsageRef.current?.(tools)
        })

        voiceService.setOnProcessingStart(() => {
          setToolUsages([])
          setHasToolUsage(false)
          setProcessingStatus('idle')
          setStatusMessage('')
          onProcessingStartRef.current?.()
        })

        voiceService.setOnStatusChange((status: VoiceProcessingStatus, message: string) => {
          setProcessingStatus(status)
          setStatusMessage(message)
        })

        voiceService.setOnAudioLevel((level: number) => {
          setAudioLevel(level)
        })

        voiceService.setOnError((err: string) => {
          // Only reconnect if we've been connected for a minimum time
          const connectedLongEnough = connectedAtRef.current &&
            (Date.now() - connectedAtRef.current) >= MIN_CONNECTED_TIME_FOR_RECONNECT

          if (wasConnectedRef.current && connectedLongEnough && autoReconnect && !isReconnectingRef.current) {
            voiceServiceRef.current = null
            attemptReconnect(currentAttemptRef.current + 1)
          } else if (!isReconnectingRef.current) {
            setError(err)
            setConnectionState('error')
            onErrorRef.current?.(err)
          }
        })

        voiceService.setAudioElementCallback((element: HTMLAudioElement | null) => {
          setAudioElement(element)
        })

        const config: VoiceConfig = {
          conversationId,
          ecosystemId,
          agentId,
          agentName,
          isPublicAgent,
        }

        await voiceService.initialize(config)
        connectedConversationIdRef.current = conversationId
        wasConnectedRef.current = true
        connectedAtRef.current = Date.now()
        setConnectionState('connected')
        setReconnectAttempt(0)
        setError(null)
      } catch (err: any) {
        log.error(`Reconnect attempt ${attempt} failed:`, err)
        voiceServiceRef.current = null
        attemptReconnect(attempt + 1)
      } finally {
        isConnectingRef.current = false
      }
    }, delay)
  }, [
    disabled,
    conversationId,
    autoReconnect,
    maxReconnectAttempts,
    reconnectDelay,
    agentId,
    ecosystemId,
    agentName,
    isPublicAgent,
  ])

  /**
   * Connect to voice service
   */
  const connect = useCallback(async () => {
    if (disabled) return
    if (!conversationId) {
      log.warn('Cannot connect without conversationId')
      return
    }
    if (isConnectingRef.current) return
    if (connectedConversationIdRef.current === conversationId && voiceServiceRef.current) {
      // Already connected to this conversation
      return
    }

    // Disconnect from previous conversation if different
    if (voiceServiceRef.current && connectedConversationIdRef.current !== conversationId) {
      disconnect()
    }

    isConnectingRef.current = true
    setConnectionState('connecting')
    setError(null)
    setReconnectAttempt(0)

    try {
      const voiceService = new VoiceService()
      voiceServiceRef.current = voiceService

      // Set up state change handler with reconnect support
      voiceService.setOnStateChange((state: VoiceState) => {
        setIsRecording(state.isRecording)
        setIsProcessing(state.isProcessing)
        setAudioLevel(state.audioLevel)

        if (state.error) {
          // Only reconnect if we've been connected for a minimum time
          // This prevents infinite reconnect loops when initial connection fails
          const connectedLongEnough = connectedAtRef.current &&
            (Date.now() - connectedAtRef.current) >= MIN_CONNECTED_TIME_FOR_RECONNECT

          if (wasConnectedRef.current && connectedLongEnough && autoReconnect && !isReconnectingRef.current) {
            voiceServiceRef.current = null
            attemptReconnect(1)
          } else if (!isReconnectingRef.current) {
            setError(state.error)
            setConnectionState('error')
            onErrorRef.current?.(state.error)
          }
        } else if (state.isConnected) {
          wasConnectedRef.current = true
          connectedAtRef.current = Date.now()
          isReconnectingRef.current = false
          currentAttemptRef.current = 0
          setConnectionState('connected')
        }
      })

      // Set up transcript handler
      voiceService.setOnTranscript((text: string) => {
        setTranscript(text)
        onTranscriptRef.current?.(text)
      })

      // Set up agent response handler
      voiceService.setOnAgentResponse((text: string) => {
        setAgentResponse(text)
        onAgentResponseRef.current?.(text)
      })

      // Set up TTS lifecycle handlers
      voiceService.setOnTtsStart(() => {
        setIsSpeaking(true)
        onTtsStartRef.current?.()
      })

      voiceService.setOnTtsEnd(() => {
        setIsSpeaking(false)
        onTtsEndRef.current?.()
      })

      // Set up tool usage handler
      voiceService.setOnToolUsage((tools: VoiceToolUsage[]) => {
        setToolUsages(tools)
        setHasToolUsage(tools.length > 0)
        onToolUsageRef.current?.(tools)
      })

      // Set up processing start handler
      voiceService.setOnProcessingStart(() => {
        // Clear previous tool usages when new processing starts
        setToolUsages([])
        setHasToolUsage(false)
        setProcessingStatus('idle')
        setStatusMessage('')
        onProcessingStartRef.current?.()
      })

      // Set up status change handler for granular UI updates
      voiceService.setOnStatusChange((status: VoiceProcessingStatus, message: string) => {
        setProcessingStatus(status)
        setStatusMessage(message)
      })

      // Set up audio level handler
      voiceService.setOnAudioLevel((level: number) => {
        setAudioLevel(level)
      })

      // Set up error handler with reconnect support
      voiceService.setOnError((err: string) => {
        // Only reconnect if we've been connected for a minimum time
        const connectedLongEnough = connectedAtRef.current &&
          (Date.now() - connectedAtRef.current) >= MIN_CONNECTED_TIME_FOR_RECONNECT

        if (wasConnectedRef.current && connectedLongEnough && autoReconnect && !isReconnectingRef.current) {
          voiceServiceRef.current = null
          attemptReconnect(1)
        } else if (!isReconnectingRef.current) {
          setError(err)
          setConnectionState('error')
          onErrorRef.current?.(err)
        }
      })

      // Set up audio element callback for avatar sync
      voiceService.setAudioElementCallback((element: HTMLAudioElement | null) => {
        setAudioElement(element)
      })

      // Initialize the voice service
      const config: VoiceConfig = {
        conversationId,
        ecosystemId,
        agentId,
        agentName,
        isPublicAgent,
      }

      await voiceService.initialize(config)
      connectedConversationIdRef.current = conversationId
      wasConnectedRef.current = true
      connectedAtRef.current = Date.now()
      setConnectionState('connected')
    } catch (err: any) {
      log.error('Failed to connect:', err)
      const errorMsg = err?.message || 'Failed to connect to voice service'
      setError(errorMsg)
      setConnectionState('error')
      onErrorRef.current?.(errorMsg)
      voiceServiceRef.current = null
    } finally {
      isConnectingRef.current = false
    }
  }, [agentId, ecosystemId, agentName, isPublicAgent, conversationId, disabled, disconnect, autoReconnect, attemptReconnect])

  /**
   * Manual retry - clears error and attempts to connect
   */
  const retry = useCallback(async () => {
    clearError()
    clearReconnectTimeout()
    setReconnectAttempt(0)
    await connect()
  }, [clearError, clearReconnectTimeout, connect])

  /**
   * Start recording audio
   */
  const startRecording = useCallback(async () => {
    if (disabled) return
    if (!voiceServiceRef.current) {
      // Try to connect first
      await connect()
      if (!voiceServiceRef.current) {
        log.warn('Cannot start recording - not connected')
        return
      }
    }
    if (isRecording) return

    try {
      await voiceServiceRef.current.startRecording()
      setIsRecording(true)
      setTranscript('')
      setAgentResponse('')
    } catch (err: any) {
      log.error('Failed to start recording:', err)
      const errorMsg = err?.message || 'Failed to start recording'
      setError(errorMsg)
      onErrorRef.current?.(errorMsg)
    }
  }, [disabled, connect, isRecording])

  /**
   * Stop recording audio
   */
  const stopRecording = useCallback(async () => {
    if (!voiceServiceRef.current) return
    if (!isRecording) return

    try {
      await voiceServiceRef.current.stopRecording()
      setIsRecording(false)
    } catch (err: any) {
      log.error('Failed to stop recording:', err)
    }
  }, [isRecording])

  /**
   * Toggle recording state
   */
  const toggleRecording = useCallback(async () => {
    if (isRecording) {
      await stopRecording()
    } else {
      await startRecording()
    }
  }, [isRecording, startRecording, stopRecording])

  /**
   * Interrupt any currently playing TTS audio
   */
  const interruptSpeaking = useCallback(() => {
    if (voiceServiceRef.current) {
      voiceServiceRef.current.interruptAudio()
      setIsSpeaking(false)
    }
  }, [])

  // Auto-connect when conversationId becomes available
  useEffect(() => {
    if (disabled) return
    if (!conversationId) return
    // Don't auto-connect if already connected to this conversation
    if (connectedConversationIdRef.current === conversationId && voiceServiceRef.current) return
    // Don't auto-connect if currently connecting or reconnecting
    if (isConnectingRef.current || isReconnectingRef.current) return

    // Auto-connect to new conversation
    connect()
  }, [conversationId, disabled, connect])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      clearReconnectTimeout()
      disconnect()
    }
  }, [disconnect, clearReconnectTimeout])

  // Compute isReady
  const isReady = connectionState === 'connected' && !!voiceServiceRef.current

  return {
    connectionState,
    isRecording,
    isProcessing,
    isSpeaking,
    audioLevel,
    error,
    audioElement,
    transcript,
    agentResponse,
    reconnectAttempt,
    toolUsages,
    hasToolUsage,
    processingStatus,
    statusMessage,

    connect,
    disconnect,
    startRecording,
    stopRecording,
    toggleRecording,
    interruptSpeaking,
    reset,
    retry,
    clearError,
    isReady,
  }
}

export default useGameVoice
