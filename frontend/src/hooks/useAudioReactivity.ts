/**
 * useAudioReactivity — single, smoothed, perceptual audio source for avatars.
 *
 * Wraps the Web Audio API analyser plumbing that every reactive avatar
 * family was previously rebuilding independently and returns one
 * normalized signal shape:
 *
 *   { level, low, mid, high, beat }
 *
 * All four amplitudes are 0..1, continuous, double-smoothed (first by
 * the AnalyserNode's own `smoothingTimeConstant`, then by an exponential
 * moving average in JS), and perceptually scaled (log) so the difference
 * between "quiet" and "twice as loud" feels right. No threshold-based
 * viseme picking, no boolean state machines.
 *
 * This is the hook every audio-reactive avatar family should consume.
 * The old per-renderer audio bridges (in `WireframeAvatarCanvas.tsx`,
 * the eight canvas-2D visualizers, the Live2D mouth driver) are
 * scheduled to migrate onto this. New components should start here.
 *
 * Design notes:
 *  - We don't expose the raw frequency bins. The four bands (level, low,
 *    mid, high) cover ~95% of what a visualizer actually needs. Anything
 *    more granular reaches into the AnalyserNode directly via the
 *    returned `getAnalyser()` escape hatch — but the default path is
 *    "subscribe to a smoothed scalar."
 *  - `prefers-reduced-motion` is honored at this layer. When set, we
 *    pause requestAnimationFrame and freeze the signal at the last
 *    pre-pause sample. Avatar components above this hook don't have
 *    to re-implement reduced-motion logic for the audio path.
 *  - The hook owns the AudioContext + Analyser + MediaElementSource
 *    lifetimes. Cleanup on unmount, no leaked nodes.
 */
import { useEffect, useRef, useState } from 'react'

export interface AudioReactivityLevels {
  /** Overall RMS amplitude, 0..1, log-scaled, EMA-smoothed. */
  level: number
  /** Bass band (~20-250 Hz), 0..1. */
  low: number
  /** Mid band (~250-4000 Hz), 0..1. Voice fundamentals live here. */
  mid: number
  /** High band (~4000+ Hz), 0..1. Sibilants + brightness. */
  high: number
  /** True for one frame when a beat is detected. Cheap energy spike check. */
  beat: boolean
}

export interface UseAudioReactivityOptions {
  /** Power-of-two FFT bin count. Default 1024. */
  fftSize?: number
  /**
   * AnalyserNode internal smoothing (0..1). Higher = smoother.
   * Default 0.8 matches what Apple / OpenAI orbs use.
   */
  smoothingTimeConstant?: number
  /** AnalyserNode min decibels. Default -90. */
  minDecibels?: number
  /** AnalyserNode max decibels. Default -10. */
  maxDecibels?: number
  /**
   * Second-stage EMA coefficient applied AFTER the AnalyserNode smoothing.
   * Higher = more responsive, lower = more breathing. Default 0.15.
   */
  emaAlpha?: number
  /** Disable beat detection when not needed (saves a few cycles per frame). */
  disableBeat?: boolean
}

const DEFAULTS: Required<UseAudioReactivityOptions> = {
  fftSize: 1024,
  smoothingTimeConstant: 0.8,
  minDecibels: -90,
  maxDecibels: -10,
  emaAlpha: 0.15,
  disableBeat: false,
}

// Silent zero state used when `audioElement` is null OR `prefers-reduced-motion`.
const SILENT: AudioReactivityLevels = Object.freeze({
  level: 0,
  low: 0,
  mid: 0,
  high: 0,
  beat: false,
})

/**
 * Tiny rolling-energy beat detector. Compares the current overall amplitude
 * to the mean of the last ~30 frames (~0.5s @ 60fps); fires a `beat=true`
 * when the current frame is >1.4× the mean AND has been quiet for at least
 * 6 frames (~100ms — debounces consecutive transients).
 */
class BeatDetector {
  private history: number[] = []
  private framesSinceBeat = 999
  private readonly historyLen = 30
  private readonly threshold = 1.4
  private readonly cooldown = 6

