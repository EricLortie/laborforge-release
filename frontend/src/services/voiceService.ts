import { AudioCaptureService } from './audioCaptureService'
/**
 * Real-time voice service using WebSocket and RealTimeTTS.
 * Integrates with existing ecosystem and conversation systems.
 *
 * Uses AudioCaptureService for microphone handling with AudioWorklet
 * (modern browsers) or ScriptProcessor fallback (legacy support).
 */



export interface VoiceConfig {
  conversationId: number;
  ecosystemId: number;
  agentId: number;
  agentName: string;
  /** When true, connect to WebSocket without requiring auth token */
  isPublicAgent?: boolean;
}

/** Tool usage detail from agent response */
export interface VoiceToolUsage {
  tool_name: string;
  tool_args?: Record<string, any>;
  status: 'called' | 'completed' | 'error';
  result?: any;
}

/** Processing status for granular UI feedback */
export type VoiceProcessingStatus =
  | 'idle'
  | 'stt_start'
  | 'stt_complete'
  | 'agent_thinking'
  | 'tool_call'
  | 'tool_result'
  | 'agent_generating'
  | 'tts_start'
  | 'tts_end';

export interface VoiceState {
  isConnected: boolean;
  isRecording: boolean;
  isProcessing: boolean;
  isSpeaking: boolean;
  transcript: string;
  agentResponse: string;
  error: string | null;
  audioLevel: number;
  /** Current tool usages from latest agent response */
  toolUsages: VoiceToolUsage[];
  /** Whether the agent used tools in the last response */
  hasToolUsage: boolean;
  /** Current processing status for granular UI feedback */
  processingStatus: VoiceProcessingStatus;
  /** Human-readable status message */
  statusMessage: string;
}

export interface VoiceSettings {
  enabled: boolean;
  defaultVoiceId: string;
  defaultTtsModel: string;
  defaultSttModel: string;
  providerEnabled: boolean;
  sampleRate: number;
  format: string;
}

export interface MicrophoneDevice {
  deviceId: string;
  label: string;
}

export class VoiceService {
  private ws: WebSocket | null = null;
  private mediaRecorder: MediaRecorder | null = null;
  // Modern audio capture with AudioWorklet (falls back to ScriptProcessor)
  private audioCapture: AudioCaptureService;
  private audioContext: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private microphone: MediaStreamAudioSourceNode | null = null;
  private stream: MediaStream | null = null;
  private processor: ScriptProcessorNode | null = null;
  private isRecording = false;
  private audioChunks: Blob[] = [];
  // TTS collection buffer to concatenate streamed audio frames into a single playable clip
  private ttsChunks: Blob[] = [];
  private isCollectingTts = false;
  // Queue to play TTS audio buffers sequentially
  private playbackQueue: Blob[] = [];
  private isPlaying = false;
  private preferredDeviceId: string | null = null;
  // Persistent HTMLAudioElement for wireframe avatar animation
  private audioElementRef: HTMLAudioElement | null = null;
  private audioElementCallback: ((element: HTMLAudioElement | null) => void) | null = null;
  // Flag to signal audio interruption
  private shouldInterruptAudio = false;
  // Flag to use modern AudioWorklet path
  private useModernCapture = true;
  
  private config: VoiceConfig | null = null;
  private state: VoiceState = {
    isConnected: false,
    isRecording: false,
    isProcessing: false,
    isSpeaking: false,
    transcript: "",
    agentResponse: "",
    error: null,
    audioLevel: 0,
    toolUsages: [],
    hasToolUsage: false,
    processingStatus: 'idle',
    statusMessage: '',
  };

  // Processing sound (ambient tone while agent thinks)
  private processingSoundOscillator: OscillatorNode | null = null;
  private processingSoundGain: GainNode | null = null;
  private isPlayingProcessingSound = false;
  
  // Event callbacks
  private onStateChange: ((state: VoiceState) => void) | null = null;
  private onTranscript: ((transcript: string) => void) | null = null;
  private onAgentResponse: ((response: string) => void) | null = null;
  // Optional callbacks to signal audio lifecycle for UI placeholders
  private onTtsStart: (() => void) | null = null;
  private onTtsEnd: (() => void) | null = null;
  private onError: ((error: string) => void) | null = null;
  private onAudioLevel: ((level: number) => void) | null = null;
  // Callback for tool usage updates
  private onToolUsage: ((tools: VoiceToolUsage[]) => void) | null = null;
  // Callback when processing starts (for UI feedback)
  private onProcessingStart: (() => void) | null = null;
  // Callback for granular status updates
  private onStatusChange: ((status: VoiceProcessingStatus, message: string) => void) | null = null;
  
  // Get the persistent audio element for wireframe animation
  getAudioElement(): HTMLAudioElement | null {
    return this.audioElementRef;
  }
  
  // Set callback to be notified when audio element changes
  setAudioElementCallback(callback: (element: HTMLAudioElement | null) => void): void {
    this.audioElementCallback = callback;
    // Immediately call with current element if it exists
    if (this.audioElementRef) {
      callback(this.audioElementRef);
    }
  }
  
  constructor() {
    // Initialize modern audio capture service (uses AudioWorklet with ScriptProcessor fallback)
    this.audioCapture = new AudioCaptureService({
      sampleRate: 16000,
      channelCount: 1,
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
    });
    // NOTE: AudioContext is created lazily in ensureAudioContext() to comply with
    // browser autoplay policy (must be created after user gesture)
    this.preferredDeviceId = localStorage.getItem('lf_preferred_mic') || null;
  }

