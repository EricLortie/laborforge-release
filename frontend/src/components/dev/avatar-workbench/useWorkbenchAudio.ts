/**
 * useWorkbenchAudio — audio source manager for the avatar workbench.
 *
 * Owns a single `HTMLAudioElement` (the one we hand to
 * `WireframeAvatarCanvas`). Hides three swappable source types behind
 * a uniform API:
 *
 *   1. **User file** — drop an `.mp3` / `.wav` / `.ogg`; the canvas
 *      reacts to whatever's in it. Closest to real production audio
 *      since speech, music, podcasts all land here.
 *
 *   2. **Generated test signal** — for math verification, not audition.
 *      We synthesize sine sweeps and a 5-vowel formant test inside an
 *      `OfflineAudioContext`, encode the result as a WAV blob, and feed
 *      it back through the same element. The point: a *known* input
 *      with a *known* spectral shape, so when we look at the telemetry
 *      panel we can predict what the math should be doing.
 *
 *   3. **Silence** — explicit zero source. Lets us verify the idle
 *      animation in isolation (no audio coupling) and that the math's
 *      silence-decay path actually drops the face to neutral.
 *
 * The hook does NOT wire the AnalyserNode itself — the canvas owns
 * that. Our job ends at "make `audioElement` play the thing the user
 * picked." That keeps the workbench thin and the canvas's existing
 * audio path untouched.
 *
 * Hot stuff:
 *  - Generated buffers are cached per (kind, params) in a ref, so
 *    flipping back to "sine sweep" after using "vowel test" doesn't
 *    re-synthesize.
 *  - Blob URLs are revoked on swap to avoid leaking them.
 *  - `currentTime` / `duration` / `paused` are exposed for the UI to
 *    drive a scrubber and play/pause button.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

export type SignalKind =
  | 'silence'
  | 'sine-sweep'
  | 'vowel-test'
  | 'beat-test'
  | 'file'

export interface WorkbenchAudioState {
  /** The audio element the canvas should consume. Lives in this hook. */
  audioElement: HTMLAudioElement | null
  /** What kind of source is currently loaded. */
  kind: SignalKind
  /** Optional label for the current source — "AbrhamLincoln.mp3", "Sine sweep 100→2kHz", etc. */
  label: string
  /** Playback state, mirrored from the element. */
  isPlaying: boolean
  /** 0..duration, in seconds. */
  currentTime: number
  /** Duration in seconds, or 0 if unknown / streaming. */
  duration: number
  /** Volume 0..1. */
  volume: number
  /** True while a generated signal is being rendered. */
  isRendering: boolean
  /** Last error (e.g. unsupported file type), or null. */
  error: string | null
}

export interface WorkbenchAudioControls {
  loadFile: (file: File) => Promise<void>
  loadSignal: (kind: Exclude<SignalKind, 'file'>) => Promise<void>
  play: () => Promise<void>
  pause: () => void
  seek: (seconds: number) => void
  setVolume: (v: number) => void
}

const DEFAULT_SAMPLE_RATE = 44100

// --- WAV encoder for OfflineAudioContext output ---------------------------
//
// PCM 16-bit, single-channel. Just enough header to load via
// `URL.createObjectURL` in an HTMLAudioElement.

function encodeWav(buffer: AudioBuffer): Blob {
  const channelData = buffer.getChannelData(0)
  const sampleRate = buffer.sampleRate
  const bytesPerSample = 2
  const dataBytes = channelData.length * bytesPerSample
  const headerBytes = 44
  const totalBytes = headerBytes + dataBytes

  const out = new ArrayBuffer(totalBytes)
  const view = new DataView(out)
  let off = 0

  const writeString = (s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(off++, s.charCodeAt(i))
  }

  writeString('RIFF')
  view.setUint32(off, totalBytes - 8, true); off += 4
  writeString('WAVE')
  writeString('fmt ')
  view.setUint32(off, 16, true); off += 4 // PCM chunk size
  view.setUint16(off, 1, true); off += 2  // PCM format
  view.setUint16(off, 1, true); off += 2  // channels
  view.setUint32(off, sampleRate, true); off += 4
  view.setUint32(off, sampleRate * bytesPerSample, true); off += 4
  view.setUint16(off, bytesPerSample, true); off += 2
  view.setUint16(off, 16, true); off += 2 // bits/sample
  writeString('data')
  view.setUint32(off, dataBytes, true); off += 4

  // Samples
  for (let i = 0; i < channelData.length; i++) {
    const s = Math.max(-1, Math.min(1, channelData[i]))
    view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true)
    off += 2
  }

  return new Blob([out], { type: 'audio/wav' })
}

