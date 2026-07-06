/**
 * TelemetryCard — live audio features + face params, updated at rAF.
 *
 * Bars don't go through React state. The canvas pushes (features, params)
 * into a ref via `onAudioFrame`; we tick rAF here and write `style.width`
 * directly on each bar element. This keeps the panel doing real work at
 * 60 Hz without dragging the React reconciler into the audio loop.
 *
 * Layout: three stacked sections.
 *   1. Audio Features — RMS, low/mid/high bands, pitch, log-perceptual
 *      loudness (which is what the new math actually uses for jaw drop)
 *   2. Face Params — the 7 outputs (`jawOpen`, `mouthWide`, `smile`,
 *      `browUp`, `browPinch`, `headNod`, `headTilt`) with their tuning
 *      gains shown as faint reference marks so you can SEE when a
 *      parameter is saturating against its envelope
 *   3. Performance — FPS counter from a sliding window; surfaces math
 *      problems that are actually perf problems
 */
import React, { useEffect, useImperativeHandle, useMemo, useRef } from 'react'
import { Box, Stack, Typography } from '@mui/material'
import { GameCard } from '../../game'
import {
  AUDIO_PARAM_TUNING,
  toPerceptualLoudness,
} from '../../avatar/AudioToParams'
import type { AudioFeatures, FaceParams } from '../../../types/avatar'

export interface TelemetrySample {
  features: AudioFeatures
  params: FaceParams
  timestampMs: number
}

export interface TelemetryHandle {
  /** Canvas calls this each frame with the latest sample. Cheap; no React rerender. */
  push: (features: AudioFeatures, params: FaceParams) => void
}

// --- Bar config ----------------------------------------------------------
//
// Each bar lists: the label, a function to extract a 0..1 fill from the
// latest sample, and an optional "saturation mark" (where the bar should
// visually peak — beyond that we colour the overflow red so a saturating
// parameter is obvious).

type BarSpec = {
  key: string
  label: string
  /** Returns a normalized 0..1 for the bar fill. */
  getValue: (s: TelemetrySample) => number
  /** Returns the unit string for the readout — "0.42", "150 Hz", etc. */
  format: (s: TelemetrySample) => string
  /** Saturation mark (0..1). When the value hits this, the bar caps. */
  satMark?: number
  /** Bar tint. CSS color string. */
  color: string
  /** Negative-allowed (centered) bar? For mouthWide, head sway. */
  bipolar?: boolean
}

const AUDIO_FEATURE_BARS: BarSpec[] = [
  {
    key: 'rms',
    label: 'RMS',
    getValue: (s) => clamp01(s.features.rms),
    format: (s) => s.features.rms.toFixed(3),
    color: 'var(--game-primary, #00f0ff)',
  },
  {
    key: 'loudness',
    label: 'Loudness (log)',
    getValue: (s) => toPerceptualLoudness(s.features.rms),
    format: (s) => toPerceptualLoudness(s.features.rms).toFixed(3),
    color: 'var(--game-accent, #00ffcc)',
  },
  {
    key: 'energyLow',
    label: 'Band · low (≲250 Hz)',
    getValue: (s) => clamp01(s.features.energyLow / 255),
    format: (s) => `${Math.round(s.features.energyLow)} / 255`,
    color: 'var(--game-danger, #ff4070)',
  },
  {
    key: 'energyMid',
    label: 'Band · mid (250 – 4 k Hz)',
    getValue: (s) => clamp01(s.features.energyMid / 255),
    format: (s) => `${Math.round(s.features.energyMid)} / 255`,
    color: 'var(--game-warning, #ffaa00)',
  },
  {
    key: 'energyHigh',
    label: 'Band · high (≳4 kHz)',
    getValue: (s) => clamp01(s.features.energyHigh / 255),
    format: (s) => `${Math.round(s.features.energyHigh)} / 255`,
    color: 'var(--game-success, #00ff88)',
  },
  {
    key: 'pitch',
    label: 'Pitch (Hz)',
    getValue: (s) => clamp01(Math.min(s.features.pitch / 1000, 1)),
    format: (s) => `${Math.round(s.features.pitch)} Hz`,
    color: 'var(--game-info, #00aaff)',
  },
]

