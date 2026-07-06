import type { AudioFeatures, FaceParams } from '../../types/avatar'

/**
 * AudioToParams — TTS audio → procedural face parameters.
 *
 * This is the *math* file for the wireframe (and any future procedural-
 * geometry) face. The wireframe canvas owns the audio plumbing
 * (`AnalyserNode` + RMS + band energies + pitch estimate) and hands us
 * an `AudioFeatures` snapshot every frame; we hand back a smoothed
 * `FaceParams` ready to drive vertex offsets via `FaceRig`.
 *
 * Why a rewrite was warranted (the 2026-06-02 critique was correct):
 *
 *   - The previous version mapped `rms * 1.8` directly into jawOpen.
 *     Human loudness perception is logarithmic; linear RMS feels
 *     "dead-then-blown-out" because most of the perceptually-relevant
 *     range lives in the bottom 20% of the linear scale. Result: silent
 *     mouth for 80% of normal speech, then a sudden gape at peaks.
 *
 *   - Smoothing used a single symmetric coefficient (`0.3`) for every
 *     parameter. Real mouths open faster than they close. With
 *     symmetric smoothing, the jaw lags BEHIND attacks and OVERSHOOTS
 *     releases — both register as "uncanny" even when individual frames
 *     look right.
 *
 *   - `mouthWide` was `rms * 2 - 1` — pure volume, no relationship to
 *     vowel shape. The JALI insight (Edwards et al., SIGGRAPH 2016) is
 *     that jaw-open and lip-spread are *separable* perceptual axes, and
 *     listeners read mouth shape as vowel information independently of
 *     loudness. We approximate that here with a band-ratio: formant
 *     mass relative to fundamental mass (`/ee/`-like wins → wide; `/oo/`
 *     wins → narrow). Cheap, no classifier, but enough lip-shape signal
 *     to make speech feel articulated instead of just "loud".
 *
 *   - `browUp` triggered on a hard pitch threshold (`pitch > 220`),
 *     which is binary and pops. Mid-band energy is a better continuous
 *     proxy for vocal effort / emphasis, with no classifier.
 *
 * What this version does (all referenced against speech-animation
 * literature; see `docs/design/WIREFRAME_AVATAR_OVERHAUL_2026-06-02.md`):
 *
 *   1. RMS → log-perceptual `loudness` via `log1p(x*9)/log(10)`. Maps
 *      linear amplitude to a curve that feels even across the
 *      "whisper..normal..shout" range. The constant 9 tunes how
 *      aggressively the curve compresses peaks — high enough to keep
 *      ordinary speech in the responsive zone, low enough to leave
 *      headroom for emphasis.
 *
 *   2. Asymmetric attack/decay EMA for the jaw (and brow). Jaw opens
 *      at α≈0.45 (~30 ms time-constant at 60 fps), closes at α≈0.10
 *      (~150 ms). These match the published OVR Lipsync smoothing
 *      defaults and the perceptual feel target ("snappy but not
 *      twitchy"). Brow uses gentler constants — emphasis lift should
 *      feel slower than syllable attack.
 *
 *   3. Two-axis mouth shape: `jawOpen` (loudness) + `mouthWide` (band
 *      ratio). The band ratio uses `(mid - low) / (mid + low + ε)`
 *      remapped from [-1,1] to a [-0.6,+0.6] range — enough variation
 *      to read as lip-shape change without overshooting the FaceRig's
 *      mouth-corner vertex offset bounds.
 *
 *   4. Mid-band energy → `browUp` (replaces the pitch threshold). Vocal
 *      effort lives in the 250-4000 Hz formant region; brow lift on
 *      formant energy gives the right "raising brows on emphasis"
 *      feel without needing a classifier.
 *
 *   5. Low-band energy → head sway (`headNod`, `headTilt`) at small
 *      amplitudes. Idle drift comes from elsewhere (the noise field
 *      in `idleField.ts`); this layer just adds audio-coupled motion.
 *
 *   6. `viseme` (categorical string) is intentionally ignored. The
 *      previous code picked discrete viseme buckets and switched mouth
 *      shape between them, which is the source of the "popping"
 *      complaint. Continuous axes do the same job better.
 *
 * The function is still pure: same `(features, prevParams) → params`
 * signature. Components that already call `audioFrameToParams` need
 * no changes.
 */

