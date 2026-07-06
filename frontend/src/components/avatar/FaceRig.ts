import { FaceParams, FaceVertex } from '../../types/avatar'
/**
 * Face Rig - Component-Aware Expression Logic
 *
 * Applies expression parameters to vertex positions based on vertex name patterns.
 * Uses pattern-based matching to work with component-based vertex naming.
 * Supports expression presets with smooth transitions.
 */



/**
 * Expression preset definitions.
 * Each expression defines offsets to add to the base face params.
 */
export const EXPRESSION_PRESETS: Record<string, Partial<FaceParams>> = {
  neutral: {
    jawOpen: 0,
    mouthWide: 0,
    smile: 0,
    browUp: 0,
    browPinch: 0,
    headNod: 0,
    headTilt: 0,
  },
  happy: {
    smile: 0.6,
    browUp: 0.2,
    mouthWide: 0.1,
  },
  sad: {
    smile: -0.3,
    browUp: -0.2,
    browPinch: 0.3,
    headNod: -0.1,
  },
  angry: {
    browPinch: 0.5,
    browUp: -0.2,
    smile: -0.2,
    jawOpen: 0.1,
  },
  surprised: {
    browUp: 0.7,
    jawOpen: 0.4,
    mouthWide: -0.2,
  },
  thinking: {
    browUp: 0.3,
    browPinch: 0.2,
    headTilt: 0.15,
  },
  speaking: {
    // Dynamic from audio - just a slight smile
    smile: 0.1,
  },
};

/**
 * Get expression preset by name (case-insensitive).
 * Returns neutral if expression not found.
 */
export function getExpressionPreset(expressionName: string): Partial<FaceParams> {
  const key = expressionName.toLowerCase();
  return EXPRESSION_PRESETS[key] || EXPRESSION_PRESETS.neutral;
}

/**
 * Blend expression preset into face params.
 * Adds expression offsets to the base params.
 *
 * @param baseParams - Current face params (e.g., from audio)
 * @param expressionName - Expression preset name
 * @param intensity - Blend intensity (0-1, default 1)
 */
export function blendExpressionIntoParams(
  baseParams: FaceParams,
  expressionName: string,
  intensity: number = 1
): FaceParams {
  const preset = getExpressionPreset(expressionName);
  const clampedIntensity = Math.max(0, Math.min(1, intensity));

  return {
    jawOpen: baseParams.jawOpen + (preset.jawOpen || 0) * clampedIntensity,
    mouthWide: baseParams.mouthWide + (preset.mouthWide || 0) * clampedIntensity,
    smile: baseParams.smile + (preset.smile || 0) * clampedIntensity,
    browUp: baseParams.browUp + (preset.browUp || 0) * clampedIntensity,
    browPinch: baseParams.browPinch + (preset.browPinch || 0) * clampedIntensity,
    headNod: baseParams.headNod + (preset.headNod || 0) * clampedIntensity,
    headTilt: baseParams.headTilt + (preset.headTilt || 0) * clampedIntensity,
  };
}

/**
 * Linearly interpolate between two FaceParams.
 * Used for smooth expression transitions.
 *
 * @param from - Starting params
 * @param to - Target params
 * @param t - Interpolation factor (0-1)
 */
export function lerpFaceParams(from: FaceParams, to: FaceParams, t: number): FaceParams {
  const clampedT = Math.max(0, Math.min(1, t));
  const invT = 1 - clampedT;

  return {
    jawOpen: from.jawOpen * invT + to.jawOpen * clampedT,
    mouthWide: from.mouthWide * invT + to.mouthWide * clampedT,
    smile: from.smile * invT + to.smile * clampedT,
    browUp: from.browUp * invT + to.browUp * clampedT,
    browPinch: from.browPinch * invT + to.browPinch * clampedT,
    headNod: from.headNod * invT + to.headNod * clampedT,
    headTilt: from.headTilt * invT + to.headTilt * clampedT,
  };
}

/**
 * Apply expression parameters to a vertex position.
 * 
 * Pattern-based rig logic - modifies vertex position based on name patterns and parameters.
 * Works with component-based naming (eye_left_*, mouth_upper_*, etc.)
 * 
 * @param vertex - Vertex with base position
 * @param params - Face expression parameters
 * @returns Modified vertex position [x, y, z]
 */