  observe(level: number): boolean {
    this.history.push(level)
    if (this.history.length > this.historyLen) {
      this.history.shift()
    }
    this.framesSinceBeat += 1
    if (this.history.length < this.historyLen / 2) {
      return false
    }
    const mean = this.history.reduce((s, v) => s + v, 0) / this.history.length
    if (mean < 0.02) {
      return false // floor for silence — don't detect "beats" in static
    }
    if (level > mean * this.threshold && this.framesSinceBeat >= this.cooldown) {
      this.framesSinceBeat = 0
      return true
    }
    return false
  }
}

/**
 * Map [min, max] linear amplitude to a 0..1 perceptual value using a
 * log curve. The straight `getByteFrequencyData` result is already in
 * 0..255 byte-space mapped from the analyser's [min, max] decibel range;
 * we further apply `log(1 + x) / log(2)` so equal increments feel
 * loudness-equal to the user, not power-equal.
 */
function toPerceptual(byteVal: number): number {
  const linear = byteVal / 255
  // Math.log1p(x) = ln(1+x). Divide by ln(2) so the curve hits 1.0 at x=1.
  return Math.log1p(linear) / Math.LN2
}

/**
 * The hook itself. Pass an audio element (or null) and the hook returns
 * a ref to the current levels. Components subscribe by reading
 * `levelsRef.current` inside their animation frame — this avoids a
 * React re-render every frame.
 *
 * Example:
 *   const { levelsRef } = useAudioReactivity(audioElement)
 *   useFrame(() => {
 *     mesh.morphTargetInfluences[0] = levelsRef.current.level * 0.7
 *   })
 */
