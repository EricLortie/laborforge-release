import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState
} from 'react'
import { useLocalParticipant, useParticipants, useRoomContext } from '@livekit/components-react'
import { RoomEvent } from 'livekit-client'
import type { AudioAnalysisData } from '../types/audioVisualizer'
/**
 * LiveKit Audio Analysis Hook
 *
 * Converts LiveKit participant audio levels to AudioAnalysisData format,
 * enabling integration with the existing visualizer system.
 *
 * This bridges the gap between:
 * - LiveKit's audio level API (simple 0-1 values from participants)
 * - AudioVisualizer's AudioAnalysisData format (frequency bins, bands, beat detection)
 *
 * @example
 * ```tsx
 * function MyComponent() {
 *   const audioData = useLiveKitAudioAnalysis({
 *     showLocal: true,
 *     showRemote: true,
 *   })
 *
 *   return (
 *     <GameAudioVisualizer
 *       type="orb"
 *       style="neon"
 *       audioData={audioData}
 *     />
 *   )
 * }
 * ```
 */



/** Options for the LiveKit audio analysis hook */
export interface UseLiveKitAudioAnalysisOptions {
  /** Include local participant's audio level */
  showLocal?: boolean
  /** Include remote participants' audio levels */
  showRemote?: boolean
  /** Smoothing factor for level transitions (0-1, higher = smoother) */
  smoothing?: number
  /** Minimum level threshold to trigger activity (0-1) */
  threshold?: number
  /** Enable beat detection based on level spikes */
  detectBeats?: boolean
  /** Beat detection sensitivity (lower = more sensitive) */
  beatSensitivity?: number
}

/** Extended return with additional LiveKit-specific info */
export interface LiveKitAudioAnalysisResult {
  /** Audio analysis data compatible with AudioVisualizer */
  audioData: AudioAnalysisData | null
  /** Current aggregated audio level (0-1) */
  audioLevel: number
  /** Whether any participant is actively speaking */
  isActive: boolean
  /** Local participant's audio level */
  localLevel: number
  /** Highest remote participant's audio level */
  remoteLevel: number
}

/**
 * Generates synthetic frequency data from a single audio level.
 * Creates a realistic-looking frequency distribution for visualization.
 */
function generateFrequencyData(level: number, binCount: number = 128): Uint8Array {
  const data = new Uint8Array(binCount)
  const time = Date.now() / 1000

  for (let i = 0; i < binCount; i++) {
    // Create frequency falloff (lower frequencies typically louder)
    const frequencyFactor = 1 - (i / binCount) * 0.7

    // Add some wave-like variation
    const waveOffset = Math.sin(time * 3 + i * 0.2) * 0.15
    const wave2 = Math.sin(time * 5 + i * 0.1) * 0.1

    // Randomize slightly for organic feel
    const noise = (Math.random() - 0.5) * 0.1

    // Calculate bin value
    const binLevel = level * frequencyFactor * (1 + waveOffset + wave2 + noise)
    data[i] = Math.min(255, Math.max(0, Math.floor(binLevel * 255)))
  }

  return data
}

/**
 * Generates synthetic time domain data (waveform) from audio level.
 */
function generateTimeDomainData(level: number, samples: number = 128): Uint8Array {
  const data = new Uint8Array(samples)
  const time = Date.now() / 1000
  const amplitude = level * 127 // Max amplitude from center

  for (let i = 0; i < samples; i++) {
    const phase = (i / samples) * Math.PI * 4 + time * 10
    const wave = Math.sin(phase) + Math.sin(phase * 2.3) * 0.3 + Math.sin(phase * 3.7) * 0.15
    const normalized = wave / 1.45 // Normalize to -1 to 1
    data[i] = Math.floor(128 + normalized * amplitude)
  }

  return data
}

/**
 * Hook that converts LiveKit audio levels to AudioAnalysisData format.
 *
 * Use this to integrate LiveKit voice with the existing visualizer system.
 */
