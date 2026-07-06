/**
 * idleField — continuous-noise idle motion for avatars.
 *
 * The avatar overhaul calls for replacing boolean glitch timers and
 * keyframed breath phases with **simplex noise fields**: continuous,
 * never-frozen, never-popping ambient motion that varies per agent
 * because the noise is seeded by the agent's identity.
 *
 * This util is the shared math layer. Avatar families (visualizer,
 * wireframe face, sprite) each consume it differently — orb maps the
 * noise to base-radius shifts, the wireframe face maps it to brow /
 * breath blendshape weights, sprite maps it to frame interpolation —
 * but the *source* of the wobble is the same field. That's what makes
 * agents feel like agents instead of "I am clearly looping the same
 * keyframe."
 *
 * Implementation notes:
 *  - We use a **value-noise** approach (not true simplex). Value noise
 *    on a 1D timeline driven by a hashed integer seed is sufficient for
 *    "smooth wobble that's distinct per agent." True 2D/3D simplex
 *    would be overkill for this use case and pulls in a non-trivial
 *    GLSL/JS dependency. The aesthetic difference at the frequencies
 *    avatars use (~0.03 Hz to ~0.8 Hz) is imperceptible.
 *  - Each `sample(t)` call interpolates between two integer-indexed
 *    pseudo-random hash points using a smoothstep curve, giving us
 *    C1-continuous output. No state machine. No accumulation. Pure
 *    function of (seed, time, frequency).
 *  - For three layers of motion (slow breath, medium drift, fast
 *    micro-shifts) the consumer just calls `sample` three times with
 *    different frequencies. Cheap; no setup, no teardown.
 */

/**
 * Fast 32-bit integer hash from xxhash-style mix. Used to derive
 * deterministic per-(seed, index) random values without pulling in
 * a real RNG library.
 */
function hash2(seed: number, i: number): number {
  let h = (seed | 0) ^ ((i | 0) * 0x27d4eb2d)
  h = Math.imul(h ^ (h >>> 15), 0x85ebca6b)
  h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35)
  h ^= h >>> 16
  // Return in (-1, 1) range, biased to avoid the tail outliers.
  return ((h >>> 0) / 0xffffffff) * 2 - 1
}

/** Cubic smoothstep — gives us continuous derivatives at the integer points. */
function smoothstep(t: number): number {
  return t * t * (3 - 2 * t)
}

/**
 * Sample a continuous 1D value-noise field at time `t` (in seconds) for
 * a given `seed`. Returns a value in roughly (-1, 1). The `frequency`
 * parameter controls how fast the field varies: 0.05 = "slow drift,
 * one cycle per 20s," 0.5 = "twitchy," 2.0 = "tremor." Pick by intent.
 *
 *   sample(seed=agentId, t=clockSeconds, frequency=0.05) → slow breath
 *   sample(seed=agentId ^ 0xa, t=clockSeconds, frequency=0.3) → eye dart
 *
 * The XOR'd seeds give you decorrelated channels per agent without
 * needing to track per-axis state.
 */
export function sampleIdleField(
  seed: number,
  t: number,
  frequency = 0.1,
): number {
  const phase = t * frequency
  const i = Math.floor(phase)
  const f = smoothstep(phase - i)
  const a = hash2(seed, i)
  const b = hash2(seed, i + 1)
  return a * (1 - f) + b * f
}

/**
 * Convenience helper for the common 3-layer pattern: a slow breath, a
 * medium drift, and fast micro-shifts. The amplitudes default to a
 * tasteful "subtle" tier — increase / decrease at the call site if you
 * want a chattier or calmer agent.
 *
 *   const { breath, drift, micro } = sampleIdleThreeLayer(agent.id, t)
 *   // breath ~ 0.04 amplitude, very slow
 *   // drift ~ 0.025, medium
 *   // micro ~ 0.012, fast
 *
 * All three are in roughly (-1, 1) before amplitude is applied; the
 * helper returns them pre-scaled to the "subtle" amplitudes that match
 * the avatar overhaul recommendation doc's prescription. Consumers can
 * multiply / clamp to taste.
 */
export interface IdleLayers {
  /** Slow breath. ~0.05Hz. Tasteful default amplitude. */
  breath: number
  /** Medium drift. ~0.2Hz. */
  drift: number
  /** Fast micro-shifts. ~0.8Hz. */
  micro: number
}

export function sampleIdleThreeLayer(seed: number, t: number): IdleLayers {
  return {
    breath: sampleIdleField(seed, t, 0.05) * 0.04,
    drift: sampleIdleField(seed ^ 0xa1, t, 0.2) * 0.025,
    micro: sampleIdleField(seed ^ 0xb2, t, 0.8) * 0.012,
  }
}

/**
 * Convert an arbitrary identifier (agent slug, ecosystem id, etc.) to
 * a stable 32-bit integer seed. Use this when the consumer has a
 * string identifier rather than a numeric agent ID. The output is
 * deterministic across runs and reasonably well-distributed for the
 * noise field's purposes (we don't need cryptographic quality).
 */
export function seedFromString(s: string): number {
  let h = 0
  for (let i = 0; i < s.length; i++) {
    h = ((h << 5) - h + s.charCodeAt(i)) | 0
  }
  return h
}