  /**
   * Ensure AudioContext exists and is resumed. Must be called from user gesture.
   */
  private async ensureAudioContext(): Promise<AudioContext> {
    if (!this.audioContext) {
      this.audioContext = new (window.AudioContext || (window as any).webkitAudioContext)();
    }
    if (this.audioContext.state === 'suspended') {
      await this.audioContext.resume();
    }
    return this.audioContext;
  }

  /**
   * Start playing a soft, soothing processing sound.
   * Uses gentle filtered noise that fades in/out smoothly - similar to ChatGPT/ElevenLabs.
   */
  async startProcessingSound(): Promise<void> {
    if (this.isPlayingProcessingSound) {
      console.log('[VOICE] Processing sound already playing, skipping');
      return;
    }

    try {
      console.log('[VOICE] Starting processing sound...');
      const ctx = await this.ensureAudioContext();
      console.log('[VOICE] AudioContext state:', ctx.state, 'sampleRate:', ctx.sampleRate);

      // Create soft white noise filtered to be warm and soothing
      const bufferSize = ctx.sampleRate * 2; // 2 seconds of noise
      const noiseBuffer = ctx.createBuffer(1, bufferSize, ctx.sampleRate);
      const noiseData = noiseBuffer.getChannelData(0);

      // Generate soft noise (reduced amplitude for gentleness)
      for (let i = 0; i < bufferSize; i++) {
        noiseData[i] = (Math.random() * 2 - 1) * 0.3;
      }

      const noiseSource = ctx.createBufferSource();
      noiseSource.buffer = noiseBuffer;
      noiseSource.loop = true;

      // Low-pass filter to make it warm and soft (like a gentle "shh")
      const filter = ctx.createBiquadFilter();
      filter.type = 'lowpass';
      filter.frequency.setValueAtTime(500, ctx.currentTime); // Slightly higher for more presence
      filter.Q.setValueAtTime(0.7, ctx.currentTime);

      // Additional high-pass to remove rumble
      const highPass = ctx.createBiquadFilter();
      highPass.type = 'highpass';
      highPass.frequency.setValueAtTime(150, ctx.currentTime);

      // Gain for volume control with gentle fade-in
      // Increased volume from 0.015 to 0.08 for better audibility
      this.processingSoundGain = ctx.createGain();
      this.processingSoundGain.gain.setValueAtTime(0, ctx.currentTime);
      this.processingSoundGain.gain.linearRampToValueAtTime(0.08, ctx.currentTime + 0.3); // Faster fade-in

      // Gentle volume modulation for a "breathing" effect
      const lfo = ctx.createOscillator();
      const lfoGain = ctx.createGain();
      lfo.type = 'sine';
      lfo.frequency.setValueAtTime(0.4, ctx.currentTime); // Slightly faster breathing
      lfoGain.gain.setValueAtTime(0.02, ctx.currentTime); // More noticeable variation
      lfo.connect(lfoGain);
      lfoGain.connect(this.processingSoundGain.gain);
      lfo.start();

      // Connect the chain: noise -> highpass -> lowpass -> gain -> output
      noiseSource.connect(highPass);
      highPass.connect(filter);
      filter.connect(this.processingSoundGain);
      this.processingSoundGain.connect(ctx.destination);
      noiseSource.start();

      // Store reference for cleanup (reuse oscillator field)
      this.processingSoundOscillator = noiseSource as unknown as OscillatorNode;

      this.isPlayingProcessingSound = true;
      console.log('[VOICE] Processing sound started successfully (soft ambient)');
    } catch (e) {
      console.error('[VOICE] Failed to start processing sound:', e);
    }
  }

  /**
   * Stop the processing sound with a fade out.
   */
  stopProcessingSound(): void {
    if (!this.isPlayingProcessingSound) return;

    try {
      if (this.processingSoundGain && this.audioContext) {
        // Fade out
        this.processingSoundGain.gain.linearRampToValueAtTime(0, this.audioContext.currentTime + 0.2);
      }

      // Stop after fade
      setTimeout(() => {
        if (this.processingSoundOscillator) {
          try {
            this.processingSoundOscillator.stop();
            this.processingSoundOscillator.disconnect();
          } catch (e) {
            // Already stopped
          }
          this.processingSoundOscillator = null;
        }
        if (this.processingSoundGain) {
          try {
            this.processingSoundGain.disconnect();
          } catch (e) {
            // Already disconnected
          }
          this.processingSoundGain = null;
        }
      }, 250);

      this.isPlayingProcessingSound = false;
      console.log('[VOICE] Stopped processing sound');
    } catch (e) {
      console.warn('[VOICE] Error stopping processing sound:', e);
    }
  }
  
