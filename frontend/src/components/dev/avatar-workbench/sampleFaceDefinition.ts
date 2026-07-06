/**
 * Sample wireframe face for the avatar workbench.
 *
 * Hand-authored vertices + edges that hit every name prefix `FaceRig`
 * pattern-matches (`mouth_inner_*`, `mouth_upper_*`, `mouth_lower_*`,
 * `brow_left_*`, `brow_right_*`). Anything not matched stays static —
 * that's the head outline and the eyes.
 *
 * Coordinate convention (matches the server-generated faces):
 *   x ∈ [-1, +1]   horizontal, +right
 *   y ∈ [-1, +1]   vertical, +up
 *   z ≈ 0          flat — the renderer adds depth via line glow
 *
 * Mouth corners need |x| > 0.15 for the smile lift to register (per
 * `FaceRig.applyExpressionToVertex`). Our mouth spans roughly x∈[-0.22,
 * +0.22], well past the corner threshold.
 *
 * This is intentionally simple — ~50 vertices, ~70 edges. The point of
 * the workbench is to evaluate the *math*, not the artistry. A
 * production agent's face_definition comes from
 * `modules/services/wireframe_face_service.py` (`generate_random_face`)
 * and has 100+ vertices with personality. Don't compare them visually.
 */
import type { Avatar } from '../../../services/avatarApi'
import type { FaceDefinition, FaceVertex } from '../../../types/avatar'

/**
 * Build a `FaceVertex` with no randomization (`noise` zeroed). The
 * canvas reads `position`; `base` is kept for parity with the schema.
 */
function v(name: string, x: number, y: number, z = 0): FaceVertex {
  return {
    name,
    base: [x, y, z],
    noise: [0, 0, 0],
    position: [x, y, z],
  }
}

const TWO_PI = Math.PI * 2

/** N evenly-spaced points on an ellipse centered at (cx, cy). */
function ellipse(cx: number, cy: number, rx: number, ry: number, n: number, namer: (i: number) => string): FaceVertex[] {
  const out: FaceVertex[] = []
  for (let i = 0; i < n; i++) {
    const t = (i / n) * TWO_PI
    out.push(v(namer(i), cx + Math.cos(t) * rx, cy + Math.sin(t) * ry))
  }
  return out
}

/** Pair consecutive vertices into a closed ring. */
function ringEdges(verts: FaceVertex[]): [string, string][] {
  const edges: [string, string][] = []
  for (let i = 0; i < verts.length; i++) {
    edges.push([verts[i].name, verts[(i + 1) % verts.length].name])
  }
  return edges
}

/** N evenly-spaced points on an arc from angle a0 to a1 (radians). */
function arc(cx: number, cy: number, rx: number, ry: number, a0: number, a1: number, n: number, namer: (i: number) => string): FaceVertex[] {
  const out: FaceVertex[] = []
  for (let i = 0; i < n; i++) {
    const t = a0 + ((a1 - a0) * i) / (n - 1)
    out.push(v(namer(i), cx + Math.cos(t) * rx, cy + Math.sin(t) * ry))
  }
  return out
}

/** Pair consecutive vertices into an open chain. */
function chainEdges(verts: FaceVertex[]): [string, string][] {
  const edges: [string, string][] = []
  for (let i = 0; i < verts.length - 1; i++) {
    edges.push([verts[i].name, verts[i + 1].name])
  }
  return edges
}

// --- Head outline: 14 vertices around an ellipse, slightly wider than tall.
const head = ellipse(0, 0, 0.85, 0.95, 14, (i) => `head_${i}`)

// --- Eyes: two small ellipses, 8 verts each, symmetric around y=0.25.
const eyeLeft = ellipse(-0.32, 0.25, 0.13, 0.08, 8, (i) => `eye_left_${i}`)
const eyeRight = ellipse(0.32, 0.25, 0.13, 0.08, 8, (i) => `eye_right_${i}`)

// --- Brows: 5-vertex arcs above each eye. `brow_left_*` / `brow_right_*`
//     prefixes are what `FaceRig` looks for to apply `browUp` / `browPinch`.
const browLeft = arc(-0.32, 0.45, 0.18, 0.07, Math.PI, 0, 5, (i) => `brow_left_${i}`)
const browRight = arc(0.32, 0.45, 0.18, 0.07, Math.PI, 0, 5, (i) => `brow_right_${i}`)

