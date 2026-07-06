import React, {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState
} from 'react'
import { api } from '../api'
import type { AudioAnalysisData } from '../types/audioVisualizer'
/**
 * AmbientMusicContext - Shared audio state across components.
 *
 * Manages a single audio connection per scope, shared by multiple visualizers/controls.
 * Uses proper streaming audio playback with ScriptProcessorNode for continuous playback.
 */



/**
 * Get WebSocket URL from API base URL.
 * Handles both VITE_API_URL env var and dynamic detection.
 */
const getWebSocketBaseUrl = (): string => {
  const envApiUrl = import.meta.env.VITE_API_URL;
  if (envApiUrl) {
    // Convert http(s) to ws(s)
    return envApiUrl.replace(/^http/, 'ws');
  }

  // Fallback to same origin (works behind nginx proxy)
  const wsProtocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${wsProtocol}//${window.location.host}`;
};

interface MusicParams {
  mood: string;
  energy: number;
  valence: number;
  tempo_bpm: number;
  intensity: number;
}

interface MusicSession {
  session_id: string;
  scope: 'platform' | 'ecosystem' | 'agent';
  scope_id?: number;
  params: MusicParams;
  listener_count: number;
  audio_relay_url: string;
}

// Debug log entry for dev mode display
interface DebugLogEntry {
  timestamp: number;
  level: 'info' | 'warn' | 'error' | 'data';
  message: string;
}

interface AmbientMusicContextValue {
  // Session state
  session: MusicSession | null;
  isPlaying: boolean;
  isConnected: boolean;
  error: string | null;

  // Audio analysis for visualizers (proper format)
  audioData: AudioAnalysisData | null;

  // Controls
  volume: number;
  setVolume: (v: number) => void;

  // Actions
  joinSession: (
    scope: 'platform' | 'ecosystem' | 'agent',
    scopeId?: number
  ) => Promise<void>;
  leaveSession: () => void;
  updateParams: (params: Partial<MusicParams>) => Promise<void>;

  // Debug (dev mode only)
  debugLogs: DebugLogEntry[];
  connectionState: 'idle' | 'connecting' | 'connected' | 'streaming' | 'error';
  audioStats: {
    buffersReceived: number;
    buffersPlayed: number;
    queueLength: number;
    lastBufferSize: number;
  } | null;
}

const AmbientMusicContext = createContext<AmbientMusicContextValue | null>(null);

export const useAmbientMusic = () => {
  const ctx = useContext(AmbientMusicContext);
  if (!ctx) {
    throw new Error('useAmbientMusic must be used within AmbientMusicProvider');
  }
  return ctx;
};

interface AmbientMusicProviderProps {
  children: ReactNode;
}

/**
 * Simple beat detection using energy comparison
 */
class BeatDetector {
  private energyHistory: number[] = [];
  private historySize = 30;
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

    const avgEnergy = this.energyHistory.reduce((a, b) => a + b, 0) / this.energyHistory.length;
    const variance = this.energyHistory.reduce((sum, e) => sum + Math.pow(e - avgEnergy, 2), 0) / this.energyHistory.length;
    const dynamicThreshold = avgEnergy + Math.sqrt(variance) * this.threshold * 2;
    return currentEnergy > dynamicThreshold && currentEnergy > 0.1;
  }

  reset(): void {
    this.energyHistory = [];
  }
}

