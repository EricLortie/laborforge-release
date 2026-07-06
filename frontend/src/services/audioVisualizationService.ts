
/**
 * Audio Visualization Service
 * 
 * Provides real-time audio level analysis for visualization.
 * Supports both input (microphone) and output (TTS playback) streams.
 */

export interface AudioLevels {
  input: number;   // 0-1 normalized microphone level
  output: number;  // 0-1 normalized playback level
  combined: number; // Max of input/output for general visualization
}

export interface AudioVisualizationCallbacks {
  onLevelChange?: (levels: AudioLevels) => void;
  onInputStart?: () => void;
  onInputStop?: () => void;
  onOutputStart?: () => void;
  onOutputStop?: () => void;
}

/**
 * AudioVisualizationService - Manages audio level monitoring
 */
export class AudioVisualizationService {
  private audioContext: AudioContext | null = null;
  private inputAnalyser: AnalyserNode | null = null;
  private outputAnalyser: AnalyserNode | null = null;
  private inputSource: MediaStreamAudioSourceNode | null = null;
  private outputSource: MediaElementAudioSourceNode | null = null;
  private mediaStream: MediaStream | null = null;
  private animationFrameId: number | null = null;
  private callbacks: AudioVisualizationCallbacks;
  private isMonitoring: boolean = false;
  
  // Smoothing for visual appeal
  private smoothedInput: number = 0;
  private smoothedOutput: number = 0;
  private smoothingFactor: number = 0.3;

  constructor(callbacks: AudioVisualizationCallbacks = {}) {
    this.callbacks = callbacks;
  }

  /**
   * Initialize the audio context
   */
  private async initAudioContext(): Promise<void> {
    if (!this.audioContext) {
      this.audioContext = new (window.AudioContext || (window as any).webkitAudioContext)();
    }
    
    // Resume if suspended (Safari requirement)
    if (this.audioContext.state === 'suspended') {
      await this.audioContext.resume();
    }
  }

