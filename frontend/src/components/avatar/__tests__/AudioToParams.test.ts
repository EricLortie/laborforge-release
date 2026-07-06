/**
 * Math contract tests for AudioToParams.
 *
 * These tests are the *behavior pin* for the wireframe face's audio
 * transfer function. If anyone tweaks the curves, an output range, or
 * the attack/release asymmetry, a test should change too — visibly,
 * with intent. Numbers are tight enough to catch a sign flip or a
 * forgotten clamp; loose enough that minor re-tuning doesn't fail.
 */
import { describe, it, expect } from 'vitest'
import {
  AUDIO_PARAM_TUNING,
  audioFrameToParams,
  createDefaultFaceParams,
  easeToward,
  toPerceptualLoudness,
} from '../AudioToParams'
import type { AudioFeatures } from '../../../types/avatar'

function feat(overrides: Partial<AudioFeatures> = {}): AudioFeatures {
  return {
    rms: 0,
    pitch: 0,
    energyLow: 0,
    energyMid: 0,
    energyHigh: 0,
    ...overrides,
  }
}

describe('toPerceptualLoudness', () => {
  it('maps 0 → 0 and 1 → 1', () => {
    expect(toPerceptualLoudness(0)).toBe(0)
    expect(toPerceptualLoudness(1)).toBe(1)
  })

  it('is monotonic on [0,1]', () => {
    const samples = Array.from({ length: 21 }, (_, i) => toPerceptualLoudness(i / 20))
    for (let i = 1; i < samples.length; i++) {
      expect(samples[i]).toBeGreaterThanOrEqual(samples[i - 1])
    }
  })

  it('boosts quiet input — the entire point of log perceptual scaling', () => {
    // At quiet-speech levels (RMS ~0.1) the perceptual loudness should
    // be meaningfully higher than the linear value, putting the jaw in
    // the responsive zone instead of stuck near zero. Concretely, k=9
    // gives ~0.28 at RMS=0.1 (≈2.8× linear) — that's the point.
    // The old path returned 0.1 directly, killing all jaw motion for
    // normal-volume speech.
    const quiet = toPerceptualLoudness(0.1)
    expect(quiet).toBeGreaterThan(0.2) // well above linear 0.1
    expect(quiet).toBeLessThan(0.5) // still has headroom for emphasis
    expect(quiet / 0.1).toBeGreaterThan(2) // at least 2× amplification
  })

  it('handles negative / out-of-range inputs without exploding', () => {
    expect(toPerceptualLoudness(-1)).toBe(0)
    expect(toPerceptualLoudness(2)).toBe(1)
    expect(Number.isFinite(toPerceptualLoudness(0.5))).toBe(true)
  })
})

describe('easeToward (asymmetric EMA)', () => {
  it('uses attack rate when rising', () => {
    // From 0 toward 1 with attack=0.5 → midpoint after one step.
    expect(easeToward(0, 1, 0.5, 0.1)).toBeCloseTo(0.5, 6)
  })

  it('uses release rate when falling', () => {
    // From 1 toward 0 with release=0.1 → covers 10% of the gap.
    expect(easeToward(1, 0, 0.5, 0.1)).toBeCloseTo(0.9, 6)
  })

  it('rises faster than it falls when attack > release', () => {
    const rise = easeToward(0.5, 1, 0.5, 0.1)
    const fall = easeToward(0.5, 0, 0.5, 0.1)
    // Rising should cover more absolute distance from 0.5.
    expect(rise - 0.5).toBeGreaterThan(0.5 - fall)
  })

  it('reaches steady state after enough frames (rising)', () => {
    let v = 0
    for (let i = 0; i < 200; i++) {
      v = easeToward(v, 1, 0.45, 0.10)
    }
    expect(v).toBeGreaterThan(0.99)
  })

  it('reaches steady state after enough frames (falling)', () => {
    let v = 1
    for (let i = 0; i < 200; i++) {
      v = easeToward(v, 0, 0.45, 0.10)
    }
    expect(v).toBeLessThan(0.01)
  })

  it('never overshoots the target', () => {
    const samples = [
      easeToward(0, 1, 0.45, 0.1),
      easeToward(0.5, 0.8, 0.45, 0.1),
      easeToward(0.5, 0.2, 0.45, 0.1),
      easeToward(0.9, 1.0, 0.45, 0.1),
    ]
    expect(samples[0]).toBeLessThanOrEqual(1)
    expect(samples[1]).toBeLessThanOrEqual(0.8)
    expect(samples[2]).toBeGreaterThanOrEqual(0.2)
    expect(samples[3]).toBeLessThanOrEqual(1.0)
  })
})

