
/**
 * ElevenLabs Real-time Conversation API Service
 * Handles bidirectional audio streaming for real-time voice chat
 */

export interface ElevenLabsRealTimeConfig {
  voiceId: string
  modelId: string
  voiceSettings: {
    stability: number
    similarity_boost: number
    style?: number
    use_speaker_boost?: boolean
  }
  agentConfig: {
    prompt: string
    language?: string
    response_delay?: number
    interruption_threshold?: number
  }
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
}

export interface RealTimeConversationCallbacks {
  onConnectionEstablished?: (connectionId: string) => void
  onConnectionClosed?: () => void
  onUserStartedSpeaking?: () => void
  onUserStoppedSpeaking?: () => void
  onAgentStartedSpeaking?: () => void
  onAgentStoppedSpeaking?: () => void
  onAudioLevel?: (level: number) => void
  onVoiceActivity?: (isActive: boolean) => void
  onError?: (error: string) => void
  onTranscript?: (transcript: string) => void
  onAgentResponse?: (response: string) => void
}

export class ElevenLabsRealTimeService {
  private ws: WebSocket | null = null
  private state: RealTimeConversationState = {
    isConnected: false,
    isConnecting: false,
    isUserSpeaking: false,
    isAgentSpeaking: false,
    connectionId: null,
    error: null,
    audioLevel: 0,
    isVoiceActive: false
  }
  private callbacks: RealTimeConversationCallbacks = {}
  private audioContext: AudioContext | null = null
  private mediaStream: MediaStream | null = null
  private analyser: AnalyserNode | null = null
  private dataArray: Uint8Array | null = null
  private animationFrameId: number | null = null
  private baseUrl: string = 'wss://api.elevenlabs.io/v1/convai/conversation'

  /**
   * Start a real-time conversation
   */
  async startConversation(
    config: ElevenLabsRealTimeConfig,
    conversationId: number,
    callbacks: RealTimeConversationCallbacks = {}
  ): Promise<void> {
    console.log('🎤 ElevenLabsRealTimeService.startConversation called with:', { config, conversationId, callbacks });
    
    if (this.state.isConnected || this.state.isConnecting) {
      console.log('🎤 Conversation already active, resetting state and retrying');
      // Reset state and allow retry
      this.state.isConnected = false
      this.state.isConnecting = false
      this.state.error = null
    }

    this.callbacks = callbacks
    this.state.isConnecting = true
    this.state.error = null

    try {
      // Initialize audio context
      await this.initializeAudioContext()
      
      // Get user media
      await this.getUserMedia()
      
      // Connect to ElevenLabs Real-time API
      await this.connectToElevenLabs(config, conversationId)
      
      // Start audio monitoring
      this.startAudioMonitoring()
      
      this.state.isConnecting = false
      this.state.isConnected = true
      
      this.callbacks.onConnectionEstablished?.(this.state.connectionId!)
      
    } catch (error) {
      this.state.isConnecting = false
      this.state.error = error instanceof Error ? error.message : 'Unknown error'
      this.callbacks.onError?.(this.state.error)
      throw error
    }
  }

  /**
   * Stop the real-time conversation
   */
  async stopConversation(): Promise<void> {
    if (!this.state.isConnected) {
      return
    }

    try {
      // Stop audio monitoring
      this.stopAudioMonitoring()
      
      // Close WebSocket connection
      if (this.ws) {
        this.ws.close(1000, 'User requested disconnect')
        this.ws = null
      }
      
      // Stop media stream
      if (this.mediaStream) {
        this.mediaStream.getTracks().forEach(track => track.stop())
        this.mediaStream = null
      }
      
      // Close audio context
      if (this.audioContext && this.audioContext.state !== 'closed') {
        await this.audioContext.close()
        this.audioContext = null
      }
      
      this.state = {
        isConnected: false,
        isConnecting: false,
        isUserSpeaking: false,
        isAgentSpeaking: false,
        connectionId: null,
        error: null,
        audioLevel: 0,
        isVoiceActive: false
      }
      
      this.callbacks.onConnectionClosed?.()
      
    } catch (error) {
      console.error('Error stopping conversation:', error)
      this.state.error = error instanceof Error ? error.message : 'Error stopping conversation'
      this.callbacks.onError?.(this.state.error)
    }
  }