export const AmbientMusicProvider: React.FC<AmbientMusicProviderProps> = ({ children }) => {
  const [session, setSession] = useState<MusicSession | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isConnected, setIsConnected] = useState(false);
  const [volume, setVolumeState] = useState(0.5);
  const [audioData, setAudioData] = useState<AudioAnalysisData | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Debug state (for dev mode display)
  const [debugLogs, setDebugLogs] = useState<DebugLogEntry[]>([]);
  const [connectionState, setConnectionState] = useState<'idle' | 'connecting' | 'connected' | 'streaming' | 'error'>('idle');
  const [audioStats, setAudioStats] = useState<{
    buffersReceived: number;
    buffersPlayed: number;
    queueLength: number;
    lastBufferSize: number;
  } | null>(null);

  // Stats counters (refs to avoid re-renders)
  const statsRef = useRef({ buffersReceived: 0, buffersPlayed: 0 });

  // Debug logger function
  const addDebugLog = useCallback((level: DebugLogEntry['level'], message: string) => {
    const entry: DebugLogEntry = { timestamp: Date.now(), level, message };
    // Log to console
    const consoleFn = level === 'error' ? console.error : level === 'warn' ? console.warn : console.log;
    consoleFn(`[AmbientMusic] ${message}`);
    // Add to state (keep last 50 entries)
    setDebugLogs(prev => [...prev.slice(-49), entry]);
  }, []);

  const wsRef = useRef<WebSocket | null>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const gainRef = useRef<GainNode | null>(null);
  const animationFrameRef = useRef<number | null>(null);
  const beatDetectorRef = useRef<BeatDetector>(new BeatDetector());

  // Audio buffer queue for streaming
  const audioQueueRef = useRef<AudioBuffer[]>([]);
  const isPlayingBufferRef = useRef(false);
  const nextStartTimeRef = useRef(0);

  // Pre-allocated analysis arrays
  const frequencyDataRef = useRef<Uint8Array | null>(null);
  const timeDomainDataRef = useRef<Uint8Array | null>(null);

  // Initialize Web Audio API
  const initAudio = useCallback(() => {
    if (!audioContextRef.current) {
      audioContextRef.current = new AudioContext({ sampleRate: 48000 });

      analyserRef.current = audioContextRef.current.createAnalyser();
      analyserRef.current.fftSize = 256;
      analyserRef.current.smoothingTimeConstant = 0.7;
      analyserRef.current.minDecibels = -90;
      analyserRef.current.maxDecibels = -10;

      gainRef.current = audioContextRef.current.createGain();
      gainRef.current.gain.value = volume;

      // Connect: analyser -> gain -> destination
      analyserRef.current.connect(gainRef.current);
      gainRef.current.connect(audioContextRef.current.destination);

      // Pre-allocate typed arrays for analysis
      frequencyDataRef.current = new Uint8Array(analyserRef.current.frequencyBinCount);
      timeDomainDataRef.current = new Uint8Array(analyserRef.current.fftSize);
    }
    return audioContextRef.current;
  }, [volume]);

  // Analyze audio and produce proper AudioAnalysisData
  const analyzeAudio = useCallback(() => {
    if (!analyserRef.current || !frequencyDataRef.current || !timeDomainDataRef.current) {
      animationFrameRef.current = requestAnimationFrame(analyzeAudio);
      return;
    }

    const analyser = analyserRef.current;
    const frequencyData = frequencyDataRef.current;
    const timeDomainData = timeDomainDataRef.current;

    analyser.getByteFrequencyData(frequencyData);
    analyser.getByteTimeDomainData(timeDomainData);

    // Calculate RMS and peak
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
    const bassEnd = Math.floor(binCount * 0.1);
    const midEnd = Math.floor(binCount * 0.5);

    let bassSum = 0, midSum = 0, trebleSum = 0;
    for (let i = 0; i < binCount; i++) {
      const value = frequencyData[i] / 255;
      if (i < bassEnd) bassSum += value;
      else if (i < midEnd) midSum += value;
      else trebleSum += value;
    }

    const bass = bassEnd > 0 ? bassSum / bassEnd : 0;
    const mid = midEnd - bassEnd > 0 ? midSum / (midEnd - bassEnd) : 0;
    const treble = binCount - midEnd > 0 ? trebleSum / (binCount - midEnd) : 0;

    const isSilent = rms < 0.01;
    const energy = (bass * 2 + mid + treble * 0.5) / 3.5;
    const beatDetected = beatDetectorRef.current.detect(energy);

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

    animationFrameRef.current = requestAnimationFrame(analyzeAudio);
  }, []);

  // Schedule next audio buffer to play
  const scheduleNextBuffer = useCallback(() => {
    const audioCtx = audioContextRef.current;
    const analyser = analyserRef.current;

    if (!audioCtx || !analyser || audioQueueRef.current.length === 0) {
      isPlayingBufferRef.current = false;
      return;
    }

    isPlayingBufferRef.current = true;
    const buffer = audioQueueRef.current.shift()!;

    const source = audioCtx.createBufferSource();
    source.buffer = buffer;
    source.connect(analyser);

    // Calculate start time for gapless playback
    const currentTime = audioCtx.currentTime;
    const startTime = Math.max(currentTime, nextStartTimeRef.current);
    nextStartTimeRef.current = startTime + buffer.duration;

    source.start(startTime);
    source.onended = () => {
      if (audioQueueRef.current.length > 0) {
        scheduleNextBuffer();
      } else {
        isPlayingBufferRef.current = false;
      }
    };
  }, []);

  // Join a music session
  const joinSession = useCallback(
    async (scope: 'platform' | 'ecosystem' | 'agent', scopeId?: number) => {
      try {
        setError(null);
        setConnectionState('connecting');
        setDebugLogs([]); // Clear previous logs
        statsRef.current = { buffersReceived: 0, buffersPlayed: 0 };
        addDebugLog('info', `Creating session (scope: ${scope}, id: ${scopeId || 'none'})`);

        const response = await api.post('/api/music/session', {
          scope,
          scope_id: scopeId,
        });

        const sessionData = response.data;
        if (sessionData.status !== 'success') {
          throw new Error(sessionData.error || 'Failed to join session');
        }

        addDebugLog('info', `Session created: ${sessionData.session.session_id}`);
        setSession(sessionData.session);

        // Connect to WebSocket
        const sessionId = sessionData.session.session_id;
        const wsBaseUrl = getWebSocketBaseUrl();
        const wsUrl = `${wsBaseUrl}/api/music/stream/${sessionId}`;
        addDebugLog('info', `Connecting to WebSocket: ${wsUrl}`);

        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        const audioCtx = initAudio();
        addDebugLog('info', `AudioContext state: ${audioCtx.state}, sampleRate: ${audioCtx.sampleRate}`);

        if (audioCtx.state === 'suspended') {
          await audioCtx.resume();
          addDebugLog('info', 'AudioContext resumed');
        }

        // Reset playback state
        audioQueueRef.current = [];
        nextStartTimeRef.current = 0;
        beatDetectorRef.current.reset();

        ws.onopen = () => {
          addDebugLog('info', 'WebSocket connected, waiting for audio data...');
          setConnectionState('connected');
          setIsConnected(true);
          setIsPlaying(true);
          animationFrameRef.current = requestAnimationFrame(analyzeAudio);
        };

        ws.onmessage = async (event) => {
          if (event.data instanceof Blob) {
            statsRef.current.buffersReceived++;
            const size = event.data.size;
            addDebugLog('data', `Received audio blob #${statsRef.current.buffersReceived} (${size} bytes)`);
            try {
              const arrayBuffer = await event.data.arrayBuffer();
              const audioBuffer = await audioCtx.decodeAudioData(arrayBuffer.slice(0));
              addDebugLog('data', `Decoded: ${audioBuffer.duration.toFixed(2)}s, ${audioBuffer.numberOfChannels}ch, ${audioBuffer.sampleRate}Hz`);

              // Add to queue
              audioQueueRef.current.push(audioBuffer);
              setConnectionState('streaming');

              // Update stats
              setAudioStats({
                buffersReceived: statsRef.current.buffersReceived,
                buffersPlayed: statsRef.current.buffersPlayed,
                queueLength: audioQueueRef.current.length,
                lastBufferSize: size,
              });

              // Start playback if not already playing
              if (!isPlayingBufferRef.current) {
                addDebugLog('info', 'Starting playback');
                scheduleNextBuffer();
              }
            } catch (e) {
              addDebugLog('error', `Audio decode error: ${e instanceof Error ? e.message : String(e)}`);
            }
          } else {
            try {
              const msg = JSON.parse(event.data);
              addDebugLog('info', `Received message: ${msg.type}`);
              if (msg.type === 'params_update') {
                setSession((prev) =>
                  prev ? { ...prev, params: { ...prev.params, ...msg.params } } : null
                );
              } else if (msg.type === 'session_info') {
                setSession((prev) =>
                  prev ? { ...prev, params: msg.params, listener_count: msg.listener_count } : null
                );
              }
            } catch {
              // Ignore parse errors
            }
          }
        };

        ws.onclose = (event) => {
          addDebugLog('warn', `WebSocket closed: code=${event.code}, reason=${event.reason || 'none'}`);
          setConnectionState('idle');
          setIsConnected(false);
          setIsPlaying(false);
          if (animationFrameRef.current) {
            cancelAnimationFrame(animationFrameRef.current);
          }
        };

        ws.onerror = (event) => {
          addDebugLog('error', `WebSocket error: ${JSON.stringify(event)}`);
          setConnectionState('error');
          setError('Music connection error');
          setIsConnected(false);
        };
      } catch (e) {
        const message = e instanceof Error ? e.message : 'Unknown error';
        addDebugLog('error', `Session error: ${message}`);
        setConnectionState('error');
        setError(message);
        throw e;
      }
    },
    [initAudio, analyzeAudio, scheduleNextBuffer, addDebugLog]
  );

  // Leave session
  const leaveSession = useCallback(() => {
    addDebugLog('info', 'Leaving session');
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    if (animationFrameRef.current) {
      cancelAnimationFrame(animationFrameRef.current);
    }
    audioQueueRef.current = [];
    setSession(null);
    setIsPlaying(false);
    setIsConnected(false);
    setError(null);
    setAudioData(null);
    setConnectionState('idle');
    setAudioStats(null);
  }, [addDebugLog]);

  // Update music parameters
  const updateParams = useCallback(
    async (params: Partial<MusicParams>) => {
      if (!session) return;

      try {
        await api.post('/api/music/session/update', {
          session_id: session.session_id,
          params,
          transition_ms: 2000,
        });
      } catch (e) {
        const message = e instanceof Error ? e.message : 'Failed to update';
        setError(message);
      }
    },
    [session]
  );

  // Volume control
  const setVolume = useCallback((v: number) => {
    setVolumeState(v);
    if (gainRef.current) {
      gainRef.current.gain.value = v;
    }
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      leaveSession();
      if (audioContextRef.current) {
        audioContextRef.current.close();
      }
    };
  }, [leaveSession]);

  return (
    <AmbientMusicContext.Provider
      value={{
        session,
        isPlaying,
        isConnected,
        error,
        audioData,
        volume,
        setVolume,
        joinSession,
        leaveSession,
        updateParams,
        // Debug (dev mode)
        debugLogs,
        connectionState,
        audioStats,
      }}
    >
      {children}
    </AmbientMusicContext.Provider>
  );
};

export default AmbientMusicProvider;
