
/**
 * Audio Visualizer Components
 *
 * Export all visualizer components and utilities.
 */

// Main unified component
export { AudioVisualizer, useVisualizerTypes, isValidVisualizerType } from './AudioVisualizer';
export type { AudioVisualizerProps } from './AudioVisualizer';

// Individual visualizer components
export { BarsVisualizer } from './BarsVisualizer';
export { WaveformVisualizer } from './WaveformVisualizer';
export { RadialVisualizer } from './RadialVisualizer';
export { OrbVisualizer } from './OrbVisualizer';
export { NeuralVisualizer } from './NeuralVisualizer';
export { ParticlesVisualizer } from './ParticlesVisualizer';
export { SpectrumVisualizer } from './SpectrumVisualizer';
export { BlocksVisualizer } from './BlocksVisualizer';

// Base canvas component
export { VisualizerCanvas } from './VisualizerCanvas';
export type { VisualizerCanvasProps, VisualizerCanvasRef } from './VisualizerCanvas';

// Canvas utilities
export {
  hexToRgb,
  rgbToHex,
  lerpColor,
  getGradientColor,
  drawGlow,
  easeOutQuad,
  easeInOutCubic,
} from './VisualizerCanvas';

// Demo component
export { AudioVisualizerDemo } from './AudioVisualizerDemo';