  /**
   * Send audio data to our backend ElevenLabs service
   */
  sendAudio(audioData: ArrayBuffer): void {
    if (!this.state.isConnected || !this.ws) {
      console.warn('Not connected to ElevenLabs backend')
      return
    }

    try {
      // Convert ArrayBuffer to base64
      const uint8Array = new Uint8Array(audioData)
      const base64 = btoa(String.fromCharCode(...uint8Array))
      
      // Send audio data to our backend
      this.ws.send(JSON.stringify({
        type: 'audio_chunk',
        data: base64
      }))
      
    } catch (error) {
      console.error('Error sending audio:', error)
      this.state.error = 'Failed to send audio data'
      this.callbacks.onError?.(this.state.error)
    }
  }

  /**
   * Send text message to our backend ElevenLabs service
   */
  sendTextMessage(text: string): void {
    if (!this.state.isConnected || !this.ws) {
      console.warn('Not connected to ElevenLabs backend')
      return
    }

    try {
      this.ws.send(JSON.stringify({
        type: 'text_message',
        text: text
      }))
      
    } catch (error) {
      console.error('Error sending text message:', error)
      this.state.error = 'Failed to send text message'
      this.callbacks.onError?.(this.state.error)
    }
  }

  /**
   * Get current conversation state
   */
  getState(): RealTimeConversationState {
    return { ...this.state }
  }

  /**
   * Initialize audio context for real-time audio processing
   */
  private async initializeAudioContext(): Promise<void> {
    try {
      const AudioContextClass = window.AudioContext || (window as any).webkitAudioContext
      if (!AudioContextClass) {
        throw new Error('AudioContext not supported in this browser')
      }

      this.audioContext = new AudioContextClass({
        sampleRate: 16000 // ElevenLabs recommended sample rate
      })

      // Resume context if suspended
      if (this.audioContext.state === 'suspended') {
        await this.audioContext.resume()
      }

    } catch (error) {
      throw new Error(`Failed to initialize audio context: ${error instanceof Error ? error.message : 'Unknown error'}`)
    }
  }