  async initialize(config: VoiceConfig): Promise<void> {
    this.config = config;
    
    try {
      // Connect to WebSocket using dynamic URL
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const hostname = window.location.hostname;
      const port = window.location.port;
      const baseUrl = `${protocol}//${hostname}${port ? `:${port}` : ''}`;
      
      // Route through API prefix to ensure nginx proxies WebSocket correctly
      // Build query params
      const params = new URLSearchParams();
      params.set('ecosystem', config.ecosystemId.toString());
      
      // Add public flag for public agents (allows WebSocket without auth token)
      if (config.isPublicAgent) {
        params.set('public', 'true');
      }

      // SEC-008: Auth is now handled via httpOnly cookies.
      // WebSocket connections send cookies during the HTTP upgrade handshake.
      // No need to pass token via query param - cookies are included automatically.
      
      const wsUrl = `${baseUrl}/api/voice/ws/${config.conversationId}?${params.toString()}`;
      this.ws = new WebSocket(wsUrl);
      
      this.ws.onopen = () => {
        this.updateState({ isConnected: true, error: null });
        if (process.env.NODE_ENV === 'development') {
          console.log('Voice WebSocket connected');
        }
      };

      this.ws.onmessage = (event) => {
        try {
          if (event.data instanceof Blob) {
            // Streamed audio from server
            // Best practice: play each chunk sequentially as it arrives to avoid invalid WAV concatenation artifacts
            this.enqueueAndPlay(event.data);
          } else {
            // Handle text messages
            const data = JSON.parse(event.data);
            this.handleWebSocketMessage(data);
          }
        } catch (error) {
          console.error('Error parsing WebSocket message:', error);
        }
      };

      this.ws.onerror = () => {
        this.updateState({ error: 'WebSocket connection error' });
        if (this.onError) this.onError('WebSocket connection error');
        // Don't log - this fires repeatedly during reconnection attempts
      };

      this.ws.onclose = () => {
        this.updateState({ isConnected: false });
        // Don't log - this fires repeatedly during reconnection attempts
      };
      
      // NOTE: Audio initialization is deferred to first recording attempt
      // to comply with browser autoplay policy (AudioContext must be created after user gesture)

    } catch (error) {
      this.updateState({ error: 'Failed to initialize voice service' });
      if (this.onError) this.onError('Failed to initialize voice service');
      console.error('Voice service initialization error:', error);
    }
  }
  
  private audioInitialized = false;

  private async initializeAudio(): Promise<void> {
    // Idempotent - only initialize once
    if (this.audioInitialized) return;

    try {
      if (this.useModernCapture) {
        // Use modern AudioCaptureService with AudioWorklet (falls back to ScriptProcessor internally)
        await this.audioCapture.initialize();

        // Set up audio data callback to send to WebSocket
        this.audioCapture.setOnAudioData((pcmData: ArrayBuffer) => {
          if (this.isRecording && this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(pcmData);
          }
        });

        // Set up audio level callback
        this.audioCapture.setOnAudioLevel((level: number) => {
          this.updateState({ audioLevel: level });
          if (this.onAudioLevel) this.onAudioLevel(level);
        });

        const captureState = this.audioCapture.getState();
        console.log(`Audio system initialized (${captureState.isUsingWorklet ? 'AudioWorklet' : 'ScriptProcessor fallback'})`);
        this.audioInitialized = true;
        return;
      }

      // Legacy fallback path (kept for compatibility)
      // Ensure permissions prompt occurs before enumerateDevices yields labels
      const baseAudio: MediaTrackConstraints = {
        sampleRate: 16000,
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
      } as any;

      // Attempt with preferred device first (if set)
      if (this.preferredDeviceId) {
        try {
          this.stream = await navigator.mediaDevices.getUserMedia({
            audio: { ...baseAudio, deviceId: { exact: this.preferredDeviceId } }
          });
        } catch (e) {
          // Clear invalid saved device and fall back
          this.preferredDeviceId = null;
          localStorage.removeItem('lf_preferred_mic');
        }
      }

      if (!this.stream) {
        // Fallback: request default device to obtain permission and labels
        this.stream = await navigator.mediaDevices.getUserMedia({ audio: baseAudio });
      }

      // Setup audio analysis
      this.microphone = this.audioContext!.createMediaStreamSource(this.stream);
      this.analyser = this.audioContext!.createAnalyser();
      this.analyser.fftSize = 256;
      this.analyser.smoothingTimeConstant = 0.8;
      this.microphone.connect(this.analyser);

      // Setup low-latency PCM capture via ScriptProcessor (deprecated but works broadly)
      if (!this.audioContext) {
        this.audioContext = new (window.AudioContext || (window as any).webkitAudioContext)();
      }
      this.processor = this.audioContext.createScriptProcessor(4096, 1, 1);
      this.processor.onaudioprocess = (e: AudioProcessingEvent) => {
        if (!this.isRecording || !this.ws || this.ws.readyState !== WebSocket.OPEN) return;
        const input = e.inputBuffer.getChannelData(0);
        // Convert Float32 [-1,1] to Int16 PCM
        const pcm16 = new Int16Array(input.length);
        for (let i = 0; i < input.length; i++) {
          const s = Math.max(-1, Math.min(1, input[i]));
          pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
        }
        this.ws.send(pcm16.buffer);
      };
      // Connect graph: mic -> analyser -> processor -> destination (muted)
      this.microphone.connect(this.analyser!);
      this.analyser!.connect(this.processor);
      this.processor.connect(this.audioContext!.destination);

      // Start audio level monitoring
      this.startAudioLevelMonitoring();

      console.log('Audio system initialized (legacy ScriptProcessor)');
      this.audioInitialized = true;

    } catch (error) {
      this.updateState({ error: 'Failed to access microphone' });
      if (this.onError) this.onError('Failed to access microphone');
      console.error('Audio initialization error:', error);
    }
  }
  