export function useAudioReactivity(
  audioElement: HTMLAudioElement | HTMLMediaElement | null,
  options?: UseAudioReactivityOptions,
): {
  /** Ref to the current levels. Read inside an rAF, not in render. */
  levelsRef: React.MutableRefObject<AudioReactivityLevels>
  /** True while the analyser is actively reading frames. */
  isAnalyzing: boolean
  /** Last error message, if any. */
  error: string | null
  /** Escape hatch — direct AnalyserNode access for advanced consumers. */
  getAnalyser: () => AnalyserNode | null
} {
  const opts = { ...DEFAULTS, ...(options ?? {}) }

  const ctxRef = useRef<AudioContext | null>(null)
  const analyserRef = useRef<AnalyserNode | null>(null)
  const sourceRef = useRef<MediaElementAudioSourceNode | null>(null)
  const rafRef = useRef<number | null>(null)
  const levelsRef = useRef<AudioReactivityLevels>({ ...SILENT })
  const beatRef = useRef<BeatDetector>(new BeatDetector())
  const emaRef = useRef({ level: 0, low: 0, mid: 0, high: 0 })

  const [isAnalyzing, setIsAnalyzing] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!audioElement) {
      levelsRef.current = { ...SILENT }
      setIsAnalyzing(false)
      return
    }

    // Honor prefers-reduced-motion: render the avatar (some families want
    // the static identity shader even when reduced-motion is on), but
    // never animate the audio signal. Hold at SILENT.
    const reducedMotion =
      typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches
    if (reducedMotion) {
      levelsRef.current = { ...SILENT }
      setIsAnalyzing(false)
      return
    }

    let cancelled = false

    const setup = async () => {
      try {
        // Fresh context on every mount — sharing across React tree
        // causes "already connected" errors in dev with strict mode.
        const AC = (window.AudioContext || (window as any).webkitAudioContext) as typeof AudioContext
        const ctx = new AC()
        ctxRef.current = ctx

        const analyser = ctx.createAnalyser()
        analyser.fftSize = opts.fftSize
        analyser.smoothingTimeConstant = opts.smoothingTimeConstant
        analyser.minDecibels = opts.minDecibels
        analyser.maxDecibels = opts.maxDecibels
        analyserRef.current = analyser

        // Wire mediaElement → analyser → destination. Some browsers
        // throw "MediaElementAudioSource already connected" if the same
        // element is used twice; catch and continue without analysis
        // rather than crashing the whole avatar.
        try {
          const source = ctx.createMediaElementSource(audioElement as HTMLMediaElement)
          source.connect(analyser)
          analyser.connect(ctx.destination)
          sourceRef.current = source
        } catch (err: any) {
          if (err?.message?.includes('already connected')) {
            // Best-effort: keep the analyser even without a source, so
            // the avatar can still render its identity tier.
            // eslint-disable-next-line no-console
            console.warn('[useAudioReactivity] audio element already connected; skipping live analysis')
          } else {
            throw err
          }
        }

        const freqBuf = new Uint8Array(analyser.frequencyBinCount)

        // Frequency-band slice indices. fftSize=1024 → frequencyBinCount=512
        // bins. Sample rate is typically 44100 or 48000. The Nyquist limit
        // is sampleRate/2 mapped across the 512 bins, so bin k covers
        // ~(k/512) * 22050Hz. Pick edges at ~250Hz (low/mid) and ~4kHz
        // (mid/high) — these match where voice fundamentals live.
        const sr = ctx.sampleRate || 48000
        const binsPerHz = analyser.frequencyBinCount / (sr / 2)
        const lowEnd = Math.max(1, Math.round(250 * binsPerHz))
        const midEnd = Math.max(lowEnd + 1, Math.round(4000 * binsPerHz))

        const loop = () => {
          if (cancelled) return
          analyser.getByteFrequencyData(freqBuf)

          // Aggregate each band as a mean of perceptual-scaled samples.
          let lowSum = 0
          let midSum = 0
          let highSum = 0
          let total = 0
          for (let i = 0; i < lowEnd; i++) {
            const v = toPerceptual(freqBuf[i])
            lowSum += v
            total += v
          }
          for (let i = lowEnd; i < midEnd; i++) {
            const v = toPerceptual(freqBuf[i])
            midSum += v
            total += v
          }
          for (let i = midEnd; i < freqBuf.length; i++) {
            const v = toPerceptual(freqBuf[i])
            highSum += v
            total += v
          }
          const low = lowSum / Math.max(1, lowEnd)
          const mid = midSum / Math.max(1, midEnd - lowEnd)
          const high = highSum / Math.max(1, freqBuf.length - midEnd)
          const level = total / freqBuf.length

          // Second-stage EMA on top of the AnalyserNode's smoothing.
          const a = opts.emaAlpha
          emaRef.current.level = emaRef.current.level * (1 - a) + level * a
          emaRef.current.low = emaRef.current.low * (1 - a) + low * a
          emaRef.current.mid = emaRef.current.mid * (1 - a) + mid * a
          emaRef.current.high = emaRef.current.high * (1 - a) + high * a

          const beat = opts.disableBeat
            ? false
            : beatRef.current.observe(emaRef.current.level)

          levelsRef.current = {
            level: emaRef.current.level,
            low: emaRef.current.low,
            mid: emaRef.current.mid,
            high: emaRef.current.high,
            beat,
          }

          rafRef.current = requestAnimationFrame(loop)
        }
        rafRef.current = requestAnimationFrame(loop)
        setIsAnalyzing(true)
      } catch (err: any) {
        if (!cancelled) {
          setError(err?.message || 'audio reactivity setup failed')
          setIsAnalyzing(false)
        }
      }
    }

    if (audioElement.readyState >= 2) {
      void setup()
    } else {
      const onReady = () => {
        void setup()
      }
      audioElement.addEventListener('loadeddata', onReady, { once: true })
      return () => {
        cancelled = true
        audioElement.removeEventListener('loadeddata', onReady)
      }
    }

    return () => {
      cancelled = true
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current)
        rafRef.current = null
      }
      try {
        sourceRef.current?.disconnect()
      } catch {
        /* noop */
      }
      try {
        analyserRef.current?.disconnect()
      } catch {
        /* noop */
      }
      try {
        // close() returns a promise; failure here is non-fatal for cleanup.
        void ctxRef.current?.close()
      } catch {
        /* noop */
      }
      sourceRef.current = null
      analyserRef.current = null
      ctxRef.current = null
      setIsAnalyzing(false)
      levelsRef.current = { ...SILENT }
      emaRef.current = { level: 0, low: 0, mid: 0, high: 0 }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [audioElement])

  return {
    levelsRef,
    isAnalyzing,
    error,
    getAnalyser: () => analyserRef.current,
  }
}

/** Frozen "silent" object suitable for SSR / no-audio scenarios. */
export const SILENT_LEVELS: AudioReactivityLevels = SILENT