  /**
   * Get user media stream
   */
  private async getUserMedia(): Promise<void> {
    try {
      // Check if getUserMedia is available
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        throw new Error('getUserMedia is not supported in this browser or context')
      }
      
      this.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: 16000,
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        }
      })

      // Setup audio analysis
      if (this.audioContext) {
        const source = this.audioContext.createMediaStreamSource(this.mediaStream)
        this.analyser = this.audioContext.createAnalyser()
        this.analyser.fftSize = 256
        this.analyser.smoothingTimeConstant = 0.8
        
        source.connect(this.analyser)
        
        const bufferLength = this.analyser.frequencyBinCount
        this.dataArray = new Uint8Array(bufferLength)
      }

    } catch (error) {
      throw new Error(`Failed to get microphone access: ${error instanceof Error ? error.message : 'Unknown error'}`)
    }
  }

  /**
   * Connect to ElevenLabs Real-time API via our backend
   */
  private async connectToElevenLabs(config: ElevenLabsRealTimeConfig, conversationId: number): Promise<void> {
    return new Promise((resolve, reject) => {
      try {
        // Use our backend WebSocket instead of direct ElevenLabs API
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
        const host = window.location.host
        const ecosystemId = localStorage.getItem('ecosystemId') || '1'

        // SEC-008: Auth is now via httpOnly cookies - cookies are sent during WS handshake
        const wsUrl = `${protocol}//${host}/api/elevenlabs/realtime/${ecosystemId}/${conversationId}`
        console.log('🎤 WebSocket URL (cookie auth):', wsUrl)
        this.ws = new WebSocket(wsUrl)

        this.ws.onopen = () => {
          console.log('Connected to ElevenLabs Real-time API via backend')
          
          // Send start conversation message
          this.ws!.send(JSON.stringify({
            type: 'start_conversation',
            voice_id: config.voiceId,
            model_id: config.modelId,
            voice_settings: config.voiceSettings,
            agent_config: config.agentConfig
          }))
          
          // Resolve the promise to indicate connection is established
          resolve()
        }

        this.ws.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data)
            this.handleElevenLabsMessage(data)
          } catch (error) {
            console.error('Error parsing ElevenLabs message:', error)
          }
        }

        this.ws.onclose = (event) => {
          console.log('ElevenLabs connection closed:', event.code, event.reason)
          this.state.isConnected = false
          this.callbacks.onConnectionClosed?.()
        }

        this.ws.onerror = (error) => {
          console.error('ElevenLabs WebSocket error:', error)
          this.state.error = 'WebSocket connection error'
          this.callbacks.onError?.(this.state.error)
          reject(new Error('WebSocket connection failed'))
        }

        // Set up connection timeout
        setTimeout(() => {
          if (!this.state.isConnected) {
            reject(new Error('Connection timeout'))
          }
        }, 10000)

      } catch (error) {
        reject(error)
      }
    })
  }

  /**
   * Handle messages from our backend ElevenLabs service
   */
  private handleElevenLabsMessage(data: any): void {
    switch (data.type) {
      case 'connection_established':
        this.state.connectionId = data.connection_id
        this.state.isConnected = true
        this.state.isConnecting = false
        console.log('Connection established:', data.connection_id)
        this.callbacks.onConnectionEstablished?.(data.connection_id)
        break

      case 'conversation_started':
        this.state.connectionId = data.connection_id
        this.state.isConnected = true
        this.state.isConnecting = false
        console.log('Conversation started:', data.connection_id)
        this.callbacks.onConnectionEstablished?.(data.connection_id)
        break

      case 'audio_response':
        // Handle incoming audio from agent
        this.handleAgentAudio(data.data)
        break

      case 'transcript':
        // Handle transcript updates
        this.callbacks.onTranscript?.(data.text)
        break

      case 'agent_response':
        // Handle agent text response
        this.callbacks.onAgentResponse?.(data.text)
        break

      case 'user_started_speaking':
        this.state.isUserSpeaking = true
        this.callbacks.onUserStartedSpeaking?.()
        break

      case 'user_stopped_speaking':
        this.state.isUserSpeaking = false
        this.callbacks.onUserStoppedSpeaking?.()
        break

      case 'agent_started_speaking':
        this.state.isAgentSpeaking = true
        this.callbacks.onAgentStartedSpeaking?.()
        break

      case 'agent_stopped_speaking':
        this.state.isAgentSpeaking = false
        this.callbacks.onAgentStoppedSpeaking?.()
        break

      case 'error':
        this.state.error = data.error
        this.callbacks.onError?.(data.error)
        break

      default:
        console.log('Unknown backend message type:', data.type)
    }
  }

  /**
   * Handle incoming audio from agent
   */
  private handleAgentAudio(audioData: string): void {
    try {
      // Convert base64 to ArrayBuffer
      const binaryString = atob(audioData)
      const bytes = new Uint8Array(binaryString.length)
      for (let i = 0; i < binaryString.length; i++) {
        bytes[i] = binaryString.charCodeAt(i)
      }
      
      // Create audio blob and play
      const audioBlob = new Blob([bytes], { type: 'audio/mpeg' })
      const audioUrl = URL.createObjectURL(audioBlob)
      const audio = new Audio(audioUrl)
      
      audio.onended = () => {
        URL.revokeObjectURL(audioUrl)
      }
      
      audio.play().catch(error => {
        console.error('Error playing agent audio:', error)
      })
      
    } catch (error) {
      console.error('Error handling agent audio:', error)
    }
  }

  /**
   * Start audio monitoring for voice activity detection
   */
  private startAudioMonitoring(): void {
    if (!this.analyser || !this.dataArray) {
      return
    }

    const monitor = () => {
      if (!this.analyser || !this.dataArray) {
        return
      }

      this.analyser.getByteFrequencyData(this.dataArray)
      
      // Calculate audio level
      const sum = this.dataArray.reduce((acc, value) => acc + value, 0)
      const average = sum / this.dataArray.length
      const normalizedLevel = average / 255
      
      this.state.audioLevel = normalizedLevel
      this.callbacks.onAudioLevel?.(normalizedLevel)
      
      // Voice activity detection
      const isVoiceActive = normalizedLevel > 0.1
      if (isVoiceActive !== this.state.isVoiceActive) {
        this.state.isVoiceActive = isVoiceActive
        this.callbacks.onVoiceActivity?.(isVoiceActive)
      }
      
      this.animationFrameId = requestAnimationFrame(monitor)
    }
    
    monitor()
  }

  /**
   * Stop audio monitoring
   */
  private stopAudioMonitoring(): void {
    if (this.animationFrameId) {
      cancelAnimationFrame(this.animationFrameId)
      this.animationFrameId = null
    }
  }
}

// Export singleton instance
export const elevenLabsRealTimeService = new ElevenLabsRealTimeService()