describe('audioFrameToParams — output bounds', () => {
  const prev = createDefaultFaceParams()

  it('clamps jawOpen to [0,1] even for clipped input', () => {
    // After enough frames at saturated rms the EMA reaches its target;
    // tuning.jawGain * 1 is clamped to 1.
    let p = prev
    for (let i = 0; i < 100; i++) {
      p = audioFrameToParams(feat({ rms: 1, energyLow: 255, energyMid: 255, energyHigh: 255 }), p)
    }
    expect(p.jawOpen).toBeLessThanOrEqual(1)
    expect(p.jawOpen).toBeGreaterThan(0.95)
  })

  it('keeps mouthWide inside the tuning range', () => {
    let p = prev
    // Run a noisy mix of vowel-front (mid>low) and vowel-back (low>mid)
    // until the EMA settles, then check we never escaped the bound.
    for (let i = 0; i < 50; i++) {
      const front = i % 2 === 0
      p = audioFrameToParams(
        feat({
          rms: 0.5,
          energyLow: front ? 50 : 220,
          energyMid: front ? 220 : 50,
          energyHigh: 100,
        }),
        p,
      )
      expect(p.mouthWide).toBeLessThanOrEqual(AUDIO_PARAM_TUNING.mouthWideRange + 1e-9)
      expect(p.mouthWide).toBeGreaterThanOrEqual(-AUDIO_PARAM_TUNING.mouthWideRange - 1e-9)
    }
  })

  it('keeps brow / head outputs inside their gain envelopes', () => {
    let p = prev
    for (let i = 0; i < 100; i++) {
      p = audioFrameToParams(
        feat({ rms: 0.8, energyLow: 200, energyMid: 200, energyHigh: 200 }),
        p,
      )
    }
    expect(p.browUp).toBeLessThanOrEqual(AUDIO_PARAM_TUNING.browGain + 1e-9)
    expect(p.browPinch).toBeLessThanOrEqual(AUDIO_PARAM_TUNING.browPinchGain + 1e-9)
    expect(Math.abs(p.headNod)).toBeLessThanOrEqual(AUDIO_PARAM_TUNING.headNodGain + 1e-9)
    expect(Math.abs(p.headTilt)).toBeLessThanOrEqual(AUDIO_PARAM_TUNING.headTiltGain + 1e-9)
  })

  it('returns finite numbers for silent input (no division-by-zero)', () => {
    const p = audioFrameToParams(feat(), prev)
    expect(Number.isFinite(p.jawOpen)).toBe(true)
    expect(Number.isFinite(p.mouthWide)).toBe(true)
    expect(Number.isFinite(p.smile)).toBe(true)
    expect(Number.isFinite(p.browUp)).toBe(true)
    expect(Number.isFinite(p.browPinch)).toBe(true)
    expect(Number.isFinite(p.headNod)).toBe(true)
    expect(Number.isFinite(p.headTilt)).toBe(true)
  })
})

describe('audioFrameToParams — jaw asymmetry', () => {
  it('opens faster than it closes', () => {
    let p = createDefaultFaceParams()
    // Burst from silence to loud — measure how many frames it takes
    // the jaw to cross 0.5.
    let framesToOpen = 0
    const loud = feat({ rms: 0.7, energyLow: 180, energyMid: 180, energyHigh: 100 })
    while (p.jawOpen < 0.5 && framesToOpen < 100) {
      p = audioFrameToParams(loud, p)
      framesToOpen++
    }
    expect(framesToOpen).toBeLessThan(8) // ~130 ms at 60 fps
    expect(framesToOpen).toBeGreaterThan(0)

    // Now silence — measure how many frames to drop back below 0.5.
    let framesToClose = 0
    const silent = feat()
    while (p.jawOpen > 0.5 && framesToClose < 100) {
      p = audioFrameToParams(silent, p)
      framesToClose++
    }
    // Close should take more frames than open.
    expect(framesToClose).toBeGreaterThan(framesToOpen)
  })
})

describe('audioFrameToParams — vowel axis discrimination', () => {
  it('front vowel (mid > low) drives mouthWide positive', () => {
    let p = createDefaultFaceParams()
    // /ee/-like: high mid-band, low low-band, moderate loudness.
    const front = feat({ rms: 0.4, energyLow: 40, energyMid: 220, energyHigh: 120 })
    for (let i = 0; i < 30; i++) p = audioFrameToParams(front, p)
    expect(p.mouthWide).toBeGreaterThan(0.1)
  })

  it('back vowel (low > mid) drives mouthWide negative', () => {
    let p = createDefaultFaceParams()
    // /oo/-like: high low-band, low mid-band, moderate loudness.
    const back = feat({ rms: 0.4, energyLow: 220, energyMid: 40, energyHigh: 30 })
    for (let i = 0; i < 30; i++) p = audioFrameToParams(back, p)
    expect(p.mouthWide).toBeLessThan(-0.1)
  })

  it('silence pulls mouthWide back toward 0', () => {
    let p = createDefaultFaceParams()
    // First go front-vowel to push it positive, then silence.
    const front = feat({ rms: 0.4, energyLow: 40, energyMid: 220 })
    for (let i = 0; i < 30; i++) p = audioFrameToParams(front, p)
    expect(p.mouthWide).toBeGreaterThan(0.1)
    for (let i = 0; i < 60; i++) p = audioFrameToParams(feat(), p)
    expect(Math.abs(p.mouthWide)).toBeLessThan(0.05)
  })
})

describe('audioFrameToParams — silence behavior', () => {
  it('decays jaw to 0 from a held-open state', () => {
    let p = createDefaultFaceParams()
    p = { ...p, jawOpen: 1.0 }
    for (let i = 0; i < 100; i++) p = audioFrameToParams(feat(), p)
    expect(p.jawOpen).toBeLessThan(0.01)
  })

  it('decays brow / smile / pinch to 0', () => {
    let p = createDefaultFaceParams()
    p = { ...p, browUp: 0.5, smile: 0.1, browPinch: 0.2 }
    for (let i = 0; i < 200; i++) p = audioFrameToParams(feat(), p)
    expect(p.browUp).toBeLessThan(0.01)
    expect(p.smile).toBeLessThan(0.01)
    expect(p.browPinch).toBeLessThan(0.01)
  })
})

describe('audioFrameToParams — ignores categorical viseme field', () => {
  it('viseme string presence does not change output', () => {
    const prev = createDefaultFaceParams()
    const withViseme = audioFrameToParams(feat({ rms: 0.3, viseme: 'AH' }), prev)
    const without = audioFrameToParams(feat({ rms: 0.3 }), prev)
    expect(withViseme.jawOpen).toBeCloseTo(without.jawOpen, 10)
    expect(withViseme.mouthWide).toBeCloseTo(without.mouthWide, 10)
  })
})
