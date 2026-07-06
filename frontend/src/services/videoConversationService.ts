
/**
 * Video Conversation Service
 * 
 * Handles real-time video conversation mode via WebSocket:
 * 1. User speaks (audio) → STT transcribes
 * 2. Agent generates text response
 * 3. Text → HeyGen video generation
 * 4. Return video URL
 * 
 * Similar to VoiceService but returns videos instead of audio.
 */

export interface VideoConversationConfig {
  conversationId: number;
  ecosystemId: number;
  agentId: number;
  agentName: string;
}

export interface VideoConversationState {
  isConnected: boolean;
  isRecording: boolean;
  isProcessing: boolean;
  isGeneratingVideo: boolean;
  transcript: string;
  agentText: string;
  videoId: string | null;
  videoUrl: string | null;
  videoStatus: 'queued' | 'processing' | 'completed' | 'failed' | null;
  thumbnailUrl: string | null;
  error: string | null;
  audioLevel: number;
  estimatedWaitSeconds: number | null;
}

export class VideoConversationService {
  private ws: WebSocket | null = null;
  private config: VideoConversationConfig | null = null;
  private audioContext: AudioContext | null = null;
  private mediaStream: MediaStream | null = null;
  private processor: ScriptProcessorNode | null = null;
  private isRecording = false;
  private statusPollInterval: NodeJS.Timeout | null = null;

  // Event handlers
  private onStateChange: ((state: VideoConversationState) => void) | null = null;
  private onTranscript: ((transcript: string) => void) | null = null;
  private onAgentText: ((text: string) => void) | null = null;
  private onVideoReady: ((videoUrl: string, thumbnailUrl: string | null) => void) | null = null;
  private onError: ((error: string) => void) | null = null;
  private onAudioLevel: ((level: number) => void) | null = null;

  private state: VideoConversationState = {
    isConnected: false,
    isRecording: false,
    isProcessing: false,
    isGeneratingVideo: false,
    transcript: '',
    agentText: '',
    videoId: null,
    videoUrl: null,
    videoStatus: null,
    thumbnailUrl: null,
    error: null,
    audioLevel: 0,
    estimatedWaitSeconds: null
  };

  // Set event handlers
  setOnStateChange(handler: (state: VideoConversationState) => void) {
    this.onStateChange = handler;
  }

  setOnTranscript(handler: (transcript: string) => void) {
    this.onTranscript = handler;
  }

  setOnAgentText(handler: (text: string) => void) {
    this.onAgentText = handler;
  }

  setOnVideoReady(handler: (videoUrl: string, thumbnailUrl: string | null) => void) {
    this.onVideoReady = handler;
  }

  setOnError(handler: (error: string) => void) {
    this.onError = handler;
  }

  setOnAudioLevel(handler: (level: number) => void) {
    this.onAudioLevel = handler;
  }

  private updateState(updates: Partial<VideoConversationState>) {
    this.state = { ...this.state, ...updates };
    if (this.onStateChange) {
      this.onStateChange(this.state);
    }
  }

