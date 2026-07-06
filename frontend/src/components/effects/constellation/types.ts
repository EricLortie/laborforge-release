
/**
 * Constellation Field Types
 * 
 * Core data structures for the constellation visualization component.
 */

// === Core Geometry ===

export interface Point {
  x: number;
  y: number;
}

export interface Bounds {
  x: number;
  y: number;
  width: number;
  height: number;
}

// === Node Types ===

export interface NodeData {
  type?: string;
  label?: string;
  entityId?: number;
  entitySlug?: string;
  metadata?: Record<string, unknown>;
}

export interface ConstellationNode {
  id: string;
  position: Point;
  isData: boolean;
  size?: number;
  color?: string;
  opacity?: number;
  glow?: boolean;
  data?: NodeData;
  depth?: number;
  parentId?: string;
}

// === Edge Types ===

export type EdgeStyle = 'solid' | 'dashed' | 'dotted';
export type EdgeType = 'branch' | 'connection' | 'causal' | 'temporal' | 'fill';

export interface ConstellationEdge {
  id: string;
  source: string;
  target: string;
  width?: number;
  color?: string;
  opacity?: number;
  style?: EdgeStyle;
  animated?: boolean;
  directed?: boolean;
  type?: EdgeType;
  data?: Record<string, unknown>;
}

// === Graph ===

export interface ConstellationGraph {
  nodes: ConstellationNode[];
  edges: ConstellationEdge[];
}

// === Seed Points ===

export interface SeedPoint extends Point {
  id?: string;
  data?: NodeData;
}

// === Configuration ===

export interface GenerationConfig {
  branchCount: [number, number];
  branchLength: [number, number];
  maxDepth: number;
  fillSpace: boolean;
  fillDensity: number;
  fillFromEdges: boolean;
  minNodeDistance: number;
  boundaryPadding: number;
}

export interface StyleConfig {
  dataNodeColor: string;
  dataNodeSize: number;
  dataNodeOpacity: number;
  dataNodeGlow: boolean;
  decorNodeColor: string;
  decorNodeSize: number;
  decorNodeOpacity: number;
  edgeColor: string;
  edgeWidth: number;
  edgeOpacity: number;
  dataEdgeOpacity: number;
}

export interface AnimationConfig {
  pulseSpeed: number;
  twinkleSpeed: number;
  driftSpeed: number;
}

// === Component Props ===

export interface ConstellationFieldProps {
  nodes?: ConstellationNode[];
  edges?: ConstellationEdge[];
  seeds?: SeedPoint[];
  generation?: Partial<GenerationConfig>;
  style?: Partial<StyleConfig>;
  animate?: boolean;
  animationConfig?: Partial<AnimationConfig>;
  interactive?: boolean;
  onNodeHover?: (node: ConstellationNode | null, event: MouseEvent) => void;
  onNodeClick?: (node: ConstellationNode, event: MouseEvent) => void;
  onEdgeClick?: (edge: ConstellationEdge, event: MouseEvent) => void;
  width?: number | string;
  height?: number | string;
  className?: string;
}

// === Defaults ===

export const DEFAULT_GENERATION_CONFIG: GenerationConfig = {
  branchCount: [2, 4],
  branchLength: [50, 150],
  maxDepth: 3,
  fillSpace: true,
  fillDensity: 0.3,
  fillFromEdges: true,
  minNodeDistance: 30,
  boundaryPadding: 20,
};

export const DEFAULT_STYLE_CONFIG: StyleConfig = {
  dataNodeColor: '#6366f1',
  dataNodeSize: 4,
  dataNodeOpacity: 0.8,
  dataNodeGlow: true,
  decorNodeColor: '#6366f1',
  decorNodeSize: 1.5,
  decorNodeOpacity: 0.25,
  edgeColor: '#6366f1',
  edgeWidth: 1,
  edgeOpacity: 0.1,
  dataEdgeOpacity: 0.25,
};

export const DEFAULT_ANIMATION_CONFIG: AnimationConfig = {
  pulseSpeed: 0.5,
  twinkleSpeed: 0.3,
  driftSpeed: 0,
};