// --- Test-signal synthesizers ---------------------------------------------

/**
 * Sine sweep 100 Hz → 2000 Hz over `durationSec`. Useful for verifying
 * the loudness curve scales smoothly across the spectrum (the jaw
 * should open at a near-constant amount across the sweep — if it
 * dips into specific frequency bands, the analyser's band weighting
 * is off).
 */
function synthSineSweep(durationSec = 4, sampleRate = DEFAULT_SAMPLE_RATE): Promise<AudioBuffer> {
  return renderOffline(durationSec, sampleRate, (ctx) => {
    const osc = ctx.createOscillator()
    osc.type = 'sine'
    osc.frequency.setValueAtTime(100, 0)
    osc.frequency.exponentialRampToValueAtTime(2000, durationSec)
    const gain = ctx.createGain()
    gain.gain.value = 0.4
    osc.connect(gain).connect(ctx.destination)
    osc.start(0)
    osc.stop(durationSec)
  })
}

/**
 * 5-vowel formant test. Each vowel is 1 second of two sine partials at
 * the canonical F1/F2 frequencies for that vowel (rough Peterson-Barney
 * averages, adult male voice). The canvas's `mouthWide` axis should
 * visibly swing positive on /i/ (high F2) and negative on /u/ (low F2)
 * — that's the JALI second-axis behaviour the new math is built on.
 *
 *   /a/  F1=730  F2=1090   (low-mid balance)
 *   /e/  F1=480  F2=2200   (front, narrow gap → wide mouth)
 *   /i/  F1=270  F2=2300   (very front → very wide)
 *   /o/  F1=570  F2=840    (back → narrow)
 *   /u/  F1=300  F2=870    (very back → very narrow)
 */
function synthVowelTest(sampleRate = DEFAULT_SAMPLE_RATE): Promise<AudioBuffer> {
  const vowels: Array<{ f1: number; f2: number }> = [
    { f1: 730, f2: 1090 }, // /a/
    { f1: 480, f2: 2200 }, // /e/
    { f1: 270, f2: 2300 }, // /i/
    { f1: 570, f2: 840 },  // /o/
    { f1: 300, f2: 870 },  // /u/
  ]
  const durationPerVowel = 1.0
  const totalDuration = vowels.length * durationPerVowel
  return renderOffline(totalDuration, sampleRate, (ctx) => {
    vowels.forEach((vowel, i) => {
      const startTime = i * durationPerVowel
      const endTime = startTime + durationPerVowel

      // F1 oscillator (lower partial, ~60% of energy)
      const f1 = ctx.createOscillator()
      f1.type = 'sine'
      f1.frequency.setValueAtTime(vowel.f1, startTime)
      const g1 = ctx.createGain()
      // Brief envelope so consecutive vowels don't click into each other.
      g1.gain.setValueAtTime(0, startTime)
      g1.gain.linearRampToValueAtTime(0.3, startTime + 0.05)
      g1.gain.setValueAtTime(0.3, endTime - 0.05)
      g1.gain.linearRampToValueAtTime(0, endTime)
      f1.connect(g1).connect(ctx.destination)
      f1.start(startTime)
      f1.stop(endTime)

      // F2 oscillator (upper partial, ~40% of energy)
      const f2 = ctx.createOscillator()
      f2.type = 'sine'
      f2.frequency.setValueAtTime(vowel.f2, startTime)
      const g2 = ctx.createGain()
      g2.gain.setValueAtTime(0, startTime)
      g2.gain.linearRampToValueAtTime(0.2, startTime + 0.05)
      g2.gain.setValueAtTime(0.2, endTime - 0.05)
      g2.gain.linearRampToValueAtTime(0, endTime)
      f2.connect(g2).connect(ctx.destination)
      f2.start(startTime)
      f2.stop(endTime)
    })
  })
}

