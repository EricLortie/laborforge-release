import { useCallback, useEffect, useRef, useState } from 'react'
import type { AudioAnalysisData, VisualizerConfig } from '../types/audioVisualizer'
/**
 * useAudioAnalyzer Hook
 *
 * Provides real-time audio analysis for visualizers.
 * Handles Web Audio API setup, FFT analysis, and beat detection.
 */



export interface UseAudioAnalyzerOptions {
  /** FFT size for frequency analysis (power of 2, 32-2048) */
  fftSize?: number;
  /** Smoothing time constant (0-1) */
  smoothingTimeConstant?: number;
  /** Min decibel range */
  minDecibels?: number;
  /** Max decibel range */
  maxDecibels?: number;
  /** Enable beat detection */
  enableBeatDetection?: boolean;
  /** Beat detection threshold (0-1) */
  beatThreshold?: number;
  /** Silence threshold (0-1) */
  silenceThreshold?: number;
}

export interface UseAudioAnalyzerReturn {
  /** Current audio analysis data */
  audioData: AudioAnalysisData | null;
  /** Whether audio is currently being analyzed */
  isAnalyzing: boolean;
  /** Connect an audio element for analysis */
  connectAudioElement: (element: HTMLAudioElement) => void;
  /** Disconnect the current audio source */
  disconnect: () => void;
  /** Connect to microphone input */
  connectMicrophone: () => Promise<void>;
  /** Get the raw analyser node for custom processing */
  getAnalyserNode: () => AnalyserNode | null;
  /** Error state */
  error: string | null;
}

const DEFAULT_OPTIONS: Required<UseAudioAnalyzerOptions> = {
  fftSize: 256,
  smoothingTimeConstant: 0.8,
  minDecibels: -90,
  maxDecibels: -10,
  enableBeatDetection: true,
  beatThreshold: 0.6,
  silenceThreshold: 0.01,
};

/**
 * Simple beat detection using energy comparison
 */
class BeatDetector {
  private energyHistory: number[] = [];
  private historySize = 43; // ~1 second at 60fps
  private threshold: number;

  constructor(threshold: number = 0.6) {
    this.threshold = threshold;
  }

  detect(currentEnergy: number): boolean {
    this.energyHistory.push(currentEnergy);
    if (this.energyHistory.length > this.historySize) {
      this.energyHistory.shift();
    }

    if (this.energyHistory.length < this.historySize / 2) {
      return false;
    }

    const avgEnergy =
      this.energyHistory.reduce((a, b) => a + b, 0) / this.energyHistory.length;
    const variance =
      this.energyHistory.reduce((sum, e) => sum + Math.pow(e - avgEnergy, 2), 0) /
      this.energyHistory.length;

    // Beat detected if current energy significantly exceeds average
    const dynamicThreshold = avgEnergy + Math.sqrt(variance) * this.threshold * 2;
    return currentEnergy > dynamicThreshold && currentEnergy > 0.1;
  }

  reset(): void {
    this.energyHistory = [];
  }
}

