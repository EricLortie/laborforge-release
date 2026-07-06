import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState
} from 'react'
import {
  ElevenLabsRealTimeConfig,
  RealTimeConversationCallbacks,
  elevenLabsRealTimeService
} from '../services/elevenLabsRealTimeService'


export interface RealTimeConversationOptions {
  autoStart?: boolean
  onMessage?: (message: { type: 'user' | 'agent', content: string, timestamp: Date }) => void
  onError?: (error: string) => void
  onStatus?: (status: string) => void
}

export interface RealTimeConversationState {
  isConnected: boolean
  isConnecting: boolean
  isUserSpeaking: boolean
  isAgentSpeaking: boolean
  connectionId: string | null
  error: string | null
  audioLevel: number
  isVoiceActive: boolean
  status: string
  messages: Array<{ type: 'user' | 'agent', content: string, timestamp: Date }>
}

export const useElevenLabsRealTimeConversation = (
  conversationId: number,
  config: ElevenLabsRealTimeConfig,
  options: RealTimeConversationOptions = {}
) => {
  console.log('🎤 useElevenLabsRealTimeConversation called - conversationId:', conversationId, 'config:', config);
  const {
    autoStart = true,
    onMessage,
    onError,
    onStatus
  } = options

  const [state, setState] = useState<RealTimeConversationState>({
    isConnected: false,
    isConnecting: false,
    isUserSpeaking: false,
    isAgentSpeaking: false,
    connectionId: null,
    error: null,
    audioLevel: 0,
    isVoiceActive: false,
    status: 'Ready',
    messages: []
  })

  const audioChunksRef = useRef<ArrayBuffer[]>([])
  const isRecordingRef = useRef(false)
  const mediaRecorderRef = useRef<MediaRecorder | null>(null)

  // Callbacks for ElevenLabs service
  const callbacks: RealTimeConversationCallbacks = useMemo(() => ({
    onConnectionEstablished: (connectionId) => {
      setState(prev => ({
        ...prev,
        isConnected: true,
        isConnecting: false,
        connectionId,
        status: 'Connected',
        error: null
      }))
      onStatus?.('Connected to real-time voice chat')
    },

    onConnectionClosed: () => {
      setState(prev => ({
        ...prev,
        isConnected: false,
        isConnecting: false,
        status: 'Disconnected'
      }))
      onStatus?.('Disconnected from voice chat')
    },

    onUserStartedSpeaking: () => {
      setState(prev => ({
        ...prev,
        isUserSpeaking: true,
        status: 'User speaking...'
      }))
      onStatus?.('User started speaking')
    },

    onUserStoppedSpeaking: () => {
      setState(prev => ({
        ...prev,
        isUserSpeaking: false,
        status: 'Processing...'
      }))
      onStatus?.('User stopped speaking')
    },

    onAgentStartedSpeaking: () => {
      setState(prev => ({
        ...prev,
        isAgentSpeaking: true,
        status: 'Agent responding...'
      }))
      onStatus?.('Agent started speaking')
    },

    onAgentStoppedSpeaking: () => {
      setState(prev => ({
        ...prev,
        isAgentSpeaking: false,
        status: 'Ready'
      }))
      onStatus?.('Agent finished speaking')
    },

    onAudioLevel: (level) => {
      setState(prev => ({
        ...prev,
        audioLevel: level
      }))
    },

    onVoiceActivity: (isActive) => {
      setState(prev => ({
        ...prev,
        isVoiceActive: isActive
      }))
    },

    onError: (error) => {
      setState(prev => ({
        ...prev,
        error,
        status: 'Error'
      }))
      onError?.(error)
    },

    onTranscript: (transcript) => {
      const message = {
        type: 'user' as const,
        content: transcript,
        timestamp: new Date()
      }
      
      setState(prev => ({
        ...prev,
        messages: [...prev.messages, message]
      }))
      
      onMessage?.(message)
    },

    onAgentResponse: (response) => {
      const message = {
        type: 'agent' as const,
        content: response,
        timestamp: new Date()
      }
      
      setState(prev => ({
        ...prev,
        messages: [...prev.messages, message]
      }))
      
      onMessage?.(message)
    }
  }), [onStatus, onError, onMessage])

  // Start conversation
  const startConversation = useCallback(async () => {
    console.log('🎤 startConversation called - state:', state);
    if (state.isConnected || state.isConnecting) {
      console.log('🎤 Already connected or connecting, returning');
      return
    }

    try {
      console.log('🎤 Starting conversation with config:', config, 'conversationId:', conversationId);
      setState(prev => ({
        ...prev,
        isConnecting: true,
        status: 'Connecting...',
        error: null
      }))

      await elevenLabsRealTimeService.startConversation(config, conversationId, callbacks)
      
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to start conversation'
      setState(prev => ({
        ...prev,
        isConnecting: false,
        error: errorMessage,
        status: 'Error'
      }))
      onError?.(errorMessage)
    }
  }, [state.isConnected, state.isConnecting, config, conversationId, callbacks, onError])

  // Stop conversation
  const stopConversation = useCallback(async () => {
    if (!state.isConnected) {
      return
    }

    try {
      await elevenLabsRealTimeService.stopConversation()
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to stop conversation'
      onError?.(errorMessage)
    }
  }, [state.isConnected, onError])

  // Send text message
  const sendTextMessage = useCallback((text: string) => {
    if (!state.isConnected) {
      onError?.('Not connected to voice chat')
      return
    }

    try {
      elevenLabsRealTimeService.sendTextMessage(text)
      
      const message = {
        type: 'user' as const,
        content: text,
        timestamp: new Date()
      }
      
      setState(prev => ({
        ...prev,
        messages: [...prev.messages, message]
      }))
      
      onMessage?.(message)
      
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to send text message'
      onError?.(errorMessage)
    }
  }, [state.isConnected, onMessage, onError])

  // Start continuous audio streaming
  const startAudioStreaming = useCallback(async () => {
    if (!state.isConnected) {
      onError?.('Not connected to voice chat')
      return
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        }
      })

      const mediaRecorder = new MediaRecorder(stream, {
        mimeType: 'audio/webm;codecs=opus'
      })

      mediaRecorderRef.current = mediaRecorder
      audioChunksRef.current = []
      isRecordingRef.current = true

      mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          audioChunksRef.current.push(event.data)
          
          // Convert to ArrayBuffer and send
          event.data.arrayBuffer().then(arrayBuffer => {
            elevenLabsRealTimeService.sendAudio(arrayBuffer)
          })
        }
      }

      mediaRecorder.start(100) // Send data every 100ms
      
      setState(prev => ({
        ...prev,
        status: 'Streaming audio...'
      }))
      
    } catch (error) {
      const errorMessage = error instanceof Error ? error.message : 'Failed to start audio streaming'
      onError?.(errorMessage)
    }
  }, [state.isConnected, onError])

  // Stop audio streaming
  const stopAudioStreaming = useCallback(() => {
    if (mediaRecorderRef.current && isRecordingRef.current) {
      mediaRecorderRef.current.stop()
      isRecordingRef.current = false
      
      // Stop all tracks
      if (mediaRecorderRef.current.stream) {
        mediaRecorderRef.current.stream.getTracks().forEach(track => track.stop())
      }
      
      setState(prev => ({
        ...prev,
        status: 'Ready'
      }))
    }
  }, [])

  // Clear messages
  const clearMessages = useCallback(() => {
    setState(prev => ({
      ...prev,
      messages: []
    }))
  }, [])

  // Auto-start if enabled
  useEffect(() => {
    console.log('🎤 Auto-start check - autoStart:', autoStart, 'isConnected:', state.isConnected, 'isConnecting:', state.isConnecting);
    if (autoStart && !state.isConnected && !state.isConnecting) {
      console.log('🎤 Auto-starting conversation...');
      startConversation()
    }
  }, [autoStart, state.isConnected, state.isConnecting, startConversation])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (state.isConnected) {
        stopConversation()
      }
      if (isRecordingRef.current) {
        stopAudioStreaming()
      }
    }
  }, [])

  return {
    // State
    ...state,
    
    // Actions
    startConversation,
    stopConversation,
    sendTextMessage,
    startAudioStreaming,
    stopAudioStreaming,
    clearMessages,
    
    // Service state
    serviceState: elevenLabsRealTimeService.getState()
  }
}
