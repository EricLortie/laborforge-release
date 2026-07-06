
/**
 * Audio Capture Service
 *
 * Handles microphone audio capture with AudioWorklet (modern browsers)
 * and ScriptProcessor fallback (legacy support).
 *
 * AudioWorklet runs in a dedicated audio thread, preventing UI updates
 * from causing audio glitches - critical for real-time voice chat.
 */

export interface AudioCaptureConfig {
  sampleRate?: number;
  channelCount?: number;
  echoCancellation?: boolean;
  noiseSuppression?: boolean;
  autoGainControl?: boolean;
}

export interface AudioCaptureState {
  isInitialized: boolean;
  isRecording: boolean;
  isUsingWorklet: boolean;
  error: string | null;
  audioLevel: number;
}

export type AudioDataCallback = (pcmData: ArrayBuffer) => void;
export type AudioLevelCallback = (level: number) => void;

const DEFAULT_CONFIG: Required<AudioCaptureConfig> = {
  sampleRate: 16000,
  channelCount: 1,
  echoCancellation: true,
  noiseSuppression: true,
  autoGainControl: true,
};

export class AudioCaptureService {
  private audioContext: AudioContext | null = null;
  private mediaStream: MediaStream | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;
  private analyserNode: AnalyserNode | null = null;
  private workletNode: AudioWorkletNode | null = null;
  private scriptProcessor: ScriptProcessorNode | null = null;

  private config: Required<AudioCaptureConfig>;
  private state: AudioCaptureState = {
    isInitialized: false,
    isRecording: false,
    isUsingWorklet: false,
    error: null,
    audioLevel: 0,
  };

  private onAudioData: AudioDataCallback | null = null;
  private onAudioLevel: AudioLevelCallback | null = null;
  private levelMonitorId: number | null = null;

  constructor(config: AudioCaptureConfig = {}) {
    this.config = { ...DEFAULT_CONFIG, ...config };
  }