  private startAudioLevelMonitoring(): void {
    if (!this.analyser) return;

    // Use time-domain data for more stable input level visualization
    const dataArray = new Uint8Array(this.analyser.fftSize);

    const monitor = () => {
      if (this.analyser) {
        this.analyser.getByteTimeDomainData(dataArray);

        // RMS over time-domain signal centered at 128 (8-bit PCM)
        let sumSquares = 0;
        for (let i = 0; i < dataArray.length; i++) {
          const centered = dataArray[i] - 128; // center around 0
          sumSquares += centered * centered;
        }
        const rms = Math.sqrt(sumSquares / dataArray.length);
        const level = Math.max(0, Math.min(rms / 64, 1)); // Normalize to ~0-1 range

        this.updateState({ audioLevel: level });
        if (this.onAudioLevel) this.onAudioLevel(level);
      }

      // Always continue the loop so levels update as soon as recording starts
      requestAnimationFrame(monitor);
    };

    requestAnimationFrame(monitor);
  }
  
  /**
   * Interrupt any currently playing audio immediately.
   * Clears the playback queue and stops the current audio element.
   */
  interruptAudio(): void {
    console.log('[VOICE] Interrupting audio playback');
    
    // Set flag to stop dequeue loop
    this.shouldInterruptAudio = true;
    
    // Clear the playback queue
    this.playbackQueue = [];
    
    // Stop the audio element if playing
    if (this.audioElementRef && !this.audioElementRef.paused) {
      this.audioElementRef.pause();
      this.audioElementRef.currentTime = 0;
    }
    
    // Reset playing flag
    this.isPlaying = false;
    
    // Signal TTS end if it was playing
    if (this.isCollectingTts) {
      this.isCollectingTts = false;
      this.ttsChunks = [];
      if (this.onTtsEnd) {
        try { this.onTtsEnd(); } catch {}
      }
    }
    
    // Reset interrupt flag after a short delay
    setTimeout(() => {
      this.shouldInterruptAudio = false;
    }, 100);
  }

  async startRecording(): Promise<void> {
    // Check if already recording
    if (this.isRecording) {
      console.warn('[VOICE] Already recording');
      return;
    }

    // Ensure WebSocket is connected
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      console.warn('[VOICE] WebSocket not connected, cannot start recording. State:', this.ws?.readyState);
      this.updateState({ error: 'Voice connection not ready. Please wait...' });
      if (this.onError) this.onError('Voice connection not ready');
      return;
    }