const FACE_PARAM_BARS: BarSpec[] = [
  {
    key: 'jawOpen',
    label: 'jawOpen',
    getValue: (s) => clamp01(s.params.jawOpen),
    format: (s) => s.params.jawOpen.toFixed(3),
    satMark: 1.0,
    color: 'var(--game-primary, #00f0ff)',
  },
  {
    key: 'mouthWide',
    label: 'mouthWide (vowel axis)',
    getValue: (s) => clamp01((s.params.mouthWide + AUDIO_PARAM_TUNING.mouthWideRange) / (2 * AUDIO_PARAM_TUNING.mouthWideRange)),
    format: (s) => s.params.mouthWide.toFixed(3),
    satMark: 1.0,
    color: 'var(--game-accent, #00ffcc)',
    bipolar: true,
  },
  {
    key: 'browUp',
    label: 'browUp',
    getValue: (s) => clamp01(s.params.browUp / AUDIO_PARAM_TUNING.browGain),
    format: (s) => s.params.browUp.toFixed(3),
    satMark: 1.0,
    color: 'var(--game-warning, #ffaa00)',
  },
  {
    key: 'browPinch',
    label: 'browPinch',
    getValue: (s) => clamp01(s.params.browPinch / AUDIO_PARAM_TUNING.browPinchGain),
    format: (s) => s.params.browPinch.toFixed(3),
    satMark: 1.0,
    color: 'var(--game-danger, #ff4070)',
  },
  {
    key: 'smile',
    label: 'smile (sustained)',
    getValue: (s) => clamp01(s.params.smile / AUDIO_PARAM_TUNING.speakingSmileGain),
    format: (s) => s.params.smile.toFixed(3),
    satMark: 1.0,
    color: 'var(--game-success, #00ff88)',
  },
  {
    key: 'headNod',
    label: 'headNod',
    getValue: (s) => clamp01((s.params.headNod + AUDIO_PARAM_TUNING.headNodGain) / (2 * AUDIO_PARAM_TUNING.headNodGain)),
    format: (s) => s.params.headNod.toFixed(3),
    satMark: 1.0,
    color: 'var(--game-info, #00aaff)',
    bipolar: true,
  },
  {
    key: 'headTilt',
    label: 'headTilt',
    getValue: (s) => clamp01((s.params.headTilt + AUDIO_PARAM_TUNING.headTiltGain) / (2 * AUDIO_PARAM_TUNING.headTiltGain)),
    format: (s) => s.params.headTilt.toFixed(3),
    satMark: 1.0,
    color: 'var(--game-info, #00aaff)',
    bipolar: true,
  },
]

const EMPTY_SAMPLE: TelemetrySample = {
  features: { rms: 0, pitch: 0, energyLow: 0, energyMid: 0, energyHigh: 0 },
  params: { jawOpen: 0, mouthWide: 0, smile: 0, browUp: 0, browPinch: 0, headNod: 0, headTilt: 0 },
  timestampMs: 0,
}

function clamp01(x: number): number {
  return x < 0 ? 0 : x > 1 ? 1 : x
}