/**
 * Asymmetric EMA: snap toward target at `attack` when rising,
 * crawl back at `release` when falling. Both coefficients are in (0,1]
 * — interpret as "fraction of remaining distance covered this frame".
 *
 * At 60 fps, α=0.45 ≈ 30 ms time-constant, α=0.10 ≈ 150 ms,
 * α=0.04 ≈ 400 ms. Pick by which feels right for the parameter:
 *   - jaw: snappy attack, lazy release
 *   - brow: gentle attack, gentle release
 *   - head: gentle attack, gentle release
 *
 * Exported for unit testing and re-use by adjacent face rigs.
 */
export function easeToward(prev: number, target: number, attack: number, release: number): number {
  const alpha = target > prev ? attack : release
  return prev + alpha * (target - prev)
}

/**
 * Map linear amplitude (0..1) onto a perceptual loudness curve (0..1).
 *
 * `log1p(x * k) / log1p(k)` is monotonic, hits 0 at x=0 and 1 at x=1,
 * and compresses peaks. k=9 puts the inflection around quiet-speech
 * RMS levels (~0.05-0.15), which is where listeners most need the
 * mouth to be responsive. Higher k = more compression (more "alive"
 * at low volume but less headroom at peaks). 9 is the OVR Lipsync /
 * wawa-lipsync neighborhood; tune by ear if needed.
 *
 * Exported for unit testing and reuse.
 */
export function toPerceptualLoudness(rms: number): number {
  if (rms <= 0) return 0
  if (rms >= 1) return 1
  const k = 9
  return Math.log1p(rms * k) / Math.log1p(k)
}

/**
 * Tuning constants for `audioFrameToParams`. Exposed as a named export
 * so tests + adjacent rigs (e.g. a future skin-deformed face) can read
 * the same numbers, and so anyone who wants to A/B a "more reactive"
 * brand can wrap this with overrides.
 */
export const AUDIO_PARAM_TUNING = {
  /** Multiplier on perceptual loudness before clamping to 1. Higher
   *  = mouth gapes wider at the same volume. Default 1.4 — past 1 we
   *  need headroom for emphasis without saturating immediately. */
  jawGain: 1.4,
  /** Attack/release for the jaw EMA. Snappy attack, lazy release. */
  jawAttack: 0.45,
  jawRelease: 0.10,
  /** Brow tracks mid-band energy. Gentler than jaw. */
  browGain: 0.7,
  browAttack: 0.12,
  browRelease: 0.06,
  /** Head sway from low-band energy. Tiny — idle noise carries the rest. */
  headNodGain: 0.20,
  headTiltGain: 0.15,
  headAttack: 0.10,
  headRelease: 0.06,
  /** Mouth-wide axis from (mid-low)/(mid+low). Output range bound. */
  mouthWideRange: 0.6,
  mouthWideAttack: 0.15,
  mouthWideRelease: 0.08,
  /** Tiny sustained smile from voicing — keeps the face from looking dead between phrases. */
  speakingSmileGain: 0.10,
  speakingSmileAttack: 0.04,
  speakingSmileRelease: 0.02,
  /** Brow pinch — mild, scales with overall mouth-shape extremity (emphasis correlate). */
  browPinchGain: 0.25,
  browPinchAttack: 0.06,
  browPinchRelease: 0.04,
} as const

/**
 * Convert one frame of audio features to face expression parameters.
 *
 * Pure function. State that needs to persist across frames (smoothing
 * memory) lives in `prevParams`, which the caller threads through. This
 * makes the function trivially testable: feed a sequence of frames,
 * verify the output sequence matches expected behavior (attack/release
 * shapes, vowel discrimination, etc.).
 *
 * Output ranges (clamped):
 *   jawOpen     ∈ [0, 1]
 *   mouthWide   ∈ [-mouthWideRange, +mouthWideRange]
 *   smile       ∈ [0, speakingSmileGain]
 *   browUp      ∈ [0, browGain]
 *   browPinch   ∈ [0, browPinchGain]
 *   headNod     ∈ [-headNodGain, +headNodGain]
 *   headTilt    ∈ [-headTiltGain, +headTiltGain]
 */