/**
 * Beat-test: 1-second silence, 0.2s noise burst, 1s silence, 0.2s burst,
 * etc. Lets us check that the jaw attack-curve actually snaps fast
 * (should hit 50% in <8 frames at 60 fps per the unit test) and the
 * release is visibly slower than the attack.
 */
function synthBeatTest(sampleRate = DEFAULT_SAMPLE_RATE): Promise<AudioBuffer> {
  const cycles = 4
  const silence = 0.8
  const burst = 0.2
  const cycle = silence + burst
  const total = cycles * cycle
  return renderOffline(total, sampleRate, (ctx) => {
    for (let i = 0; i < cycles; i++) {
      const burstStart = i * cycle + silence
      // White noise burst via a buffer source.
      const noiseLen = Math.ceil(burst * sampleRate)
      const noiseBuf = ctx.createBuffer(1, noiseLen, sampleRate)
      const data = noiseBuf.getChannelData(0)
      for (let j = 0; j < noiseLen; j++) data[j] = (Math.random() * 2 - 1) * 0.6
      const src = ctx.createBufferSource()
      src.buffer = noiseBuf
      // Light bandpass to make it sound vaguely speech-like rather than
      // hiss — improves the visual feel without complicating the math.
      const filter = ctx.createBiquadFilter()
      filter.type = 'bandpass'
      filter.frequency.value = 800
      filter.Q.value = 0.6
      src.connect(filter).connect(ctx.destination)
      src.start(burstStart)
      src.stop(burstStart + burst)
    }
  })
}

/**
 * Generic offline-render helper. Wires up an `OfflineAudioContext`,
 * invokes a setup callback, renders, and resolves with the buffer.
 */
function renderOffline(
  durationSec: number,
  sampleRate: number,
  setup: (ctx: OfflineAudioContext) => void,
): Promise<AudioBuffer> {
  // OfflineAudioContext signature varies slightly between browsers; the
  // (channels, frames, sampleRate) form is the modern one.
  const ctx = new OfflineAudioContext(1, Math.ceil(durationSec * sampleRate), sampleRate)
  setup(ctx)
  return ctx.startRendering()
}

// --- Hook -----------------------------------------------------------------