const TelemetryCardInner = React.forwardRef<TelemetryHandle, {}>(function TelemetryCardInner(_props, ref) {
  // Latest sample lives in a ref — pushed by the canvas, read by rAF.
  const latestRef = useRef<TelemetrySample>(EMPTY_SAMPLE)

  // Per-bar DOM refs: { fillEl, valueEl } so we can write style.width and
  // text content directly. Keyed by bar key.
  const fillElsRef = useRef<Map<string, HTMLDivElement>>(new Map())
  const valueElsRef = useRef<Map<string, HTMLSpanElement>>(new Map())

  // FPS measurement state — fixed-size rolling window of frame deltas.
  const fpsWindowRef = useRef<number[]>([])
  const fpsElRef = useRef<HTMLSpanElement | null>(null)
  const lastFrameTimeRef = useRef<number>(0)

  useImperativeHandle(
    ref,
    () => ({
      push: (features, params) => {
        // Use a ref-bumping counter for the timestamp — Date.now() and
        // performance.now() are fine in a browser, but we keep this
        // pure-counter to make the hook easier to unit-test if needed.
        latestRef.current = { features, params, timestampMs: latestRef.current.timestampMs + 1 }
      },
    }),
    [],
  )

  // rAF loop that reads `latestRef` and writes to the DOM.
  useEffect(() => {
    let raf = 0
    const tick = (t: number) => {
      const s = latestRef.current
      // FPS: keep last 60 frame intervals.
      if (lastFrameTimeRef.current > 0) {
        const dt = t - lastFrameTimeRef.current
        fpsWindowRef.current.push(dt)
        if (fpsWindowRef.current.length > 60) fpsWindowRef.current.shift()
        const meanMs = fpsWindowRef.current.reduce((a, b) => a + b, 0) / fpsWindowRef.current.length
        const fps = meanMs > 0 ? 1000 / meanMs : 0
        if (fpsElRef.current) fpsElRef.current.textContent = `${fps.toFixed(0)} fps`
      }
      lastFrameTimeRef.current = t

      // Write each bar.
      const allBars = [...AUDIO_FEATURE_BARS, ...FACE_PARAM_BARS]
      for (const bar of allBars) {
        const fill = fillElsRef.current.get(bar.key)
        const value = valueElsRef.current.get(bar.key)
        if (fill) {
          const norm = bar.getValue(s)
          fill.style.width = `${(norm * 100).toFixed(1)}%`
        }
        if (value) {
          value.textContent = bar.format(s)
        }
      }
      raf = requestAnimationFrame(tick)
    }
    raf = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf)
  }, [])

  const refSetters = useMemo(() => {
    return {
      setFillEl: (key: string) => (el: HTMLDivElement | null) => {
        if (el) fillElsRef.current.set(key, el)
        else fillElsRef.current.delete(key)
      },
      setValueEl: (key: string) => (el: HTMLSpanElement | null) => {
        if (el) valueElsRef.current.set(key, el)
        else valueElsRef.current.delete(key)
      },
    }
  }, [])

  const renderBar = (bar: BarSpec) => (
    <Box key={bar.key} sx={{ display: 'flex', flexDirection: 'column', gap: 0.5 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            fontSize: '0.7rem',
            letterSpacing: '0.04em',
            fontFamily: 'var(--game-font-mono, monospace)',
          }}
        >
          {bar.label}
        </Typography>
        <Typography
          component="span"
          ref={refSetters.setValueEl(bar.key)}
          sx={{
            color: 'var(--game-text-primary)',
            fontSize: '0.7rem',
            fontVariantNumeric: 'tabular-nums',
            fontFamily: 'var(--game-font-mono, monospace)',
          }}
        >
          —
        </Typography>
      </Box>
      <Box
        sx={{
          position: 'relative',
          height: 6,
          backgroundColor: 'var(--game-surface-light, rgba(255,255,255,0.06))',
          borderRadius: '3px',
          overflow: 'hidden',
          // Bipolar bars get a vertical center mark.
          ...(bar.bipolar && {
            '&::before': {
              content: '""',
              position: 'absolute',
              left: '50%',
              top: 0,
              bottom: 0,
              width: '1px',
              backgroundColor: 'var(--game-border-subtle, rgba(255,255,255,0.15))',
              zIndex: 1,
            },
          }),
        }}
      >
        <Box
          ref={refSetters.setFillEl(bar.key)}
          sx={{
            position: 'absolute',
            left: bar.bipolar ? '50%' : 0,
            top: 0,
            bottom: 0,
            width: '0%',
            transformOrigin: bar.bipolar ? 'center' : 'left',
            transform: bar.bipolar ? 'translateX(-50%)' : undefined,
            backgroundColor: bar.color,
            boxShadow: `0 0 4px ${bar.color}`,
            transition: 'background-color 120ms',
          }}
        />
      </Box>
    </Box>
  )

  return (
    <GameCard
      cornerAccents
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        minHeight: 0,
      }}
    >
      <Box sx={{ p: 2, display: 'flex', flexDirection: 'column', gap: 2.5, height: '100%', overflow: 'auto' }}>
        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline' }}>
          <Typography
            variant="subtitle2"
            sx={{
              color: 'var(--game-text-primary)',
              fontFamily: 'var(--game-font-heading)',
              letterSpacing: '0.05em',
              textTransform: 'uppercase',
            }}
          >
            Live telemetry
          </Typography>
          <Typography
            component="span"
            ref={fpsElRef}
            sx={{
              fontSize: '0.7rem',
              color: 'var(--game-text-muted)',
              fontFamily: 'var(--game-font-mono, monospace)',
              fontVariantNumeric: 'tabular-nums',
            }}
          >
            — fps
          </Typography>
        </Box>

        <Box>
          <Typography
            variant="overline"
            sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem', display: 'block', mb: 1 }}
          >
            Audio features
          </Typography>
          <Stack spacing={1.5}>{AUDIO_FEATURE_BARS.map(renderBar)}</Stack>
        </Box>

        <Box>
          <Typography
            variant="overline"
            sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem', display: 'block', mb: 1 }}
          >
            Face params · output of <code style={{ fontFamily: 'inherit' }}>audioFrameToParams</code>
          </Typography>
          <Stack spacing={1.5}>{FACE_PARAM_BARS.map(renderBar)}</Stack>
        </Box>

        <Box
          sx={{
            mt: 'auto',
            pt: 2,
            borderTop: '1px solid var(--game-border-subtle, rgba(255,255,255,0.1))',
            fontSize: '0.65rem',
            color: 'var(--game-text-muted)',
            fontFamily: 'var(--game-font-mono, monospace)',
            lineHeight: 1.6,
          }}
        >
          Tuning constants (from <code style={{ fontFamily: 'inherit' }}>AUDIO_PARAM_TUNING</code>):<br />
          jaw α<sub>attack</sub>={AUDIO_PARAM_TUNING.jawAttack}, α<sub>release</sub>={AUDIO_PARAM_TUNING.jawRelease}, gain={AUDIO_PARAM_TUNING.jawGain}<br />
          mouthWide range=±{AUDIO_PARAM_TUNING.mouthWideRange}, brow gain={AUDIO_PARAM_TUNING.browGain}
        </Box>
      </Box>
    </GameCard>
  )
})

// Wrap in memo so a parent re-render (e.g. workbench toggling an idle
// type) doesn't re-evaluate the bar JSX. Empty-props comparison wins
// trivially; refs are forwarded as usual.
export const TelemetryCard = React.memo(TelemetryCardInner)

export default TelemetryCard
