import { describe, expect, it } from 'vitest'
import {
  sampleIdleField,
  sampleIdleThreeLayer,
  seedFromString,
} from '../idleField'

/**
 * Pin the math contract for the shared idle noise field.
 *
 * The avatar overhaul deliberately replaces boolean state machines
 * (glitchTimer, breathPhase, etc.) with this continuous noise field.
 * Every property below is load-bearing — break one and we're back to
 * the popping / frozen-then-twitchy idle motion the overhaul was
 * undoing.
 */

describe('sampleIdleField', () => {
  it('returns values in roughly (-1, 1)', () => {
    // Sample 200 points across a few seconds; the value-noise field
    // is bounded by its underlying [-1, 1] hash range so we should
    // never see anything outside the window even on adversarial seeds.
    for (let seed = 0; seed < 5; seed++) {
      for (let i = 0; i < 200; i++) {
        const t = i * 0.05
        const v = sampleIdleField(seed * 7919 + 1, t, 0.3)
        expect(v).toBeGreaterThanOrEqual(-1)
        expect(v).toBeLessThanOrEqual(1)
      }
    }
  })

  it('is deterministic — same (seed, t, freq) returns identical value', () => {
    const seed = 12345
    const t = 4.2
    const f = 0.1
    const a = sampleIdleField(seed, t, f)
    const b = sampleIdleField(seed, t, f)
    expect(a).toBe(b)
  })

  it('produces continuous output (no jumps between adjacent samples)', () => {
    // The whole point of the smoothstep-interpolated value noise is
    // that consecutive samples never jump. Without this, agents look
    // glitchy. We sample at 60Hz and assert no consecutive pair
    // differs by more than 0.15 — comfortably loose, would catch a
    // regression where the smoothstep got removed or broken.
    const seed = 7
    let prev = sampleIdleField(seed, 0, 0.5)
    for (let i = 1; i < 600; i++) {
      const t = i / 60
      const cur = sampleIdleField(seed, t, 0.5)
      const delta = Math.abs(cur - prev)
      expect(delta).toBeLessThan(0.15)
      prev = cur
    }
  })

  it('decorrelates different seeds', () => {
    // Two different agents should produce different idle motion.
    // We measure the mean absolute difference over 100 samples — if
    // the seeds got accidentally tied together (e.g. someone removed
    // the seed mixing) the values would track each other and the
    // mean delta would be near zero.
    const seedA = 1
    const seedB = 9999
    let total = 0
    const N = 100
    for (let i = 0; i < N; i++) {
      const t = i * 0.1
      total += Math.abs(sampleIdleField(seedA, t, 0.3) - sampleIdleField(seedB, t, 0.3))
    }
    const meanDelta = total / N
    expect(meanDelta).toBeGreaterThan(0.1)
  })

  it('is never NaN or Infinity', () => {
    // Defensive — adversarial inputs (very large t, very small freq,
    // negative seed) shouldn't be able to break the math.
    expect(Number.isFinite(sampleIdleField(0, 0, 0))).toBe(true)
    expect(Number.isFinite(sampleIdleField(-1, 1e10, 1e-10))).toBe(true)
    expect(Number.isFinite(sampleIdleField(0x7fffffff, 1, 1))).toBe(true)
    expect(Number.isFinite(sampleIdleField(-0x7fffffff, -1, 1))).toBe(true)
  })
})

describe('sampleIdleThreeLayer', () => {
  it('returns three layers in the prescribed amplitude tier', () => {
    // The recommendation doc calls for a "subtle" amplitude tier.
    // The three layers get baked-in amplitudes (0.04 / 0.025 / 0.012);
    // pin them so a refactor doesn't accidentally crank the breath
    // amplitude to 1.0 and make every agent face look seizing.
    const seed = 42
    for (let i = 0; i < 50; i++) {
      const layers = sampleIdleThreeLayer(seed, i * 0.05)
      expect(Math.abs(layers.breath)).toBeLessThanOrEqual(0.04)
      expect(Math.abs(layers.drift)).toBeLessThanOrEqual(0.025)
      expect(Math.abs(layers.micro)).toBeLessThanOrEqual(0.012)
    }
  })

  it('returns three decorrelated layers per agent', () => {
    // The three layers use XOR'd seeds — if they got tied together
    // we'd see correlated motion that looked single-source. The
    // simplest check: at any given time, the three layers should
    // generally NOT all have the same sign (correlation == 1 case).
    let allSameSign = 0
    const seed = 1337
    const N = 200
    for (let i = 0; i < N; i++) {
      const t = i * 0.1
      const { breath, drift, micro } = sampleIdleThreeLayer(seed, t)
      const sBreath = Math.sign(breath || 1)
      const sDrift = Math.sign(drift || 1)
      const sMicro = Math.sign(micro || 1)
      if (sBreath === sDrift && sDrift === sMicro) allSameSign++
    }
    // With three decorrelated continuous signals, all-same-sign should
    // happen at ~25% (each pair of signs matches at 50% × 50%). Wide
    // safety margin in case the noise happens to dwell on one side
    // briefly. Threshold catches the "they're all the same signal"
    // regression cleanly.
    expect(allSameSign / N).toBeLessThan(0.65)
  })
})

describe('seedFromString', () => {
  it('is deterministic', () => {
    expect(seedFromString('apex')).toBe(seedFromString('apex'))
    expect(seedFromString('the-host')).toBe(seedFromString('the-host'))
  })

  it('returns distinct seeds for distinct strings', () => {
    const a = seedFromString('apex')
    const b = seedFromString('soseki-of-the-threshold')
    expect(a).not.toBe(b)
  })

  it('handles the empty string', () => {
    expect(seedFromString('')).toBe(0)
  })

  it('returns a 32-bit-ish integer (Number.isInteger holds)', () => {
    expect(Number.isInteger(seedFromString('admin'))).toBe(true)
    expect(Number.isInteger(seedFromString('the-strategist'))).toBe(true)
  })
})
