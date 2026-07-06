
/**
 * Avatar Type Definitions
 *
 * TypeScript interfaces for wireframe face definitions and expression parameters.
 */

export interface FaceVertex {
  name: string;
  base: [number, number, number];
  noise: [number, number, number];
  position: [number, number, number];  // Final position after randomization
}

/**
 * Face archetype types - defines overall face style/shape
 */
export type FaceArchetype =
  | 'human'
  | 'geometric'
  | 'abstract'
  | 'robotic'
  | 'ethereal'
  | 'alien'
  | 'crystalline'
  | 'void';

/**
 * Head shape variants
 */
export type HeadShape = 'ellipse' | 'diamond' | 'hexagon' | 'octagon' | 'organic' | 'angular';

/**
 * Animation style hints from backend
 */
export type IdleAnimation = 'none' | 'subtle' | 'breathing' | 'pulsing' | 'glitching';
export type AudioReactivity = 'none' | 'minimal' | 'standard' | 'intense' | 'chaotic';
export type LineStyle = 'solid' | 'dashed' | 'dotted' | 'pulse';

/**
 * Style configuration from wireframe metadata
 */
export interface WireframeStyleConfig {
  suggested_primary_color?: string;
  suggested_glow_color?: string;
  suggested_glow_intensity?: number;
  line_style?: LineStyle;
  idle_animation?: IdleAnimation;
  audio_reactivity?: AudioReactivity;
}

/**
 * Archetype configuration from wireframe metadata
 */
export interface ArchetypeConfig {
  head_shape?: HeadShape;
  symmetry?: 'bilateral' | 'radial' | 'asymmetric';
  edge_style?: string;
  extra_features?: string[];
}

/**
 * Complete wireframe metadata
 */
export interface WireframeMetadata {
  detail_level?: 'low' | 'medium' | 'high' | 'ultra';
  archetype?: FaceArchetype;
  archetype_config?: ArchetypeConfig;
  features?: {
    hair?: boolean;
    ears?: boolean;
    glasses?: boolean;
    facial_hair?: boolean;
    markings?: boolean;
  };
  selections?: Record<string, string>;
  style?: WireframeStyleConfig;
  generator_version?: string;
}

export interface FaceDefinition {
  vertices: FaceVertex[];
  edges: [string, string][];
  identity_seed?: number;  // For reference/repro/debug only
  metadata?: {
    wireframe?: WireframeMetadata;
    [key: string]: any;
  };
}

export interface FaceParams {
  jawOpen: number;     // 0–1
  mouthWide: number;   // -1–1
  smile: number;       // -1–1
  browUp: number;      // 0–1
  browPinch: number;   // 0–1
  headNod: number;     // -1–1
  headTilt: number;   // -1–1
}

export interface AudioFeatures {
  rms: number;         // 0–1
  pitch: number;       // Hz
  energyLow: number;
  energyMid: number;
  energyHigh: number;
  viseme?: string;     // optional
}