export function useAudioAnalyzer(
  options: UseAudioAnalyzerOptions = {}
): UseAudioAnalyzerReturn {
  const opts = { ...DEFAULT_OPTIONS, ...options };

  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const sourceRef = useRef<MediaElementAudioSourceNode | MediaStreamAudioSourceNode | null>(null);
  const animationFrameRef = useRef<number | null>(null);
  const frequencyDataRef = useRef<Uint8Array | null>(null);
  const timeDomainDataRef = useRef<Uint8Array | null>(null);
  const beatDetectorRef = useRef<BeatDetector | null>(null);
  const connectedElementRef = useRef<HTMLAudioElement | null>(null);

  const [audioData, setAudioData] = useState<AudioAnalysisData | null>(null);
  const [isAnalyzing, setIsAnalyzing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Initialize audio context and analyser
  const initializeAudioContext = useCallback(() => {
    if (audioContextRef.current?.state !== 'closed') {
      return audioContextRef.current;
    }

    try {
      const AudioContextClass = window.AudioContext || (window as any).webkitAudioContext;
      const ctx = new AudioContextClass();
      audioContextRef.current = ctx;

      const analyser = ctx.createAnalyser();
      analyser.fftSize = opts.fftSize;
      analyser.smoothingTimeConstant = opts.smoothingTimeConstant;
      analyser.minDecibels = opts.minDecibels;
      analyser.maxDecibels = opts.maxDecibels;
      analyserRef.current = analyser;

      // Pre-allocate typed arrays
      frequencyDataRef.current = new Uint8Array(analyser.frequencyBinCount);
      timeDomainDataRef.current = new Uint8Array(analyser.fftSize);

      if (opts.enableBeatDetection) {
        beatDetectorRef.current = new BeatDetector(opts.beatThreshold);
      }

      return ctx;
    } catch (err) {
      setError('Failed to initialize audio context');
      return null;
    }
  }, [opts.fftSize, opts.smoothingTimeConstant, opts.minDecibels, opts.maxDecibels, opts.enableBeatDetection, opts.beatThreshold]);

  // Analyze audio frame
  const analyzeFrame = useCallback(() => {
    if (!analyserRef.current || !frequencyDataRef.current || !timeDomainDataRef.current) {
      return;
    }

    const analyser = analyserRef.current;
    const frequencyData = frequencyDataRef.current;
    const timeDomainData = timeDomainDataRef.current;

    // Get frequency and time domain data
    analyser.getByteFrequencyData(frequencyData);
    analyser.getByteTimeDomainData(timeDomainData);

    // Calculate RMS (volume)
    let rmsSum = 0;
    let peak = 0;
    for (let i = 0; i < timeDomainData.length; i++) {
      const normalized = (timeDomainData[i] - 128) / 128;
      rmsSum += normalized * normalized;
      peak = Math.max(peak, Math.abs(normalized));
    }
    const rms = Math.sqrt(rmsSum / timeDomainData.length);

    // Calculate frequency bands
    const binCount = frequencyData.length;
    const bassEnd = Math.floor(binCount * 0.1); // ~0-500Hz
    const midEnd = Math.floor(binCount * 0.5); // ~500-2500Hz

    let bassSum = 0;
    let midSum = 0;
    let trebleSum = 0;

    for (let i = 0; i < binCount; i++) {
      const value = frequencyData[i] / 255;
      if (i < bassEnd) {
        bassSum += value;
      } else if (i < midEnd) {
        midSum += value;
      } else {
        trebleSum += value;
      }
    }

    const bass = bassEnd > 0 ? bassSum / bassEnd : 0;
    const mid = midEnd - bassEnd > 0 ? midSum / (midEnd - bassEnd) : 0;
    const treble = binCount - midEnd > 0 ? trebleSum / (binCount - midEnd) : 0;

    // Detect silence
    const isSilent = rms < opts.silenceThreshold;

    // Detect beat
    const energy = (bass * 2 + mid + treble * 0.5) / 3.5;
    const beatDetected = beatDetectorRef.current?.detect(energy) ?? false;

    setAudioData({
      frequencyData: new Uint8Array(frequencyData),
      timeDomainData: new Uint8Array(timeDomainData),
      rms,
      peak,
      bass,
      mid,
      treble,
      isSilent,
      beatDetected,
    });

    animationFrameRef.current = requestAnimationFrame(analyzeFrame);
  }, [opts.silenceThreshold]);

  // Start analysis loop
  const startAnalysis = useCallback(() => {
    if (isAnalyzing) return;
    setIsAnalyzing(true);
    beatDetectorRef.current?.reset();
    analyzeFrame();
  }, [isAnalyzing, analyzeFrame]);

  // Stop analysis loop
  const stopAnalysis = useCallback(() => {
    if (animationFrameRef.current) {
      cancelAnimationFrame(animationFrameRef.current);
      animationFrameRef.current = null;
    }
    setIsAnalyzing(false);
  }, []);

  // Connect an audio element
  const connectAudioElement = useCallback(
    (element: HTMLAudioElement) => {
      // Prevent double-connection
      if (connectedElementRef.current === element) {
        return;
      }

      const ctx = initializeAudioContext();
      if (!ctx || !analyserRef.current) {
        setError('Audio context not available');
        return;
      }

      // Disconnect previous source
      if (sourceRef.current) {
        try {
          sourceRef.current.disconnect();
        } catch {
          // Ignore
        }
        sourceRef.current = null;
      }

      try {
        // Check if element is already connected
        if ((element as any)._audioSourceNode) {
          // Reuse existing source node
          const existingSource = (element as any)._audioSourceNode as MediaElementAudioSourceNode;
          existingSource.connect(analyserRef.current);
          analyserRef.current.connect(ctx.destination);
          sourceRef.current = existingSource;
        } else {
          // Create new source
          const source = ctx.createMediaElementSource(element);
          (element as any)._audioSourceNode = source;
          source.connect(analyserRef.current);
          analyserRef.current.connect(ctx.destination);
          sourceRef.current = source;
        }

        connectedElementRef.current = element;
        setError(null);
        startAnalysis();
      } catch (err: any) {
        if (err.message?.includes('already connected')) {
          // Element already connected to a different context - try to proceed
          console.warn('Audio element already connected, analysis may not work');
        } else {
          setError(`Failed to connect audio element: ${err.message}`);
        }
      }
    },
    [initializeAudioContext, startAnalysis]
  );

  // Connect to microphone
  const connectMicrophone = useCallback(async () => {
    const ctx = initializeAudioContext();
    if (!ctx || !analyserRef.current) {
      setError('Audio context not available');
      return;
    }

    // Disconnect previous source
    if (sourceRef.current) {
      try {
        sourceRef.current.disconnect();
      } catch {
        // Ignore
      }
      sourceRef.current = null;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });

      const source = ctx.createMediaStreamSource(stream);
      source.connect(analyserRef.current);
      // Don't connect to destination (would cause feedback)
      sourceRef.current = source;

      connectedElementRef.current = null;
      setError(null);
      startAnalysis();
    } catch (err: any) {
      setError(`Failed to access microphone: ${err.message}`);
    }
  }, [initializeAudioContext, startAnalysis]);

  // Disconnect
  const disconnect = useCallback(() => {
    stopAnalysis();

    if (sourceRef.current) {
      try {
        sourceRef.current.disconnect();
      } catch {
        // Ignore
      }
      sourceRef.current = null;
    }

    connectedElementRef.current = null;
    setAudioData(null);
  }, [stopAnalysis]);

  // Get raw analyser node
  const getAnalyserNode = useCallback(() => {
    return analyserRef.current;
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      stopAnalysis();

      if (sourceRef.current) {
        try {
          sourceRef.current.disconnect();
        } catch {
          // Ignore
        }
      }

      if (audioContextRef.current?.state !== 'closed') {
        try {
          audioContextRef.current?.close();
        } catch {
          // Ignore
        }
      }
    };
  }, [stopAnalysis]);

  return {
    audioData,
    isAnalyzing,
    connectAudioElement,
    disconnect,
    connectMicrophone,
    getAnalyserNode,
    error,
  };
}

/**
 * Create audio analysis data from a visualizer config
 */
export function useAudioAnalyzerWithConfig(
  config: VisualizerConfig | null
): UseAudioAnalyzerReturn {
  return useAudioAnalyzer(
    config
      ? {
          fftSize: config.fft_size,
          smoothingTimeConstant: config.smoothing_time,
          minDecibels: config.min_decibels,
          maxDecibels: config.max_decibels,
        }
      : {}
  );
}