  /**
   * Start monitoring microphone input
   */
  async startInputMonitoring(): Promise<void> {
    await this.initAudioContext();
    
    try {
      this.mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true
        }
      });

      this.inputSource = this.audioContext!.createMediaStreamSource(this.mediaStream);
      this.inputAnalyser = this.audioContext!.createAnalyser();
      this.inputAnalyser.fftSize = 256;
      this.inputAnalyser.smoothingTimeConstant = 0.8;
      
      this.inputSource.connect(this.inputAnalyser);
      // Don't connect to destination to avoid feedback
      
      this.callbacks.onInputStart?.();
      this.startMonitoringLoop();
    } catch (error) {
      console.error('Failed to start input monitoring:', error);
      throw error;
    }
  }

  /**
   * Stop monitoring microphone input
   */
  stopInputMonitoring(): void {
    if (this.inputSource) {
      this.inputSource.disconnect();
      this.inputSource = null;
    }
    
    if (this.mediaStream) {
      this.mediaStream.getTracks().forEach(track => track.stop());
      this.mediaStream = null;
    }
    
    this.inputAnalyser = null;
    this.smoothedInput = 0;
    this.callbacks.onInputStop?.();
    
    this.checkStopMonitoring();
  }

  /**
   * Start monitoring audio element output
   */
  connectOutputElement(audioElement: HTMLAudioElement): void {
    if (!this.audioContext) {
      this.initAudioContext();
    }
    
    try {
      // Check if already connected
      if (this.outputSource) {
        this.disconnectOutputElement();
      }
      
      this.outputSource = this.audioContext!.createMediaElementSource(audioElement);
      this.outputAnalyser = this.audioContext!.createAnalyser();
      this.outputAnalyser.fftSize = 256;
      this.outputAnalyser.smoothingTimeConstant = 0.8;
      
      this.outputSource.connect(this.outputAnalyser);
      this.outputAnalyser.connect(this.audioContext!.destination);
      
      this.callbacks.onOutputStart?.();
      this.startMonitoringLoop();
    } catch (error) {
      // MediaElementSource can only be created once per element
      console.warn('Could not connect output element:', error);
    }
  }

  /**
   * Disconnect audio element output monitoring
   */
  disconnectOutputElement(): void {
    if (this.outputSource) {
      try {
        this.outputSource.disconnect();
      } catch (e) {
        // Already disconnected
      }
      this.outputSource = null;
    }
    
    if (this.outputAnalyser) {
      try {
        this.outputAnalyser.disconnect();
      } catch (e) {
        // Already disconnected
      }
      this.outputAnalyser = null;
    }
    
    this.smoothedOutput = 0;
    this.callbacks.onOutputStop?.();
    
    this.checkStopMonitoring();
  }

  /**
   * Start the monitoring animation loop
   */
  private startMonitoringLoop(): void {
    if (this.isMonitoring) return;
    
    this.isMonitoring = true;
    this.monitorLoop();
  }

  /**
   * Check if we should stop the monitoring loop
   */
  private checkStopMonitoring(): void {
    if (!this.inputAnalyser && !this.outputAnalyser) {
      this.isMonitoring = false;
      if (this.animationFrameId) {
        cancelAnimationFrame(this.animationFrameId);
        this.animationFrameId = null;
      }
    }
  }

  /**
   * Main monitoring loop
   */
  private monitorLoop = (): void => {
    if (!this.isMonitoring) return;
    
    const inputLevel = this.getAnalyserLevel(this.inputAnalyser);
    const outputLevel = this.getAnalyserLevel(this.outputAnalyser);
    
    // Apply smoothing
    this.smoothedInput = this.smoothedInput + (inputLevel - this.smoothedInput) * this.smoothingFactor;
    this.smoothedOutput = this.smoothedOutput + (outputLevel - this.smoothedOutput) * this.smoothingFactor;
    
    const levels: AudioLevels = {
      input: this.smoothedInput,
      output: this.smoothedOutput,
      combined: Math.max(this.smoothedInput, this.smoothedOutput)
    };
    
    this.callbacks.onLevelChange?.(levels);
    
    this.animationFrameId = requestAnimationFrame(this.monitorLoop);
  };

  /**
   * Get normalized level from an analyser node
   */
  private getAnalyserLevel(analyser: AnalyserNode | null): number {
    if (!analyser) return 0;
    
    const dataArray = new Uint8Array(analyser.frequencyBinCount);
    analyser.getByteFrequencyData(dataArray);
    
    // Calculate RMS (root mean square) for better volume representation
    let sum = 0;
    for (let i = 0; i < dataArray.length; i++) {
      sum += dataArray[i] * dataArray[i];
    }
    const rms = Math.sqrt(sum / dataArray.length);
    
    // Normalize to 0-1 range (255 is max for Uint8Array)
    return Math.min(1, rms / 128);
  }

  /**
   * Set the smoothing factor (0-1, higher = smoother)
   */
  setSmoothingFactor(factor: number): void {
    this.smoothingFactor = Math.max(0, Math.min(1, factor));
  }

  /**
   * Get current levels without callback
   */
  getCurrentLevels(): AudioLevels {
    return {
      input: this.smoothedInput,
      output: this.smoothedOutput,
      combined: Math.max(this.smoothedInput, this.smoothedOutput)
    };
  }

  /**
   * Clean up all resources
   */
  dispose(): void {
    this.isMonitoring = false;
    
    if (this.animationFrameId) {
      cancelAnimationFrame(this.animationFrameId);
      this.animationFrameId = null;
    }
    
    this.stopInputMonitoring();
    this.disconnectOutputElement();
    
    if (this.audioContext) {
      this.audioContext.close().catch(() => {});
      this.audioContext = null;
    }
  }
}

/**
 * Factory function to create an audio visualization service
 */
export function createAudioVisualization(
  callbacks?: AudioVisualizationCallbacks
): AudioVisualizationService {
  return new AudioVisualizationService(callbacks);
}

/**
 * Singleton instance for shared audio context management
 */
let sharedInstance: AudioVisualizationService | null = null;

export function getSharedAudioVisualization(
  callbacks?: AudioVisualizationCallbacks
): AudioVisualizationService {
  if (!sharedInstance) {
    sharedInstance = new AudioVisualizationService(callbacks);
  }
  return sharedInstance;
}



