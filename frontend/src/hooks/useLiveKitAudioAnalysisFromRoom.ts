import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Room, RoomEvent } from 'livekit-client'
import type { AudioAnalysisData } from '../types/audioVisualizer'

/**
 * LiveKit audio analysis driven by an explicit Room instance.
 *
 * `useLiveKitAudioAnalysis` reads from the `LiveKitRoom` React context (via
 * `useRoomContext`/`useParticipants`/`useLocalParticipant`). Our voice path
 * creates the Room imperatively via `useLiveKitVoice` and never mounts
 * `LiveKitRoom`, so the context hooks return null and the visualizer would
 * sit quiescent.
 *
 * This hook does the same level → AudioAnalysisData conversion but reads
 * participants and audio levels off the Room instance directly. It can be
 * called from any component that has access to the connected Room.
 */

export interface UseLiveKitAudioAnalysisFromRoomOptions {
  /** Include local participant (mic) audio level */
  showLocal?: boolean
  /** Include remote participants (agent) audio levels */
  showRemote?: boolean
  /** Smoothing factor 0-1 (higher = smoother, slower) */
  smoothing?: number
  /** Threshold below which the channel reads as silent (0-1) */
  threshold?: number
  /** Enable beat detection on level spikes */
  detectBeats?: boolean
  /** Beat sensitivity (delta required to register a beat) */
  beatSensitivity?: number
}

export interface LiveKitAudioAnalysisFromRoomResult {
  audioData: AudioAnalysisData | null
  audioLevel: number
  isActive: boolean
  localLevel: number
  remoteLevel: number
}

function generateFrequencyData(level: number, binCount: number = 128): Uint8Array {
  const data = new Uint8Array(binCount)
  const time = Date.now() / 1000
  for (let i = 0; i < binCount; i++) {
    const freqRatio = i / binCount
    const baseAmplitude = level * 255
    const decay = Math.exp(-freqRatio * 2.5)
    const wobble = Math.sin(time * 4 + i * 0.3) * 0.15 + 0.85
    data[i] = Math.min(255, Math.floor(baseAmplitude * decay * wobble))
  }
  return data
}

function generateTimeDomainData(level: number, samples: number = 128): Uint8Array {
  const data = new Uint8Array(samples)
  const time = Date.now() / 1000
  const amplitude = level * 127
  for (let i = 0; i < samples; i++) {
    const phase = (i / samples) * Math.PI * 4 + time * 10
    const wave = Math.sin(phase) + Math.sin(phase * 2.3) * 0.3 + Math.sin(phase * 3.7) * 0.15
    const normalized = wave / 1.45
    data[i] = Math.floor(128 + normalized * amplitude)
  }
  return data
}

export function useLiveKitAudioAnalysisFromRoom(
  room: Room | null,
  {
    showLocal = true,
    showRemote = true,
    smoothing = 0.3,
    threshold = 0.02,
    detectBeats = true,
    beatSensitivity = 0.3,
  }: UseLiveKitAudioAnalysisFromRoomOptions = {},
): LiveKitAudioAnalysisFromRoomResult {
  const [audioLevel, setAudioLevel] = useState(0)
  const [localLevel, setLocalLevel] = useState(0)
  const [remoteLevel, setRemoteLevel] = useState(0)

  const prevLevelRef = useRef(0)
  const beatCooldownRef = useRef(false)
  const [beatDetected, setBeatDetected] = useState(false)
  const smoothedLevelRef = useRef(0)

  const updateLevels = useCallback(() => {
    if (!room) {
      setAudioLevel(0)
      setLocalLevel(0)
      setRemoteLevel(0)
      smoothedLevelRef.current = 0
      return
    }

    let maxLocal = 0
    let maxRemote = 0

    if (showLocal && room.localParticipant) {
      maxLocal = room.localParticipant.audioLevel || 0
    }

    if (showRemote) {
      room.remoteParticipants.forEach((participant) => {
        const level = participant.audioLevel || 0
        if (level > maxRemote) maxRemote = level
      })
    }

    const rawLevel = Math.max(maxLocal, maxRemote)
    const smoothed = smoothedLevelRef.current * smoothing + rawLevel * (1 - smoothing)
    smoothedLevelRef.current = smoothed

    setLocalLevel(maxLocal)
    setRemoteLevel(maxRemote)
    setAudioLevel(smoothed)

    if (detectBeats && !beatCooldownRef.current) {
      const delta = smoothed - prevLevelRef.current
      if (delta > beatSensitivity && smoothed > threshold * 2) {
        setBeatDetected(true)
        beatCooldownRef.current = true
        setTimeout(() => setBeatDetected(false), 50)
        setTimeout(() => {
          beatCooldownRef.current = false
        }, 150)
      }
    }
    prevLevelRef.current = smoothed
  }, [room, showLocal, showRemote, smoothing, threshold, detectBeats, beatSensitivity])

  useEffect(() => {
    if (!room) {
      smoothedLevelRef.current = 0
      setAudioLevel(0)
      setLocalLevel(0)
      setRemoteLevel(0)
      return
    }

    room.on(RoomEvent.ActiveSpeakersChanged, updateLevels)
    const interval = setInterval(updateLevels, 50)

    return () => {
      room.off(RoomEvent.ActiveSpeakersChanged, updateLevels)
      clearInterval(interval)
    }
  }, [room, updateLevels])

  const audioData = useMemo<AudioAnalysisData | null>(() => {
    if (!room) return null
    const level = audioLevel
    const isActive = level > threshold
    const frequencyData = generateFrequencyData(level)
    const timeDomainData = generateTimeDomainData(level)

    const binCount = frequencyData.length
    const bassEnd = Math.floor(binCount * 0.15)
    const midEnd = Math.floor(binCount * 0.5)
    let bassSum = 0
    let midSum = 0
    let trebleSum = 0
    for (let i = 0; i < binCount; i++) {
      const normalized = frequencyData[i] / 255
      if (i < bassEnd) bassSum += normalized
      else if (i < midEnd) midSum += normalized
      else trebleSum += normalized
    }

    return {
      frequencyData,
      timeDomainData,
      rms: level,
      peak: Math.min(1, level * 1.2),
      bass: bassSum / Math.max(1, bassEnd),
      mid: midSum / Math.max(1, midEnd - bassEnd),
      treble: trebleSum / Math.max(1, binCount - midEnd),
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

export default useLiveKitAudioAnalysisFromRoom