// --- Mouth: upper lip arc, lower lip arc, inner-mouth ring between them.
//     Upper lip dips slightly in the middle (Cupid's bow gestured at);
//     lower lip is a shallower arc. Corners at x ≈ ±0.22.
const mouthUpper: FaceVertex[] = [
  v('mouth_upper_corner_l', -0.22, -0.32),
  v('mouth_upper_l1', -0.13, -0.27),
  v('mouth_upper_cupid_l', -0.05, -0.30),
  v('mouth_upper_cupid_r', 0.05, -0.30),
  v('mouth_upper_r1', 0.13, -0.27),
  v('mouth_upper_corner_r', 0.22, -0.32),
]
const mouthLower: FaceVertex[] = [
  v('mouth_lower_corner_l', -0.22, -0.32),
  v('mouth_lower_l1', -0.12, -0.38),
  v('mouth_lower_c', 0, -0.40),
  v('mouth_lower_r1', 0.12, -0.38),
  v('mouth_lower_corner_r', 0.22, -0.32),
]
// Inner mouth — the dark interior that expands horizontally when jaw opens.
const mouthInner: FaceVertex[] = [
  v('mouth_inner_l', -0.10, -0.34),
  v('mouth_inner_c', 0, -0.35),
  v('mouth_inner_r', 0.10, -0.34),
]

// --- Nose: simple vertical chain, no special semantics. Stays static.
const nose: FaceVertex[] = [
  v('nose_top', 0, 0.15),
  v('nose_bridge', 0, 0.0),
  v('nose_tip', 0, -0.10),
  v('nose_nostril_l', -0.06, -0.13),
  v('nose_nostril_r', 0.06, -0.13),
]

const vertices: FaceVertex[] = [
  ...head,
  ...eyeLeft,
  ...eyeRight,
  ...browLeft,
  ...browRight,
  ...mouthUpper,
  ...mouthLower,
  ...mouthInner,
  ...nose,
]

const edges: [string, string][] = [
  ...ringEdges(head),
  ...ringEdges(eyeLeft),
  ...ringEdges(eyeRight),
  ...chainEdges(browLeft),
  ...chainEdges(browRight),
  ...chainEdges(mouthUpper),
  ...chainEdges(mouthLower),
  // Mouth corners connect upper to lower so the mouth closes into a loop.
  ['mouth_upper_corner_l', 'mouth_lower_corner_l'],
  ['mouth_upper_corner_r', 'mouth_lower_corner_r'],
  // Inner mouth fans into the lip corners.
  ['mouth_inner_l', 'mouth_upper_corner_l'],
  ['mouth_inner_r', 'mouth_upper_corner_r'],
  ['mouth_inner_l', 'mouth_inner_c'],
  ['mouth_inner_c', 'mouth_inner_r'],
  // Nose
  ['nose_top', 'nose_bridge'],
  ['nose_bridge', 'nose_tip'],
  ['nose_tip', 'nose_nostril_l'],
  ['nose_tip', 'nose_nostril_r'],
]

/**
 * The complete sample face_definition. Stable identity (no per-mount
 * randomization) so the workbench is deterministic.
 */
export const WORKBENCH_FACE_DEFINITION: FaceDefinition = {
  vertices,
  edges,
  identity_seed: 1,
  metadata: {
    wireframe: {
      // Mild neon cyan/magenta palette to match the platform's wireframe
      // aesthetic; per-canvas style can still override.
      suggested_primary_color: '#00ffcc',
      suggested_glow_color: '#ff00ff',
      suggested_glow_intensity: 0.65,
      line_style: 'solid',
      idle_animation: 'subtle',
      audio_reactivity: 'standard',
    } as any,
    // The workbench page reads this to label the canvas; not used by
    // the rig itself.
    label: 'Workbench reference face',
  },
}

/**
 * Build an Avatar-shaped wrapper suitable for the canvas's
 * `avatarOverride` prop. Renders the workbench face with the requested
 * idle animation type.
 */
export function buildWorkbenchAvatar(idleAnimation: 'none' | 'subtle' | 'breathing' | 'pulsing' | 'glitching' = 'subtle'): Avatar {
  return {
    id: -1,
    agent_id: -1,
    ecosystem_id: -1,
    model_url: '',
    design_type: 'wireframe',
    avatar_config: {
      avatar_type: 'wireframe',
      face_definition: {
        ...WORKBENCH_FACE_DEFINITION,
        metadata: {
          ...WORKBENCH_FACE_DEFINITION.metadata,
          wireframe: {
            ...(WORKBENCH_FACE_DEFINITION.metadata?.wireframe as any),
            idle_animation: idleAnimation,
          },
        },
      } as any,
    },
    processing_status: 'ready',
    created_at: new Date(0).toISOString(),
  } as Avatar
}
