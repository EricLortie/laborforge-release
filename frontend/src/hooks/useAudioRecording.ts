import { useCallback, useEffect, useRef, useState } from 'react'


export interface AudioRecordingState {
  isRecording: boolean;
  isProcessing: boolean;
  audioLevel: number;
  isVoiceActive: boolean;
  recordingDuration: number;
  error: string | null;
  audioContext: AudioContext | null;
  mediaStream: MediaStream | null;
  analyser: AnalyserNode | null;
  dataArray: Uint8Array | null;
}

export interface AudioRecordingConfig {
  sampleRate: number;
  channelCount: number;
  echoCancellation: boolean;
  noiseSuppression: boolean;
  autoGainControl: boolean;
  vadThreshold: number;
  vadSmoothing: number;
  maxRecordingDuration: number;
}

const DEFAULT_CONFIG: AudioRecordingConfig = {
  sampleRate: 44100,
  channelCount: 1,
  echoCancellation: true,
  noiseSuppression: true,
  autoGainControl: true,
  vadThreshold: 0.3,
  vadSmoothing: 0.1,
  maxRecordingDuration: 30000 // 30 seconds
};

export const useAudioRecording = (config: Partial<AudioRecordingConfig> = {}) => {
  const finalConfig = { ...DEFAULT_CONFIG, ...config };
  
  const [state, setState] = useState<AudioRecordingState>({
    isRecording: false,
    isProcessing: false,
    audioLevel: 0,
    isVoiceActive: false,
    recordingDuration: 0,
    error: null,
    audioContext: null,
    mediaStream: null,
    analyser: null,
    dataArray: null
  });

  // Refs for audio processing
  const audioContextRef = useRef<AudioContext | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const dataArrayRef = useRef<Uint8Array | null>(null);
  const animationFrameRef = useRef<number | null>(null);
  const recordingStartTimeRef = useRef<number | null>(null);
  const vadHistoryRef = useRef<number[]>([]);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const audioChunksRef = useRef<Blob[]>([]);

  // Initialize audio context
  const initializeAudioContext = useCallback(async () => {
    try {
      if (audioContextRef.current) {
        return audioContextRef.current;
      }

      const AudioContextClass = window.AudioContext || (window as any).webkitAudioContext;
      if (!AudioContextClass) {
        throw new Error('AudioContext not supported in this browser');
      }

      const audioContext = new AudioContextClass({
        sampleRate: finalConfig.sampleRate
      });

      // Resume context if suspended (required for some browsers)
      if (audioContext.state === 'suspended') {
        await audioContext.resume();
      }

      audioContextRef.current = audioContext;
      setState(prev => ({ ...prev, audioContext }));

      return audioContext;
    } catch (error) {
      const errorMessage = `Failed to initialize audio context: ${error instanceof Error ? error.message : 'Unknown error'}`;
      setState(prev => ({ ...prev, error: errorMessage }));
      throw new Error(errorMessage);
    }
  }, [finalConfig.sampleRate]);

  // Get user media stream
  const getUserMedia = useCallback(async () => {
    try {
      if (mediaStreamRef.current) {
        return mediaStreamRef.current;
      }

      const constraints: MediaStreamConstraints = {
        audio: {
          sampleRate: finalConfig.sampleRate,
          channelCount: finalConfig.channelCount,
          echoCancellation: finalConfig.echoCancellation,
          noiseSuppression: finalConfig.noiseSuppression,
          autoGainControl: finalConfig.autoGainControl
        }
      };

      const stream = await navigator.mediaDevices.getUserMedia(constraints);
      mediaStreamRef.current = stream;
      setState(prev => ({ ...prev, mediaStream: stream }));

      return stream;
    } catch (error) {
      const errorMessage = `Failed to get microphone access: ${error instanceof Error ? error.message : 'Unknown error'}`;
      setState(prev => ({ ...prev, error: errorMessage }));
      throw new Error(errorMessage);
    }
  }, [finalConfig]);

  // Setup audio analysis
  const setupAudioAnalysis = useCallback(async (stream: MediaStream) => {
    try {
      const audioContext = await initializeAudioContext();
      if (!audioContext) {
        throw new Error('Audio context not available');
      }

      const source = audioContext.createMediaStreamSource(stream);
      const analyser = audioContext.createAnalyser();
      
      // Configure analyser
      analyser.fftSize = 256;
      analyser.smoothingTimeConstant = 0.8;
      
      source.connect(analyser);
      
      const bufferLength = analyser.frequencyBinCount;
      const dataArray = new Uint8Array(bufferLength);
      
      analyserRef.current = analyser;
      dataArrayRef.current = dataArray;
      
      setState(prev => ({ 
        ...prev, 
        analyser, 
        dataArray,
        audioContext 
      }));

      return { analyser, dataArray };
    } catch (error) {
      const errorMessage = `Failed to setup audio analysis: ${error instanceof Error ? error.message : 'Unknown error'}`;
      setState(prev => ({ ...prev, error: errorMessage }));
      throw new Error(errorMessage);
    }
  }, [initializeAudioContext]);

  // Voice Activity Detection
  const detectVoiceActivity = useCallback((audioLevel: number): boolean => {
    // Add current level to history
    vadHistoryRef.current.push(audioLevel);
    
    // Keep only recent history (last 10 samples)
    if (vadHistoryRef.current.length > 10) {
      vadHistoryRef.current.shift();
    }

    // Calculate smoothed average
    const avgLevel = vadHistoryRef.current.reduce((sum, level) => sum + level, 0) / vadHistoryRef.current.length;
    
    // Apply smoothing factor
    const smoothedLevel = avgLevel * finalConfig.vadSmoothing + audioLevel * (1 - finalConfig.vadSmoothing);
    
    return smoothedLevel > finalConfig.vadThreshold;
  }, [finalConfig.vadThreshold, finalConfig.vadSmoothing]);

  // Update audio levels and VAD
  const updateAudioLevels = useCallback(() => {
    if (!analyserRef.current || !dataArrayRef.current) {
      return;
    }

    analyserRef.current.getByteFrequencyData(dataArrayRef.current);
    
    // Calculate average audio level
    const sum = dataArrayRef.current.reduce((acc, value) => acc + value, 0);
    const average = sum / dataArrayRef.current.length;
    const normalizedLevel = average / 255; // Normalize to 0-1

    // Detect voice activity
    const isVoiceActive = detectVoiceActivity(normalizedLevel);

    setState(prev => ({
      ...prev,
      audioLevel: normalizedLevel,
      isVoiceActive
    }));

    // Continue animation loop
    animationFrameRef.current = requestAnimationFrame(updateAudioLevels);
  }, [detectVoiceActivity]);

  // Start recording
  const startRecording = useCallback(async () => {
    try {
      setState(prev => ({ ...prev, isProcessing: true, error: null }));

      // Get media stream
      const stream = await getUserMedia();
      
      // Setup audio analysis
      await setupAudioAnalysis(stream);
      
      // Setup MediaRecorder for audio capture
      const mediaRecorder = new MediaRecorder(stream, {
        mimeType: 'audio/webm;codecs=opus'
      });
      
      mediaRecorderRef.current = mediaRecorder;
      audioChunksRef.current = [];

      // Handle data available
      mediaRecorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          audioChunksRef.current.push(event.data);
        }
      };

      // Start recording
      mediaRecorder.start(100); // Collect data every 100ms
      
      // Start audio level monitoring
      recordingStartTimeRef.current = Date.now();
      updateAudioLevels();

      setState(prev => ({ 
        ...prev, 
        isRecording: true, 
        isProcessing: false,
        recordingDuration: 0
      }));

    } catch (error) {
      const errorMessage = `Failed to start recording: ${error instanceof Error ? error.message : 'Unknown error'}`;
      setState(prev => ({ 
        ...prev, 
        error: errorMessage, 
        isProcessing: false 
      }));
    }
  }, [getUserMedia, setupAudioAnalysis, updateAudioLevels]);

  // Stop recording
  const stopRecording = useCallback(async (): Promise<Blob | null> => {
    try {
      if (!mediaRecorderRef.current || !state.isRecording) {
        return null;
      }

      setState(prev => ({ ...prev, isProcessing: true }));

      // Stop MediaRecorder
      mediaRecorderRef.current.stop();
      
      // Stop audio level monitoring
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
        animationFrameRef.current = null;
      }

      // Wait for final data
      return new Promise((resolve) => {
        if (!mediaRecorderRef.current) {
          resolve(null);
          return;
        }

        mediaRecorderRef.current.onstop = () => {
          const audioBlob = new Blob(audioChunksRef.current, { type: 'audio/webm;codecs=opus' });
          audioChunksRef.current = [];
          
          setState(prev => ({ 
            ...prev, 
            isRecording: false, 
            isProcessing: false,
            audioLevel: 0,
            isVoiceActive: false
          }));
          
          resolve(audioBlob);
        };
      });

    } catch (error) {
      const errorMessage = `Failed to stop recording: ${error instanceof Error ? error.message : 'Unknown error'}`;
      setState(prev => ({ 
        ...prev, 
        error: errorMessage, 
        isProcessing: false 
      }));
      return null;
    }
  }, [state.isRecording]);

  // Pause recording
  const pauseRecording = useCallback(() => {
    if (mediaRecorderRef.current && state.isRecording) {
      mediaRecorderRef.current.pause();
      
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
        animationFrameRef.current = null;
      }
      
      setState(prev => ({ ...prev, isRecording: false }));
    }
  }, [state.isRecording]);

  // Resume recording
  const resumeRecording = useCallback(() => {
    if (mediaRecorderRef.current && !state.isRecording) {
      mediaRecorderRef.current.resume();
      updateAudioLevels();
      
      setState(prev => ({ ...prev, isRecording: true }));
    }
  }, [state.isRecording, updateAudioLevels]);

  // Get current audio data for visualization
  const getAudioData = useCallback(() => {
    if (!analyserRef.current || !dataArrayRef.current) {
      return null;
    }

    analyserRef.current.getByteFrequencyData(dataArrayRef.current);
    return Array.from(dataArrayRef.current);
  }, []);

  // Get time domain data for waveform
  const getTimeDomainData = useCallback(() => {
    if (!analyserRef.current || !dataArrayRef.current) {
      return null;
    }

    analyserRef.current.getByteTimeDomainData(dataArrayRef.current);
    return Array.from(dataArrayRef.current);
  }, []);

  // Cleanup
  const cleanup = useCallback(() => {
    // Stop recording if active
    if (state.isRecording) {
      stopRecording();
    }

    // Stop animation frame
    if (animationFrameRef.current) {
      cancelAnimationFrame(animationFrameRef.current);
      animationFrameRef.current = null;
    }

    // Stop media stream
    if (mediaStreamRef.current) {
      mediaStreamRef.current.getTracks().forEach(track => track.stop());
      mediaStreamRef.current = null;
    }

    // Close audio context
    if (audioContextRef.current && audioContextRef.current.state !== 'closed') {
      audioContextRef.current.close();
      audioContextRef.current = null;
    }

    // Reset refs
    analyserRef.current = null;
    dataArrayRef.current = null;
    mediaRecorderRef.current = null;
    audioChunksRef.current = [];
    vadHistoryRef.current = [];
    recordingStartTimeRef.current = null;

    setState(prev => ({
      ...prev,
      isRecording: false,
      isProcessing: false,
      audioLevel: 0,
      isVoiceActive: false,
      recordingDuration: 0,
      audioContext: null,
      mediaStream: null,
      analyser: null,
      dataArray: null
    }));
  }, [state.isRecording, stopRecording]);

  // Update recording duration
  useEffect(() => {
    let interval: NodeJS.Timeout | null = null;

    if (state.isRecording && recordingStartTimeRef.current) {
      interval = setInterval(() => {
        const duration = Date.now() - recordingStartTimeRef.current!;
        setState(prev => ({ ...prev, recordingDuration: duration }));
        
        // Auto-stop if max duration reached
        if (duration >= finalConfig.maxRecordingDuration) {
          stopRecording();
        }
      }, 100);
    }

    return () => {
      if (interval) {
        clearInterval(interval);
      }
    };
  }, [state.isRecording, finalConfig.maxRecordingDuration, stopRecording]);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      cleanup();
    };
  }, [cleanup]);

  return {
    // State
    ...state,
    
    // Actions
    startRecording,
    stopRecording,
    pauseRecording,
    resumeRecording,
    getAudioData,
    getTimeDomainData,
    cleanup,
    
    // Configuration
    config: finalConfig
  };
};