export function useWorkbenchAudio(): WorkbenchAudioState & WorkbenchAudioControls {
  // The element. Created once on mount, lives for the lifetime of the
  // workbench. We never replace it — only swap `src`. That keeps the
  // canvas's `createMediaElementSource` call valid (browsers throw if
  // you try to create more than one source per element).
  const audioElRef = useRef<HTMLAudioElement | null>(null)
  if (audioElRef.current === null && typeof window !== 'undefined') {
    const el = new Audio()
    el.crossOrigin = 'anonymous'
    el.preload = 'auto'
    audioElRef.current = el
  }

  const lastObjectUrlRef = useRef<string | null>(null)
  const signalCacheRef = useRef<Partial<Record<SignalKind, string>>>({})

  const [kind, setKind] = useState<SignalKind>('silence')
  const [label, setLabel] = useState<string>('Silence')
  const [isPlaying, setIsPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [volume, setVolumeState] = useState(0.85)
  const [isRendering, setIsRendering] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Wire the element's events to React state.
  useEffect(() => {
    const el = audioElRef.current
    if (!el) return
    const onPlay = () => setIsPlaying(true)
    const onPause = () => setIsPlaying(false)
    const onEnded = () => setIsPlaying(false)
    const onTime = () => setCurrentTime(el.currentTime)
    const onMeta = () => setDuration(Number.isFinite(el.duration) ? el.duration : 0)
    el.addEventListener('play', onPlay)
    el.addEventListener('pause', onPause)
    el.addEventListener('ended', onEnded)
    el.addEventListener('timeupdate', onTime)
    el.addEventListener('loadedmetadata', onMeta)
    el.volume = volume
    return () => {
      el.removeEventListener('play', onPlay)
      el.removeEventListener('pause', onPause)
      el.removeEventListener('ended', onEnded)
      el.removeEventListener('timeupdate', onTime)
      el.removeEventListener('loadedmetadata', onMeta)
    }
    // We want the listener attached once; volume changes are pushed
    // imperatively below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Volume changes flow into the element imperatively.
  useEffect(() => {
    if (audioElRef.current) audioElRef.current.volume = volume
  }, [volume])

  const setObjectUrl = useCallback((url: string) => {
    const el = audioElRef.current
    if (!el) return
    if (lastObjectUrlRef.current && lastObjectUrlRef.current !== url) {
      try { URL.revokeObjectURL(lastObjectUrlRef.current) } catch { /* noop */ }
    }
    lastObjectUrlRef.current = url
    el.src = url
    el.load()
  }, [])

  const loadFile = useCallback(async (file: File) => {
    setError(null)
    try {
      const url = URL.createObjectURL(file)
      setKind('file')
      setLabel(file.name)
      setObjectUrl(url)
    } catch (e: any) {
      setError(e?.message || 'failed to load file')
    }
  }, [setObjectUrl])

  const loadSignal = useCallback(async (k: Exclude<SignalKind, 'file'>) => {
    setError(null)
    const cachedUrl = signalCacheRef.current[k]
    const labelOf: Record<typeof k, string> = {
      silence: 'Silence',
      'sine-sweep': 'Sine sweep · 100 Hz → 2 kHz · 4s',
      'vowel-test': 'Vowel formants · /a/ /e/ /i/ /o/ /u/ · 5s',
      'beat-test': 'Beat test · 4× noise bursts',
    }

    if (k === 'silence') {
      const el = audioElRef.current
      if (!el) return
      el.pause()
      el.removeAttribute('src')
      el.load()
      setKind('silence')
      setLabel(labelOf.silence)
      setDuration(0)
      setCurrentTime(0)
      return
    }

    if (cachedUrl) {
      setKind(k)
      setLabel(labelOf[k])
      setObjectUrl(cachedUrl)
      return
    }

    try {
      setIsRendering(true)
      let buf: AudioBuffer
      if (k === 'sine-sweep') buf = await synthSineSweep()
      else if (k === 'vowel-test') buf = await synthVowelTest()
      else if (k === 'beat-test') buf = await synthBeatTest()
      else throw new Error(`unknown signal kind: ${k}`)
      const blob = encodeWav(buf)
      const url = URL.createObjectURL(blob)
      signalCacheRef.current[k] = url
      setKind(k)
      setLabel(labelOf[k])
      setObjectUrl(url)
    } catch (e: any) {
      setError(e?.message || `failed to render ${k}`)
    } finally {
      setIsRendering(false)
    }
  }, [setObjectUrl])

  const play = useCallback(async () => {
    const el = audioElRef.current
    if (!el || !el.src) return
    try {
      await el.play()
    } catch (e: any) {
      setError(e?.message || 'playback failed')
    }
  }, [])

  const pause = useCallback(() => {
    audioElRef.current?.pause()
  }, [])

  const seek = useCallback((seconds: number) => {
    const el = audioElRef.current
    if (!el) return
    el.currentTime = Math.max(0, Math.min(seconds, el.duration || 0))
  }, [])

  const setVolume = useCallback((v: number) => {
    setVolumeState(Math.max(0, Math.min(1, v)))
  }, [])

  // Cleanup on unmount.
  useEffect(() => {
    return () => {
      Object.values(signalCacheRef.current).forEach((url) => {
        if (url) try { URL.revokeObjectURL(url) } catch { /* noop */ }
      })
      signalCacheRef.current = {}
      if (lastObjectUrlRef.current) {
        try { URL.revokeObjectURL(lastObjectUrlRef.current) } catch { /* noop */ }
      }
    }
  }, [])

  return useMemo<WorkbenchAudioState & WorkbenchAudioControls>(() => ({
    audioElement: audioElRef.current,
    kind,
    label,
    isPlaying,
    currentTime,
    duration,
    volume,
    isRendering,
    error,
    loadFile,
    loadSignal,
    play,
    pause,
    seek,
    setVolume,
  }), [kind, label, isPlaying, currentTime, duration, volume, isRendering, error, loadFile, loadSignal, play, pause, seek, setVolume])
}