    try {
      // INTERRUPT any currently playing audio when user starts speaking
      this.interruptAudio();

      // Initialize audio on first recording attempt (deferred from initialize() for autoplay policy)
      await this.initializeAudio();

      if (this.useModernCapture) {
        // Use modern AudioCaptureService
        await this.audioCapture.startRecording();
        this.isRecording = true;
        this.updateState({ isRecording: true, isProcessing: false, transcript: "", agentResponse: "", error: null });

        console.log('[VOICE] Started voice recording (modern capture)', {
          isUsingWorklet: this.audioCapture.getState().isUsingWorklet,
          wsState: this.ws.readyState
        });
        return;
      }

      // Legacy path
      if (!this.audioContext || !this.analyser) {
        console.warn('[VOICE] Cannot start recording - audio not initialized');
        return;
      }

      // Resume AudioContext if suspended
      if (this.audioContext.state === 'suspended') {
        console.log('[VOICE] Resuming suspended AudioContext...');
        await this.audioContext.resume();
      }

      // Ensure processor is connected
      if (!this.processor) {
        console.error('[VOICE] Audio processor not initialized');
        this.updateState({ error: 'Audio system not initialized' });
        if (this.onError) this.onError('Audio system not initialized');
        return;
      }

      this.isRecording = true;
      this.audioChunks = [];
      this.updateState({ isRecording: true, isProcessing: false, transcript: "", agentResponse: "", error: null });
      
      console.log('[VOICE] Started voice recording', {
        audioContextState: this.audioContext.state,
        wsState: this.ws.readyState,
        hasProcessor: !!this.processor,
        hasStream: !!this.stream
      });
      
    } catch (error) {
      console.error('[VOICE] Recording start error:', error);
      this.updateState({ error: 'Failed to start recording', isRecording: false });
      if (this.onError) this.onError('Failed to start recording');
    }
  }
  
  async stopRecording(): Promise<void> {
    if (!this.isRecording) return;
    this.isRecording = false;
    this.updateState({ isRecording: false, isProcessing: true, toolUsages: [], hasToolUsage: false });

    if (this.useModernCapture) {
      this.audioCapture.stopRecording();
    }

    // Signal end of utterance to backend
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: 'end_utterance' }));
    }
    console.log('Stopped voice recording');

    // Start processing sound to indicate agent is thinking
    this.startProcessingSound();

    // Notify UI that processing started
    if (this.onProcessingStart) {
      try { this.onProcessingStart(); } catch (e) { /* ignore */ }
    }
  }
  
  private async processAudioChunks(): Promise<void> { /* legacy no-op */ }
  
  private async convertToPCM(audioBlob: Blob): Promise<ArrayBuffer> {
    // Kept for compatibility; not used in ScriptProcessor path
    const arrayBuffer = await audioBlob.arrayBuffer();
    return arrayBuffer;
  }
  
  private handleWebSocketMessage(data: any): void {
    switch (data.type) {
      case 'initialized':
        console.log('Voice session initialized:', data);
        break;
        
      case 'transcript':
        // Always push transcript to UI immediately
        this.updateState({ transcript: data.text });
        console.log('[VOICE][UI] Inserting transcript into chat list:', (data.text || '').slice(0, 120));
        if (this.onTranscript) this.onTranscript(data.text);
        break;
        
      case 'agent_response':
        // Stop processing sound since we have a response
        this.stopProcessingSound();

        // Always push agent text to UI immediately
        this.updateState({ agentResponse: data.text });
        console.log('[VOICE][UI] Inserting agent response into chat list:', (data.text || '').slice(0, 120));
        if (this.onAgentResponse) this.onAgentResponse(data.text);

        // Extract and emit tool usage if present
        if (data.tool_usage_details && Array.isArray(data.tool_usage_details)) {
          const tools = data.tool_usage_details as VoiceToolUsage[];
          this.updateState({
            toolUsages: tools,
            hasToolUsage: true,
          });
          console.log('[VOICE][UI] Tool usage detected:', tools.length, 'tools');
          if (this.onToolUsage) this.onToolUsage(tools);
        } else {
          this.updateState({ toolUsages: [], hasToolUsage: false });
        }

        // Reset any previous TTS buffers; wait for tts_start/tts_end to aggregate audio cleanly
        this.isCollectingTts = false;
        this.ttsChunks = [];
        break;
        
      case 'tts_start':
        console.log('[VOICE] TTS started:', data.text);
        // Stop processing sound since TTS is starting
        this.stopProcessingSound();
        this.updateState({
          isSpeaking: true,
          processingStatus: 'tts_start',
          statusMessage: 'Speaking...'
        });
        if (this.onTtsStart) try { this.onTtsStart(); } catch {}
        if (this.onStatusChange) try { this.onStatusChange('tts_start', 'Speaking...'); } catch {}
        // Mark start; we no longer collect to concatenate. We play sequentially per chunk.
        this.isCollectingTts = true;
        this.ttsChunks = [];
        // Ensure audio context is resumed for playback
        if (this.audioContext && this.audioContext.state === 'suspended') {
          this.audioContext.resume().catch(err => {
            console.warn('[VOICE] Failed to resume AudioContext for TTS:', err);
          });
        }
        break;
        
      case 'tts_end':
        console.log('[VOICE] TTS ended');
        this.updateState({
          isProcessing: false,
          isSpeaking: false,
          processingStatus: 'tts_end',
          statusMessage: ''
        });
        if (this.onTtsEnd) try { this.onTtsEnd(); } catch {}
        if (this.onStatusChange) try { this.onStatusChange('tts_end', ''); } catch {}
        // End marker; no aggregation. Remaining queue will finish playback.
        this.ttsChunks = [];
        this.isCollectingTts = false;
        // Reset to idle after a short delay
        setTimeout(() => {
          this.updateState({ processingStatus: 'idle', statusMessage: '' });
        }, 500);
        break;

      case 'status':
        // Granular status updates for UI feedback
        const status = data.status as VoiceProcessingStatus;
        const statusMessage = data.message || '';
        console.log('[VOICE] Status update:', status, statusMessage);

        this.updateState({
          processingStatus: status,
          statusMessage: statusMessage
        });

        // Handle tool_call status - add tool to list in real-time
        if (status === 'tool_call' && data.tool_name) {
          const newTool: VoiceToolUsage = {
            tool_name: data.tool_name,
            tool_args: data.tool_args || {},
            status: 'called'
          };
          const currentTools = [...this.state.toolUsages];
          currentTools.push(newTool);
          this.updateState({
            toolUsages: currentTools,
            hasToolUsage: true
          });
          if (this.onToolUsage) this.onToolUsage(currentTools);
        }

        // Handle tool_result status - update tool status in real-time
        if (status === 'tool_result' && data.tool_name) {
          const updatedTools = this.state.toolUsages.map(tool =>
            tool.tool_name === data.tool_name
              ? { ...tool, status: 'completed' as const }
              : tool
          );
          this.updateState({ toolUsages: updatedTools });
          if (this.onToolUsage) this.onToolUsage(updatedTools);
        }

        if (this.onStatusChange) {
          try { this.onStatusChange(status, statusMessage); } catch {}
        }
        break;

      case 'error':
        this.stopProcessingSound();
        this.updateState({
          error: data.message,
          isProcessing: false,
          processingStatus: 'idle',
          statusMessage: ''
        });
        if (this.onError) this.onError(data.message);
        break;

      case 'settings':
        console.log('Voice settings:', data.settings);
        break;

      default:
        console.log('Unknown WebSocket message type:', data.type);
    }
  }
  
  private handleAudioData(audioData: Blob): void {
    // Handle received audio data (TTS output)
    this.playAudioData(audioData);
  }

  private enqueueAndPlay(audioData: Blob): void {
    this.playbackQueue.push(audioData);
    console.log('[VOICE][AUDIO] Enqueued audio chunk:', audioData.size, 'bytes', 'queueLen=', this.playbackQueue.length);
    if (!this.isPlaying) {
      this.dequeueAndPlay();
    }
  }

  private async dequeueAndPlay(): Promise<void> {
    if (this.isPlaying || this.shouldInterruptAudio) return;
    const next = this.playbackQueue.shift();
    if (!next) return;
    
    // Check interrupt flag before playing
    if (this.shouldInterruptAudio) {
      this.playbackQueue = [];
      return;
    }
    
    this.isPlaying = true;
    try {
      await this.playAudioData(next);
    } catch (e) {
      console.error('[VOICE][AUDIO] Playback error:', e);
    } finally {
      this.isPlaying = false;
      // Only continue if not interrupted
      if (this.playbackQueue.length > 0 && !this.shouldInterruptAudio) {
        void this.dequeueAndPlay();
      }
    }
  }
  
  private async playAudioData(audioData: Blob): Promise<void> {
    try {
      // Convert incoming audio (WAV/PCM) to an AudioBuffer and play
      const arrayBuffer = await audioData.arrayBuffer();

      // Ensure AudioContext is created and resumed (handles autoplay policy)
      await this.ensureAudioContext();

      // If this is clearly a WAV container, prefer HTMLAudioElement which handles more variants
      const detect = (() => {
        if (arrayBuffer.byteLength < 12) return { isWav: false, isMp3: false };
        const head = new Uint8Array(arrayBuffer.slice(0, 12));
        const ascii = Array.from(head).map(c => String.fromCharCode(c)).join('');
        const isWav = ascii.startsWith('RIFF') && ascii.substr(8, 4) === 'WAVE';
        const isID3 = ascii.startsWith('ID3');
        const u = new Uint8Array(arrayBuffer.slice(0, 2));
        const isMpegFrame = u[0] === 0xFF && (u[1] & 0xE0) === 0xE0;
        return { isWav, isMp3: isID3 || isMpegFrame };
      })();
      if ((detect as any).isWav) {
        const ok = await this.playViaHtmlAudio(arrayBuffer, 'audio/wav');
        if (ok) {
          console.log('Playing TTS audio (HTMLAudio WAV):', audioData.size, 'bytes');
          return;
        }
      }
      if ((detect as any).isMp3) {
        const ok = await this.playViaHtmlAudio(arrayBuffer, 'audio/mpeg');
        if (ok) {
          console.log('Playing TTS audio (HTMLAudio MP3):', audioData.size, 'bytes');
          return;
        }
      }

      // Prefer native decodeAudioData which handles WAV/encoded formats
      let audioBuffer: AudioBuffer | null = null;
      try {
        // Safari requires a copy of the buffer
        const bufCopy = arrayBuffer.slice(0);
        audioBuffer = await this.audioContext.decodeAudioData(bufCopy as ArrayBuffer);
      } catch (e) {
        console.warn('[VOICE][AUDIO] decodeAudioData failed, attempting WAV/PCM fallback:', e);
        // If this is a WAV container, extract PCM frames then convert
        const wav = this.tryParseWav(arrayBuffer);
        if (wav) {
        audioBuffer = await this.pcmToAudioBuffer(wav.pcm.buffer as ArrayBuffer, wav.sampleRate, wav.channels);
        } else {
          // If not WAV PCM, try browser decoder via HTMLAudioElement first
          const ok = await this.playViaHtmlAudio(arrayBuffer, 'audio/wav');
          if (ok) {
            // HTML element handled playback; skip BufferSource path
            return;
          }
          // Last resort: interpret as raw PCM16 LE
          audioBuffer = await this.pcmToAudioBuffer(arrayBuffer);
        }
      }
      
      // Play the audio and await completion to keep queue sequential
      console.log('Playing TTS audio:', audioData.size, 'bytes');
      if (audioBuffer) {
        await new Promise<void>((resolve) => {
          const source = this.audioContext!.createBufferSource();
          source.buffer = audioBuffer!;
          source.connect(this.audioContext!.destination);
          source.onended = () => {
            try { source.disconnect(); } catch {}
            resolve();
          };
          source.start();
        });
      } else {
        // As a last resort, play via HTMLAudioElement (browser decoders)
        const ok = await this.playViaHtmlAudio(arrayBuffer, 'audio/wav');
        if (!ok) {
          console.warn('[VOICE][AUDIO] HTMLAudioElement fallback failed.');
        }
      }
      
    } catch (error) {
      console.error('Error playing TTS audio:', error);
    }
  }

  private async playViaHtmlAudio(arrayBuffer: ArrayBuffer, contentType: string): Promise<boolean> {
    try {
      const blob = new Blob([arrayBuffer], { type: contentType });
      const url = URL.createObjectURL(blob);
      
      // Create or reuse persistent audio element for wireframe animation
      if (!this.audioElementRef) {
        this.audioElementRef = new Audio();
        // Notify callback if set
        if (this.audioElementCallback) {
          this.audioElementCallback(this.audioElementRef);
        }
      }
      
      const audio = this.audioElementRef;
      
      // Wait for current audio to finish if playing, or stop it if we need to play new audio
      if (!audio.paused) {
        // If audio is playing, wait for it to finish or stop it
        await new Promise<void>((resolve) => {
          const onEnded = () => {
            audio.removeEventListener('ended', onEnded);
            resolve();
          };
          audio.addEventListener('ended', onEnded);
          // Set a timeout to force stop if it takes too long
          setTimeout(() => {
            audio.removeEventListener('ended', onEnded);
            audio.pause();
            audio.currentTime = 0;
            resolve();
          }, 100);
        });
      }
      
      // Revoke old URL if exists
      if (audio.src && audio.src.startsWith('blob:')) {
        try {
          URL.revokeObjectURL(audio.src);
        } catch (e) {
          // Ignore errors
        }
      }
      
      // Reset audio state
      audio.pause();
      audio.currentTime = 0;
      audio.src = url;
      
      // Load the new audio
      await new Promise<void>((resolve, reject) => {
        const onLoadedData = () => {
          audio.removeEventListener('loadeddata', onLoadedData);
          audio.removeEventListener('error', onError);
          resolve();
        };
        
        const onError = (e: any) => {
          audio.removeEventListener('loadeddata', onLoadedData);
          audio.removeEventListener('error', onError);
          URL.revokeObjectURL(url);
          reject(e);
        };
        
        audio.addEventListener('loadeddata', onLoadedData);
        audio.addEventListener('error', onError);
        
        // Trigger load
        audio.load();
      });
      
      // Play the audio
      await new Promise<void>((resolve, reject) => {
        const cleanup = () => {
          audio.removeEventListener('ended', onEnded);
          audio.removeEventListener('error', onError);
        };
        
        const onEnded = () => {
          cleanup();
          // Don't revoke URL immediately - keep it for wireframe animation
          // URL will be revoked when next audio loads
          resolve();
        };
        
        const onError = (e: any) => {
          cleanup();
          URL.revokeObjectURL(url);
          reject(e);
        };
        
        audio.addEventListener('ended', onEnded);
        audio.addEventListener('error', onError);
        
        // Some browsers require user gesture; since this is within a user flow, attempt play
        const playPromise = audio.play();
        if (playPromise && typeof playPromise.then === 'function') {
          playPromise.catch((e: any) => { 
            // Autoplay might be blocked, but we'll still try
            console.warn('[VOICE] Audio play() promise rejected (may be autoplay policy):', e);
            // Don't reject here - let the error event handle it
          });
        }
      });
      
      console.log('[VOICE] TTS audio played successfully');
      return true;
    } catch (_) {
      return false;
    }
  }
  
  private tryParseWav(buf: ArrayBuffer): { sampleRate: number; channels: number; pcm: Int16Array } | null {
    try {
      const view = new DataView(buf);
      // Check RIFF / WAVE headers
      const riff = String.fromCharCode(view.getUint8(0), view.getUint8(1), view.getUint8(2), view.getUint8(3));
      const wave = String.fromCharCode(view.getUint8(8), view.getUint8(9), view.getUint8(10), view.getUint8(11));
      if (riff !== 'RIFF' || wave !== 'WAVE') return null;
      let offset = 12;
      let channels = 1;
      let sampleRate = 16000;
      let bitsPerSample = 16;
      let dataOffset = -1;
      let dataSize = 0;
      while (offset + 8 <= view.byteLength) {
        const id = String.fromCharCode(
          view.getUint8(offset+0), view.getUint8(offset+1), view.getUint8(offset+2), view.getUint8(offset+3)
        );
        const size = view.getUint32(offset + 4, true);
        const next = offset + 8 + size + (size % 2);
        if (id === 'fmt ') {
          const audioFormat = view.getUint16(offset + 8, true);
          channels = view.getUint16(offset + 10, true);
          sampleRate = view.getUint32(offset + 12, true);
          bitsPerSample = view.getUint16(offset + 22, true);
          if (audioFormat !== 1) {
            // Not PCM
            return null;
          }
        } else if (id === 'data') {
          dataOffset = offset + 8;
          dataSize = size;
          break;
        }
        offset = next;
      }
      if (dataOffset < 0 || dataOffset + dataSize > view.byteLength) return null;
      // Ensure even length for 16-bit samples
      if ((dataSize % 2) === 1) dataSize -= 1;
      const pcmBytes = buf.slice(dataOffset, dataOffset + dataSize);
      const pcm = new Int16Array(pcmBytes);
      return { sampleRate, channels, pcm };
    } catch (_) {
      return null;
    }
  }

  private async pcmToAudioBuffer(pcmData: ArrayBuffer, sampleRate: number = 16000, channels: number = 1): Promise<AudioBuffer> {
    // Convert PCM S16LE to AudioBuffer
    // Ensure byte length is even to avoid RangeError; if odd, drop the last byte.
    let data = pcmData;
    if ((data.byteLength % 2) === 1) {
      console.warn('[VOICE][AUDIO] Odd PCM byteLength detected, trimming last byte:', data.byteLength);
      data = data.slice(0, data.byteLength - 1);
    }
    const pcm16 = new Int16Array(data);
    const length = pcm16.length;
    const numChannels = Math.max(1, channels | 0);
    const sr = Math.max(8000, sampleRate | 0);
    // Create AudioBuffer with provided sample rate and channel count (we only fill channel 0 for mono sources)
    const audioBuffer = this.audioContext!.createBuffer(numChannels, length, sr);
    const channelData = audioBuffer.getChannelData(0);
    
    // Convert int16 to float32 (-1.0 to 1.0)
    for (let i = 0; i < length; i++) {
      channelData[i] = pcm16[i] / 32768.0;
    }
    
    return audioBuffer;
  }
  
  private updateState(updates: Partial<VoiceState>): void {
    this.state = { ...this.state, ...updates };
    if (this.onStateChange) this.onStateChange(this.state);
  }
  
  // Public methods for external control
  async getSettings(): Promise<VoiceSettings | null> {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return null;
    
    return new Promise((resolve) => {
      const timeout = setTimeout(() => resolve(null), 5000);
      
      const handler = (event: MessageEvent) => {
        try {
          const data = JSON.parse(event.data);
          if (data.type === 'settings') {
            clearTimeout(timeout);
            this.ws!.removeEventListener('message', handler);
            // Normalize backend snake_case to frontend camelCase for UI
            const s = data.settings || {};
            const normalized: VoiceSettings = {
              enabled: !!s.enabled,
              defaultVoiceId: s.default_voice_id ?? s.defaultVoiceId ?? '',
              defaultTtsModel: s.default_tts_model ?? s.defaultTtsModel ?? '',
              defaultSttModel: s.default_stt_model ?? s.defaultSttModel ?? '',
              providerEnabled: !!(s.provider_enabled ?? s.providerEnabled ?? false),
              sampleRate: s.sample_rate ?? s.sampleRate ?? 16000,
              format: s.format ?? 'pcm_s16le',
            };
            resolve(normalized);
          }
        } catch (error) {
          // Ignore parsing errors
        }
      };
      
      this.ws!.addEventListener('message', handler);
      this.ws!.send(JSON.stringify({ type: 'get_settings' }));
    });
  }
  
  async updateVoice(voiceId: string): Promise<void> {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return;
    
    this.ws.send(JSON.stringify({
      type: 'update_voice',
      voice_id: voiceId
    }));
  }

  async getMicrophones(): Promise<MicrophoneDevice[]> {
    try {
      // Ensure we have permission; without it, labels are often empty
      // If no stream exists yet, request minimal permission silently
      if (!this.stream) {
        try {
          const tmp = await navigator.mediaDevices.getUserMedia({ audio: true });
          // Stop immediately; we just wanted permission and labels
          tmp.getTracks().forEach(t => t.stop());
        } catch (_) {
          // ignore; enumerateDevices may still return entries without labels
        }
      }
      const devices = await navigator.mediaDevices.enumerateDevices();
      const audioInputs = devices.filter(d => d.kind === 'audioinput');
      const hasLabels = audioInputs.some(d => d.label && d.label.length > 0);
      const mics = audioInputs.map((d, idx) => ({
        deviceId: d.deviceId,
        label: d.label && d.label.length > 0 ? d.label : `Microphone ${idx + 1}`
      }));
      return mics;
    } catch (e) {
      console.error('Failed to enumerate devices:', e);
      return [];
    }
  }

  async setMicrophone(deviceId: string): Promise<boolean> {
    try {
      this.preferredDeviceId = deviceId;
      localStorage.setItem('lf_preferred_mic', deviceId);
      // Reinitialize stream with new device
      if (this.stream) {
        this.stream.getTracks().forEach(t => t.stop());
      }
      await this.initializeAudio();
      return true;
    } catch (e) {
      console.error('Failed to set microphone:', e);
      return false;
    }
  }
  
  disconnect(): void {
    this.isRecording = false;
    this.audioInitialized = false;

    // Clean up modern audio capture
    if (this.useModernCapture) {
      this.audioCapture.dispose();
    }

    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }

    // Legacy cleanup
    if (this.stream) {
      this.stream.getTracks().forEach(track => track.stop());
      this.stream = null;
    }

    if (this.audioContext) {
      this.audioContext.close();
      this.audioContext = null;
    }
    if (this.processor) {
      try { this.processor.disconnect(); } catch {}
      this.processor = null;
    }
    
    // Cleanup audio element
    if (this.audioElementRef) {
      if (this.audioElementRef.src && this.audioElementRef.src.startsWith('blob:')) {
        try {
          URL.revokeObjectURL(this.audioElementRef.src);
        } catch (e) {
          // Ignore errors
        }
      }
      this.audioElementRef = null;
      if (this.audioElementCallback) {
        this.audioElementCallback(null);
      }
    }
    
    // Stop processing sound if playing
    this.stopProcessingSound();

    this.updateState({
      isConnected: false,
      isRecording: false,
      isProcessing: false,
      isSpeaking: false,
      error: null,
      processingStatus: 'idle',
      statusMessage: '',
      toolUsages: [],
      hasToolUsage: false
    });
    
    console.log('Voice service disconnected');
  }
  
  // Event handler setters
  setOnStateChange(callback: (state: VoiceState) => void): void {
    this.onStateChange = callback;
  }
  
  setOnTranscript(callback: (transcript: string) => void): void {
    this.onTranscript = callback;
  }
  
  setOnAgentResponse(callback: (response: string) => void): void {
    this.onAgentResponse = callback;
  }

  setOnTtsStart(callback: () => void): void {
    this.onTtsStart = callback;
  }
  setOnTtsEnd(callback: () => void): void {
    this.onTtsEnd = callback;
  }
  
  setOnError(callback: (error: string) => void): void {
    this.onError = callback;
  }
  
  setOnAudioLevel(callback: (level: number) => void): void {
    this.onAudioLevel = callback;
  }

  setOnToolUsage(callback: (tools: VoiceToolUsage[]) => void): void {
    this.onToolUsage = callback;
  }

  setOnProcessingStart(callback: () => void): void {
    this.onProcessingStart = callback;
  }

  setOnStatusChange(callback: (status: VoiceProcessingStatus, message: string) => void): void {
    this.onStatusChange = callback;
  }

  getState(): VoiceState {
    return this.state;
  }
  
  isReady(): boolean {
    return this.state.isConnected && this.mediaRecorder !== null;
  }
}