  async initialize(config: VideoConversationConfig): Promise<void> {
    this.config = config;

    // Get auth token from localStorage
    const token = localStorage.getItem('token');
    if (!token) {
      throw new Error('No authentication token found');
    }

    // Build WebSocket URL
    const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsHost = window.location.host;
    const wsUrl = `${wsProtocol}//${wsHost}/api/video-conversation/ws/${config.conversationId}?token=${token}&ecosystem=${config.ecosystemId}`;

    // Connect WebSocket
    this.ws = new WebSocket(wsUrl);

    this.ws.onopen = () => {
      console.log('[VIDEO CONVERSATION] WebSocket connected');
      this.updateState({ isConnected: true, error: null });
    };

    this.ws.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data);
        this.handleMessage(message);
      } catch (error) {
        console.error('[VIDEO CONVERSATION] Failed to parse message:', error);
      }
    };

    this.ws.onerror = (error) => {
      console.error('[VIDEO CONVERSATION] WebSocket error:', error);
      this.updateState({ error: 'Connection error', isConnected: false });
      if (this.onError) {
        this.onError('Connection error');
      }
    };

    this.ws.onclose = () => {
      console.log('[VIDEO CONVERSATION] WebSocket closed');
      this.updateState({ isConnected: false });
      this.stopStatusPolling();
    };

    // Initialize audio context
    this.audioContext = new (window.AudioContext || (window as any).webkitAudioContext)();

    return new Promise((resolve, reject) => {
      if (!this.ws) {
        reject(new Error('WebSocket not initialized'));
        return;
      }

      const timeout = setTimeout(() => reject(new Error('Connection timeout')), 10000);
      
      this.ws.addEventListener('open', () => {
        clearTimeout(timeout);
        resolve();
      }, { once: true });

      this.ws.addEventListener('error', () => {
        clearTimeout(timeout);
        reject(new Error('Connection failed'));
      }, { once: true });
    });
  }

  private handleMessage(message: any) {
    console.log('[VIDEO CONVERSATION] Received:', message.type, message);

    switch (message.type) {
      case 'initialized':
        console.log('[VIDEO CONVERSATION] Session initialized');
        break;

      case 'status':
        if (message.status === 'transcribing') {
          this.updateState({ isProcessing: true });
        } else if (message.status === 'thinking') {
          this.updateState({ isProcessing: true });
        } else if (message.status === 'generating_video') {
          this.updateState({ isProcessing: false, isGeneratingVideo: true });
        }
        break;

      case 'transcription':
        this.updateState({ transcript: message.text, isProcessing: false });
        if (this.onTranscript) {
          this.onTranscript(message.text);
        }
        break;

      case 'agent_text':
        this.updateState({ agentText: message.text });
        if (this.onAgentText) {
          this.onAgentText(message.text);
        }
        break;

      case 'video_processing':
        this.updateState({
          isGeneratingVideo: true,
          videoId: message.video_id,
          videoStatus: message.status,
          estimatedWaitSeconds: message.estimated_wait_seconds || 120
        });
        // Start polling for status
        this.startStatusPolling(message.video_id);
        break;

      case 'video_ready':
        this.updateState({
          isGeneratingVideo: false,
          videoId: message.video_id,
          videoUrl: message.video_url,
          thumbnailUrl: message.thumbnail_url,
          videoStatus: 'completed'
        });
        this.stopStatusPolling();
        if (this.onVideoReady && message.video_url) {
          this.onVideoReady(message.video_url, message.thumbnail_url);
        }
        break;

      case 'video_status_update':
        this.updateState({
          videoStatus: message.status,
          videoUrl: message.video_url,
          thumbnailUrl: message.thumbnail_url
        });
        if (message.status === 'completed') {
          this.updateState({ isGeneratingVideo: false });
          this.stopStatusPolling();
          if (this.onVideoReady && message.video_url) {
            this.onVideoReady(message.video_url, message.thumbnail_url);
          }
        } else if (message.status === 'failed') {
          this.updateState({ isGeneratingVideo: false, error: message.error_message });
          this.stopStatusPolling();
          if (this.onError) {
            this.onError(message.error_message || 'Video generation failed');
          }
        }
        break;

      case 'error':
        this.updateState({ 
          error: message.message,
          isProcessing: false,
          isGeneratingVideo: false,
          isRecording: false
        });
        if (this.onError) {
          this.onError(message.message);
        }
        break;
    }
  }

  private startStatusPolling(videoId: string) {
    // Poll every 10 seconds
    this.statusPollInterval = setInterval(() => {
      if (this.ws && this.ws.readyState === WebSocket.OPEN) {
        this.ws.send(JSON.stringify({
          type: 'poll_video_status',
          video_id: videoId
        }));
      }
    }, 10000); // Poll every 10 seconds
  }

  private stopStatusPolling() {
    if (this.statusPollInterval) {
      clearInterval(this.statusPollInterval);
      this.statusPollInterval = null;
    }
  }

  async startRecording(): Promise<void> {
    if (this.isRecording) return;

    try {
      // Request microphone access
      this.mediaStream = await navigator.mediaDevices.getUserMedia({ 
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        } 
      });

      if (!this.audioContext) {
        this.audioContext = new (window.AudioContext || (window as any).webkitAudioContext)();
      }

      const source = this.audioContext.createMediaStreamSource(this.mediaStream);
      this.processor = this.audioContext.createScriptProcessor(4096, 1, 1);

      source.connect(this.processor);
      this.processor.connect(this.audioContext.destination);

      this.processor.onaudioprocess = (e) => {
        if (!this.isRecording || !this.ws || this.ws.readyState !== WebSocket.OPEN) return;

        const inputData = e.inputBuffer.getChannelData(0);
        
        // Calculate audio level for visualization
        let sum = 0;
        for (let i = 0; i < inputData.length; i++) {
          sum += inputData[i] * inputData[i];
        }
        const rms = Math.sqrt(sum / inputData.length);
        const audioLevel = Math.min(1, rms * 10);
        
        this.updateState({ audioLevel });
        if (this.onAudioLevel) {
          this.onAudioLevel(audioLevel);
        }

        // Convert to 16-bit PCM
        const pcmData = new Int16Array(inputData.length);
        for (let i = 0; i < inputData.length; i++) {
          const s = Math.max(-1, Math.min(1, inputData[i]));
          pcmData[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
        }

        // Send to server
        this.ws.send(pcmData.buffer);
      };

      this.isRecording = true;
      this.updateState({ isRecording: true, error: null });

    } catch (error) {
      console.error('[VIDEO CONVERSATION] Failed to start recording:', error);
      this.updateState({ error: 'Failed to access microphone' });
      if (this.onError) {
        this.onError('Failed to access microphone');
      }
      throw error;
    }
  }

  async stopRecording(): Promise<void> {
    if (!this.isRecording) return;

    this.isRecording = false;
    this.updateState({ isRecording: false, audioLevel: 0 });

    // Stop audio processing
    if (this.processor) {
      this.processor.disconnect();
      this.processor = null;
    }

    if (this.mediaStream) {
      this.mediaStream.getTracks().forEach(track => track.stop());
      this.mediaStream = null;
    }

    // Signal end of utterance to server
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: 'end_utterance' }));
    }
  }

  disconnect() {
    this.stopStatusPolling();
    
    if (this.isRecording) {
      this.stopRecording();
    }

    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }

    if (this.audioContext) {
      this.audioContext.close();
      this.audioContext = null;
    }

    this.updateState({
      isConnected: false,
      isRecording: false,
      isProcessing: false,
      isGeneratingVideo: false
    });
  }

  getState(): VideoConversationState {
    return { ...this.state };
  }
}