export function audioFrameToParams(
  audioFeatures: AudioFeatures,
  prevParams: FaceParams,
): FaceParams {
  const t = AUDIO_PARAM_TUNING
  const { rms, energyLow, energyMid, energyHigh } = audioFeatures

  // Bands arrive as 0..255 byte values from `AnalyserNode.getByteFrequencyData`.
  // Normalize to 0..1 before any further math — keep these in linear band
  // space, since they're already integrated over many bins and the noise
  // floor is already partially suppressed by the analyser's smoothing.
  const lowNorm = clamp01(energyLow / 255)
  const midNorm = clamp01(energyMid / 255)
  const highNorm = clamp01(energyHigh / 255)

  // --- 1. Mouth open (jaw drop) ---
  // Log-perceptual loudness → gain → asymmetric EMA.
  const loudness = toPerceptualLoudness(rms)
  const jawTarget = clamp01(loudness * t.jawGain)
  const jawOpen = easeToward(prevParams.jawOpen, jawTarget, t.jawAttack, t.jawRelease)

  // --- 2. Mouth wide (vowel axis proxy) ---
  // (mid - low) / (mid + low + ε): wins on front vowels (/ee/-like, formants
  // dominate), loses on back vowels (/oo/-like, fundamental dominates).
  // Multiplied by an activity gate so silence reads neutral, not random.
  const denom = midNorm + lowNorm + 1e-3
  const wideRaw = (midNorm - lowNorm) / denom // [-1, 1]
  const activity = clamp01(loudness * 2) // 1 when speaking, 0 when silent
  const wideTarget = clamp(wideRaw * activity, -1, 1) * t.mouthWideRange
  const mouthWide = easeToward(prevParams.mouthWide, wideTarget, t.mouthWideAttack, t.mouthWideRelease)

  // --- 3. Smile (sustained voicing baseline) ---
  // A faint, persistent smile when there's mid-band activity. Without
  // this the wireframe reads "deadpan" between syllables; with it, the
  // face has a baseline aliveness while speaking. Tuned to be barely
  // perceptible (gain 0.10).
  const smileTarget = clamp01(midNorm) * t.speakingSmileGain
  const smile = easeToward(prevParams.smile, smileTarget, t.speakingSmileAttack, t.speakingSmileRelease)

  // --- 4. Brow up (mid-band → emphasis lift) ---
  // Formant-region energy as continuous emphasis proxy. Slower than jaw
  // because brows shouldn't twitch per-syllable.
  const browUpTarget = clamp01(midNorm * t.browGain)
  const browUp = easeToward(prevParams.browUp, browUpTarget, t.browAttack, t.browRelease)

  // --- 5. Brow pinch (mouth-shape extremity → mild concentration) ---
  // When the mouth is doing something extreme (very open, very wide,
  // very narrow), give the brow a tiny pinch. Reads as "thinking about
  // pronunciation" without needing any classifier.
  const extremity = clamp01(Math.abs(mouthWide) / Math.max(t.mouthWideRange, 1e-3))
  const browPinchTarget = extremity * t.browPinchGain
  const browPinch = easeToward(prevParams.browPinch, browPinchTarget, t.browPinchAttack, t.browPinchRelease)

  // --- 6. Head sway (subtle audio-coupled motion) ---
  // Low-band push for nod, low/mid balance for tilt. Tiny amplitudes;
  // most of the head motion should come from the idle noise field,
  // not from speech itself.
  const nodTarget = clamp(((lowNorm * 2) - 1) * t.headNodGain, -t.headNodGain, t.headNodGain)
  const tiltTarget = clamp((midNorm - lowNorm) * t.headTiltGain, -t.headTiltGain, t.headTiltGain)
  const headNod = easeToward(prevParams.headNod, nodTarget, t.headAttack, t.headRelease)
  const headTilt = easeToward(prevParams.headTilt, tiltTarget, t.headAttack, t.headRelease)

  // Suppress an unused-variable lint: keep `highNorm` in the destructure
  // for future micro-jitter coupling (sibilants → tiny shake amplitude),
  // not used in the current parameter set.
  void highNorm

  return {
    jawOpen,
    mouthWide,
    smile,
    browUp,
    browPinch,
    headNod,
    headTilt,
  }
}

/**
 * Create default/neutral face parameters.
 */
export function createDefaultFaceParams(): FaceParams {
  return {
    jawOpen: 0,
    mouthWide: 0,
    smile: 0,
    browUp: 0,
    browPinch: 0,
    headNod: 0,
    headTilt: 0,
  }
}

// --- tiny helpers (not exported — too small to be worth shared utils) ---

function clamp01(x: number): number {
  return x < 0 ? 0 : x > 1 ? 1 : x
}

function clamp(x: number, lo: number, hi: number): number {
  return x < lo ? lo : x > hi ? hi : x
}