  /**
   * Initialize audio context and request microphone access
   */
  async initialize(): Promise<void> {
    if (this.state.isInitialized) {
      return;
    }

    try {
      // Create AudioContext
      const AudioContextClass =
        window.AudioContext || (window as any).webkitAudioContext;
      if (!AudioContextClass) {
        throw new Error('AudioContext not supported in this browser');
      }

      this.audioContext = new AudioContextClass({
        sampleRate: this.config.sampleRate,
      });

      // Resume if suspended (autoplay policy)
      if (this.audioContext.state === 'suspended') {
        await this.audioContext.resume();
      }

      // Request microphone access
      this.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          sampleRate: this.config.sampleRate,
          channelCount: this.config.channelCount,
          echoCancellation: this.config.echoCancellation,
          noiseSuppression: this.config.noiseSuppression,
          autoGainControl: this.config.autoGainControl,
        } as MediaTrackConstraints,
      });

      // Create source node from microphone stream
      this.sourceNode = this.audioContext.createMediaStreamSource(
        this.mediaStream
      );

      // Create analyser for audio level monitoring
      this.analyserNode = this.audioContext.createAnalyser();
      this.analyserNode.fftSize = 256;
      this.analyserNode.smoothingTimeConstant = 0.8;
      this.sourceNode.connect(this.analyserNode);

      // Try AudioWorklet first, fallback to ScriptProcessor
      const workletLoaded = await this.tryInitializeWorklet();

      if (!workletLoaded) {
        console.warn(
          '[AudioCapture] AudioWorklet not available, using ScriptProcessor fallback'
        );
        this.initializeScriptProcessor();
      }

      this.state.isInitialized = true;
      this.state.isUsingWorklet = workletLoaded;
      this.state.error = null;

      console.log(
        `[AudioCapture] Initialized with ${workletLoaded ? 'AudioWorklet' : 'ScriptProcessor'}`
      );
    } catch (error) {
      this.state.error =
        error instanceof Error ? error.message : 'Failed to initialize audio';
      console.error('[AudioCapture] Initialization error:', error);
      throw error;
    }
  }

  /**
   * Try to load AudioWorklet processor
   */
  private async tryInitializeWorklet(): Promise<boolean> {
    if (!this.audioContext || !this.sourceNode) return false;

    try {
      // Check if AudioWorklet is supported
      if (!this.audioContext.audioWorklet) {
        return false;
      }

      // Load the worklet module
      await this.audioContext.audioWorklet.addModule(
        '/audio-worklet-processor.js'
      );

      // Create worklet node
      this.workletNode = new AudioWorkletNode(
        this.audioContext,
        'pcm-worklet-processor'
      );

      // Handle PCM data from worklet
      this.workletNode.port.onmessage = (event) => {
        if (event.data.type === 'pcm' && this.onAudioData) {
          this.onAudioData(event.data.data);
        }
      };

      // Connect: source -> analyser -> worklet -> destination (muted)
      this.analyserNode!.connect(this.workletNode);
      this.workletNode.connect(this.audioContext.destination);

      return true;
    } catch (error) {
      console.warn('[AudioCapture] AudioWorklet load failed:', error);
      return false;
    }
  }

  /**
   * Initialize ScriptProcessor fallback
   */
  private initializeScriptProcessor(): void {
    if (!this.audioContext || !this.analyserNode) return;

    // Create script processor (deprecated but widely supported)
    this.scriptProcessor = this.audioContext.createScriptProcessor(4096, 1, 1);

    this.scriptProcessor.onaudioprocess = (event: AudioProcessingEvent) => {
      if (!this.state.isRecording || !this.onAudioData) return;

      const input = event.inputBuffer.getChannelData(0);

      // Convert Float32 [-1, 1] to Int16 PCM
      const pcm16 = new Int16Array(input.length);
      for (let i = 0; i < input.length; i++) {
        const sample = Math.max(-1, Math.min(1, input[i]));
        pcm16[i] = sample < 0 ? sample * 0x8000 : sample * 0x7fff;
      }

      this.onAudioData(pcm16.buffer);
    };

    // Connect: analyser -> processor -> destination
    this.analyserNode.connect(this.scriptProcessor);
    this.scriptProcessor.connect(this.audioContext.destination);
  }

  /**
   * Start recording audio
   */
  async startRecording(): Promise<void> {
    if (!this.state.isInitialized) {
      await this.initialize();
    }

    if (this.state.isRecording) {
      return;
    }

    // Resume context if suspended
    if (this.audioContext?.state === 'suspended') {
      await this.audioContext.resume();
    }

    this.state.isRecording = true;

    // Tell worklet to start capturing
    if (this.workletNode) {
      this.workletNode.port.postMessage({ type: 'start' });
    }

    // Start level monitoring
    this.startLevelMonitoring();

    console.log('[AudioCapture] Recording started');
  }

  /**
   * Stop recording audio
   */
  stopRecording(): void {
    if (!this.state.isRecording) {
      return;
    }

    this.state.isRecording = false;

    // Tell worklet to stop
    if (this.workletNode) {
      this.workletNode.port.postMessage({ type: 'stop' });
    }

    // Stop level monitoring
    this.stopLevelMonitoring();

    console.log('[AudioCapture] Recording stopped');
  }

  /**
   * Start audio level monitoring
   */
  private startLevelMonitoring(): void {
    if (!this.analyserNode) return;

    const dataArray = new Uint8Array(this.analyserNode.fftSize);

    const monitor = () => {
      if (!this.analyserNode) return;

      this.analyserNode.getByteTimeDomainData(dataArray);

      // Calculate RMS level
      let sumSquares = 0;
      for (let i = 0; i < dataArray.length; i++) {
        const centered = dataArray[i] - 128;
        sumSquares += centered * centered;
      }
      const rms = Math.sqrt(sumSquares / dataArray.length);
      const level = Math.max(0, Math.min(rms / 64, 1));

      this.state.audioLevel = level;
      if (this.onAudioLevel) {
        this.onAudioLevel(level);
      }

      this.levelMonitorId = requestAnimationFrame(monitor);
    };

    monitor();
  }

  /**
   * Stop audio level monitoring
   */
  private stopLevelMonitoring(): void {
    if (this.levelMonitorId !== null) {
      cancelAnimationFrame(this.levelMonitorId);
      this.levelMonitorId = null;
    }
  }

  /**
   * Set callback for audio data
   */
  setOnAudioData(callback: AudioDataCallback | null): void {
    this.onAudioData = callback;
  }

  /**
   * Set callback for audio level updates
   */
  setOnAudioLevel(callback: AudioLevelCallback | null): void {
    this.onAudioLevel = callback;
  }

  /**
   * Get available microphone devices
   */
  async getMicrophones(): Promise<MediaDeviceInfo[]> {
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      return devices.filter((d) => d.kind === 'audioinput');
    } catch (error) {
      console.error('[AudioCapture] Failed to enumerate devices:', error);
      return [];
    }
  }

  /**
   * Switch to a specific microphone device
   */
  async setMicrophone(deviceId: string): Promise<boolean> {
    try {
      // Stop current stream
      if (this.mediaStream) {
        this.mediaStream.getTracks().forEach((t) => t.stop());
      }

      // Get new stream with specific device
      this.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          deviceId: { exact: deviceId },
          sampleRate: this.config.sampleRate,
          channelCount: this.config.channelCount,
          echoCancellation: this.config.echoCancellation,
          noiseSuppression: this.config.noiseSuppression,
          autoGainControl: this.config.autoGainControl,
        } as MediaTrackConstraints,
      });

      // Reconnect source node
      if (this.audioContext && this.analyserNode) {
        if (this.sourceNode) {
          this.sourceNode.disconnect();
        }
        this.sourceNode = this.audioContext.createMediaStreamSource(
          this.mediaStream
        );
        this.sourceNode.connect(this.analyserNode);
      }

      // Save preference
      localStorage.setItem('lf_preferred_mic', deviceId);
      return true;
    } catch (error) {
      console.error('[AudioCapture] Failed to set microphone:', error);
      return false;
    }
  }

  /**
   * Get current state
   */
  getState(): AudioCaptureState {
    return { ...this.state };
  }

  /**
   * Clean up all resources
   */
  dispose(): void {
    this.stopRecording();

    if (this.workletNode) {
      this.workletNode.disconnect();
      this.workletNode = null;
    }

    if (this.scriptProcessor) {
      this.scriptProcessor.disconnect();
      this.scriptProcessor = null;
    }

    if (this.analyserNode) {
      this.analyserNode.disconnect();
      this.analyserNode = null;
    }

    if (this.sourceNode) {
      this.sourceNode.disconnect();
      this.sourceNode = null;
    }

    if (this.mediaStream) {
      this.mediaStream.getTracks().forEach((t) => t.stop());
      this.mediaStream = null;
    }

    if (this.audioContext) {
      this.audioContext.close();
      this.audioContext = null;
    }

    this.state = {
      isInitialized: false,
      isRecording: false,
      isUsingWorklet: false,
      error: null,
      audioLevel: 0,
    };

    console.log('[AudioCapture] Disposed');
  }
}