export function useLiveKitAudioAnalysis({
  showLocal = true,
  showRemote = true,
  smoothing = 0.3,
  threshold = 0.02,
  detectBeats = true,
  beatSensitivity = 0.3,
}: UseLiveKitAudioAnalysisOptions = {}): LiveKitAudioAnalysisResult {
  const room = useRoomContext()
  const { localParticipant } = useLocalParticipant()
  const participants = useParticipants()

  const [audioLevel, setAudioLevel] = useState(0)
  const [localLevel, setLocalLevel] = useState(0)
  const [remoteLevel, setRemoteLevel] = useState(0)

  // Beat detection state
  const prevLevelRef = useRef(0)
  const beatCooldownRef = useRef(false)
  const [beatDetected, setBeatDetected] = useState(false)

  // Smoothed level for transitions
  const smoothedLevelRef = useRef(0)

  // Update audio levels from participants
  const updateLevels = useCallback(() => {
    let maxLocal = 0
    let maxRemote = 0

    // Check local participant
    if (showLocal && localParticipant) {
      maxLocal = localParticipant.audioLevel || 0
    }

    // Check remote participants
    if (showRemote) {
      participants.forEach((p) => {
        if (p.identity !== localParticipant?.identity) {
          const level = p.audioLevel || 0
          maxRemote = Math.max(maxRemote, level)
        }
      })
    }

    // Combined level
    const rawLevel = Math.max(maxLocal, maxRemote)

    // Apply smoothing
    const smoothed = smoothedLevelRef.current * smoothing + rawLevel * (1 - smoothing)
    smoothedLevelRef.current = smoothed

    setLocalLevel(maxLocal)
    setRemoteLevel(maxRemote)
    setAudioLevel(smoothed)

    // Beat detection
    if (detectBeats && !beatCooldownRef.current) {
      const delta = smoothed - prevLevelRef.current
      if (delta > beatSensitivity && smoothed > threshold * 2) {
        setBeatDetected(true)
        beatCooldownRef.current = true

        // Clear beat after short duration
        setTimeout(() => setBeatDetected(false), 50)
        // Cooldown before next beat can trigger
        setTimeout(() => { beatCooldownRef.current = false }, 150)
      }
    }

    prevLevelRef.current = smoothed
  }, [
    showLocal,
    showRemote,
    localParticipant,
    participants,
    smoothing,
    threshold,
    detectBeats,
    beatSensitivity,
  ])

  // Subscribe to room events and poll for updates
  useEffect(() => {
    if (!room) return

    room.on(RoomEvent.ActiveSpeakersChanged, updateLevels)

    // Poll for smoother updates
    const interval = setInterval(updateLevels, 50)

    return () => {
      room.off(RoomEvent.ActiveSpeakersChanged, updateLevels)
      clearInterval(interval)
    }
  }, [room, updateLevels])

  // Generate AudioAnalysisData from current level
  const audioData = useMemo<AudioAnalysisData | null>(() => {
    // Return null if no room connection
    if (!room) return null

    const level = audioLevel
    const isActive = level > threshold

    // Generate synthetic frequency and time domain data
    const frequencyData = generateFrequencyData(level)
    const timeDomainData = generateTimeDomainData(level)

    // Calculate frequency bands
    const binCount = frequencyData.length
    const bassEnd = Math.floor(binCount * 0.15)
    const midEnd = Math.floor(binCount * 0.5)

    let bassSum = 0, midSum = 0, trebleSum = 0
    for (let i = 0; i < binCount; i++) {
      const normalized = frequencyData[i] / 255
      if (i < bassEnd) {
        bassSum += normalized
      } else if (i < midEnd) {
        midSum += normalized
      } else {
        trebleSum += normalized
      }
    }

    return {
      frequencyData,
      timeDomainData,
      rms: level,
      peak: Math.min(1, level * 1.2),
      bass: bassSum / bassEnd,
      mid: midSum / (midEnd - bassEnd),
      treble: trebleSum / (binCount - midEnd),
      isSilent: !isActive,
      beatDetected,
    }
  }, [room, audioLevel, threshold, beatDetected])

  return {
    audioData,
    audioLevel,
    isActive: audioLevel > threshold,
    localLevel,
    remoteLevel,
  }
}

/**
 * Simple hook that returns just the audio level (0-1) from LiveKit.
 * Use for basic visualizations that don't need full AudioAnalysisData.
 */
export function useLiveKitAudioLevel(options?: UseLiveKitAudioAnalysisOptions): number {
  const { audioLevel } = useLiveKitAudioAnalysis(options)
  return audioLevel
}

export default useLiveKitAudioAnalysis