export function applyExpressionToVertex(
  vertex: FaceVertex,
  params: FaceParams
): [number, number, number] {
  const [baseX, baseY, baseZ] = vertex.position;
  let x = baseX;
  let y = baseY;
  let z = baseZ;
  
  // Mouth: open vertically (y-axis) - upper lip up, lower lip down
  if (vertex.name.startsWith("mouth_")) {
    // Inner mouth opening - PRIMARY: expand horizontally when mouth opens
    if (vertex.name.startsWith("mouth_inner_")) {
      // PRIMARY ACTION: Expand horizontally to show mouth opening
      // The inner mouth should expand horizontally (wider opening)
      const widthSign = baseX >= 0 ? 1 : -1;
      x += widthSign * params.jawOpen * 0.4; // Strong horizontal expansion
      
      // Secondary: Stay centered vertically between upper and lower lips
      y = baseY; // Center between upper (moving up) and lower (moving down)
    }
    // Upper lip - PRIMARY: move UP (y-axis) when mouth opens
    else if (vertex.name.startsWith("mouth_upper_")) {
      // PRIMARY ACTION: Move up vertically to create opening
      y = baseY + params.jawOpen * 0.3; // Strong vertical movement UP
      
      // Secondary: Only apply positive mouthWide (don't pull lips together when opening)
      const widthSign = baseX >= 0 ? 1 : -1;
      // Only widen if mouthWide is positive, or if jaw is opening
      if (params.mouthWide > 0 || params.jawOpen > 0.1) {
        x += widthSign * Math.max(params.mouthWide, 0) * 0.06;
      }
      
      // smile = raise corners slightly (detect corners by position, not index)
      // Corners are at the extreme left/right of the mouth (high |x| value)
      const isCorner = Math.abs(baseX) > 0.15; // Corners are far from center
      
      if (isCorner) {
        y += params.smile * 0.1;
      }
    }
    // Lower lip - PRIMARY: move DOWN (y-axis) when mouth opens
    else if (vertex.name.startsWith("mouth_lower_")) {
      // PRIMARY ACTION: Move down vertically to create opening
      y = baseY - params.jawOpen * 0.3; // Strong vertical movement DOWN
      
      // Secondary: Only apply positive mouthWide (don't pull lips together when opening)
      const widthSign = baseX >= 0 ? 1 : -1;
      // Only widen if mouthWide is positive, or if jaw is opening
      if (params.mouthWide > 0 || params.jawOpen > 0.1) {
        x += widthSign * Math.max(params.mouthWide, 0) * 0.06;
      }
      
      // smile = raise corners slightly (detect corners by position, not index)
      // Corners are at the extreme left/right of the mouth (high |x| value)
      const isCorner = Math.abs(baseX) > 0.15; // Corners are far from center
      
      if (isCorner) {
        y += params.smile * 0.1;
      }
    }
  }
  
  // Brows
  if (vertex.name.startsWith("brow_left_") || vertex.name.startsWith("brow_right_")) {
    // lift
    y += params.browUp * 0.12;
    
    // pinch towards center
    const dir = vertex.name.startsWith("brow_left_") ? 1 : -1;
    x += dir * params.browPinch * -0.06;
  }
  
  // Head nod/tilt as simple translation for now (can be full matrix later)
  // nod: move entire face up/down slightly
  y += params.headNod * 0.03;
  
  // tilt: move horizontally
  x += params.headTilt * 0.03;
  
  // Clamp to prevent extreme distortion
  x = Math.max(-2, Math.min(2, x));
  y = Math.max(-2, Math.min(2, y));
  z = Math.max(-0.5, Math.min(0.5, z));
  
  return [x, y, z];
}

/**
 * Apply expression parameters to all vertices in a face definition.
 * 
 * @param vertices - Array of vertices
 * @param params - Face expression parameters
 * @returns Array of modified vertex positions
 */
export function applyExpressionToVertices(
  vertices: FaceVertex[],
  params: FaceParams
): Map<string, [number, number, number]> {
  const positions = new Map<string, [number, number, number]>();
  
  for (const vertex of vertices) {
    positions.set(vertex.name, applyExpressionToVertex(vertex, params));
  }
  
  return positions;
}

