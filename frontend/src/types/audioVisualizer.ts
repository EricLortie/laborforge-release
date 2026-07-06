
/**
 * Audio Visualizer Type Definitions
 *
 * TypeScript interfaces for audio visualization configuration.
 * Matches backend Pydantic schemas in modules/schemas/audio_visualizer.py
 */

/**
 * Available visualizer types
 */
export type VisualizerType =
  | 'bars' // Classic equalizer bars
  | 'waveform' // Oscilloscope-style waveform
  | 'radial' // Circular/radial bars
  | 'particles' // Reactive particle system
  | 'orb' // Pulsing energy orb
  | 'neural' // AI-themed node network
  | 'spectrum' // Gradient spectrum display
  | 'blocks'; // Grid of reactive blocks

/**
 * Predefined color schemes
 */
export type VisualizerColorScheme =
  | 'neon_green'
  | 'cyberpunk'
  | 'sunset'
  | 'ocean'
  | 'monochrome'
  | 'rainbow'
  | 'fire'
  | 'ice'
  | 'custom';

/**
 * Reactivity sensitivity levels
 */
export type VisualizerReactivity = 'subtle' | 'normal' | 'intense' | 'chaotic';

/**
 * Color configuration for visualizers
 */
export interface VisualizerColorConfig {
  scheme: VisualizerColorScheme;
  primary: string;
  secondary: string;
  accent: string;
  background: string;
  glow_color: string;
  glow_intensity: number;
  gradient_stops?: string[];
}

/**
 * Configuration for bars visualizer
 */
export interface BarsConfig {
  bar_count: number;
  bar_width: number;
  bar_spacing: number;
  bar_radius: number;
  mirror: boolean;
  symmetrical: boolean;
  smoothing: number;
  min_height: number;
}

/**
 * Configuration for waveform visualizer
 */
export interface WaveformConfig {
  line_width: number;
  samples: number;
  fill: boolean;
  fill_opacity: number;
  smoothing: number;
  centered: boolean;
}

/**
 * Configuration for radial visualizer
 */
export interface RadialConfig {
  bar_count: number;
  inner_radius: number;
  outer_radius: number;
  rotation_speed: number;
  mirror: boolean;
  glow: boolean;
}

/**
 * Configuration for particles visualizer
 */
export interface ParticlesConfig {
  particle_count: number;
  min_size: number;
  max_size: number;
  speed_factor: number;
  spawn_rate: number;
  gravity: number;
  trail_length: number;
  connection_distance: number;
}

/**
 * Configuration for orb visualizer
 */
export interface OrbConfig {
  base_radius: number;
  pulse_intensity: number;
  distortion: number;
  layers: number;
  inner_glow: boolean;
  outer_rings: boolean;
  noise_scale: number;
}

/**
 * Configuration for neural visualizer
 */
export interface NeuralConfig {
  node_count: number;
  min_connections: number;
  max_connections: number;
  node_size: number;
  pulse_nodes: boolean;
  pulse_connections: boolean;
  flow_particles: boolean;
  layout: 'force' | 'circular' | 'grid';
}

/**
 * Configuration for spectrum visualizer
 */
export interface SpectrumConfig {
  segments: number;
  height: number;
  peaks_enabled: boolean;
  peak_fall_speed: number;
  peak_hold_time: number;
  gradient: boolean;
}

/**
 * Configuration for blocks visualizer
 */
export interface BlocksConfig {
  grid_cols: number;
  grid_rows: number;
  gap: number;
  block_radius: number;
  mode: 'frequency' | 'amplitude' | 'random';
  wave_effect: boolean;
}

/**
 * Complete visualizer configuration
 */
export interface VisualizerConfig {
  id?: string;
  name: string;
  type: VisualizerType;
  enabled: boolean;

  // Dimensions
  width: number;
  height: number;
  fps: number;
  reactivity: VisualizerReactivity;

  // Audio processing
  fft_size: number;
  smoothing_time: number;
  min_decibels: number;
  max_decibels: number;

  // Visual settings
  colors: VisualizerColorConfig;

  // Type-specific configurations
  bars?: BarsConfig;
  waveform?: WaveformConfig;
  radial?: RadialConfig;
  particles?: ParticlesConfig;
  orb?: OrbConfig;
  neural?: NeuralConfig;
  spectrum?: SpectrumConfig;
  blocks?: BlocksConfig;

  // Metadata
  description?: string;
  tags?: string[];
}

/**
 * A named visualizer preset
 */
export interface VisualizerPreset {
  id: string;
  name: string;
  description: string;
  category: string;
  config: VisualizerConfig;
  thumbnail_url?: string;
  is_default: boolean;
  is_system: boolean;
}

/**
 * Audio analysis data passed to visualizers
 */
export interface AudioAnalysisData {
  // Raw frequency data (0-255 per bin)
  frequencyData: Uint8Array;
  // Raw time domain data (0-255, centered at 128)
  timeDomainData: Uint8Array;
  // Processed values
  rms: number; // 0-1 volume level
  peak: number; // 0-1 peak level
  // Frequency bands (0-1 normalized)
  bass: number;
  mid: number;
  treble: number;
  // Additional analysis
  isSilent: boolean;
  beatDetected: boolean;
}

/**
 * Visualizer component props
 */
export interface VisualizerProps {
  config: VisualizerConfig;
  audioData: AudioAnalysisData | null;
  width?: number;
  height?: number;
  className?: string;
  style?: React.CSSProperties;
}

/**
 * Reactivity multipliers for each level
 */
export const REACTIVITY_MULTIPLIERS: Record<VisualizerReactivity, number> = {
  subtle: 0.5,
  normal: 1.0,
  intense: 1.8,
  chaotic: 3.0,
};

/**
 * Default configurations for each visualizer type
 */
export const DEFAULT_TYPE_CONFIGS: Record<VisualizerType, Partial<VisualizerConfig>> = {
  bars: {
    bars: {
      bar_count: 32,
      bar_width: 0.8,
      bar_spacing: 0.2,
      bar_radius: 2,
      mirror: false,
      symmetrical: false,
      smoothing: 0.7,
      min_height: 0.02,
    },
  },
  waveform: {
    waveform: {
      line_width: 2,
      samples: 128,
      fill: true,
      fill_opacity: 0.3,
      smoothing: 0.5,
      centered: true,
    },
  },
  radial: {
    radial: {
      bar_count: 64,
      inner_radius: 0.3,
      outer_radius: 0.9,
      rotation_speed: 0.5,
      mirror: true,
      glow: true,
    },
  },
  particles: {
    particles: {
      particle_count: 100,
      min_size: 2,
      max_size: 8,
      speed_factor: 1,
      spawn_rate: 0.5,
      gravity: 0,
      trail_length: 5,
      connection_distance: 100,
    },
  },
  orb: {
    orb: {
      base_radius: 0.3,
      pulse_intensity: 0.3,
      distortion: 0.5,
      layers: 3,
      inner_glow: true,
      outer_rings: true,
      noise_scale: 1,
    },
  },
  neural: {
    neural: {
      node_count: 20,
      min_connections: 2,
      max_connections: 5,
      node_size: 8,
      pulse_nodes: true,
      pulse_connections: true,
      flow_particles: true,
      layout: 'force',
    },
  },
  spectrum: {
    spectrum: {
      segments: 64,
      height: 1,
      peaks_enabled: true,
      peak_fall_speed: 0.02,
      peak_hold_time: 30,
      gradient: true,
    },
  },
  blocks: {
    blocks: {
      grid_cols: 16,
      grid_rows: 8,
      gap: 2,
      block_radius: 2,
      mode: 'frequency',
      wave_effect: true,
    },
  },
};

/**
 * Predefined color schemes
 */
export const COLOR_SCHEMES: Record<VisualizerColorScheme, VisualizerColorConfig> = {
  neon_green: {
    scheme: 'neon_green',
    primary: '#00ff00',
    secondary: '#00ff88',
    accent: '#00ffcc',
    background: '#0a0a0a',
    glow_color: '#00ff44',
    glow_intensity: 0.6,
  },
  cyberpunk: {
    scheme: 'cyberpunk',
    primary: '#ff00ff',
    secondary: '#00ffff',
    accent: '#ffff00',
    background: '#0a0012',
    glow_color: '#ff00ff',
    glow_intensity: 0.7,
  },
  sunset: {
    scheme: 'sunset',
    primary: '#ff6b35',
    secondary: '#f7931e',
    accent: '#ffcc00',
    background: '#1a0a05',
    glow_color: '#ff6b35',
    glow_intensity: 0.5,
  },
  ocean: {
    scheme: 'ocean',
    primary: '#00b4d8',
    secondary: '#0077b6',
    accent: '#90e0ef',
    background: '#03045e',
    glow_color: '#00b4d8',
    glow_intensity: 0.5,
  },
  monochrome: {
    scheme: 'monochrome',
    primary: '#ffffff',
    secondary: '#cccccc',
    accent: '#888888',
    background: '#000000',
    glow_color: '#ffffff',
    glow_intensity: 0.4,
  },
  rainbow: {
    scheme: 'rainbow',
    primary: '#ff0000',
    secondary: '#00ff00',
    accent: '#0000ff',
    background: '#0a0a0a',
    glow_color: '#ffffff',
    glow_intensity: 0.5,
    gradient_stops: ['#ff0000', '#ff8800', '#ffff00', '#00ff00', '#0088ff', '#8800ff'],
  },
  fire: {
    scheme: 'fire',
    primary: '#ff4500',
    secondary: '#ff8c00',
    accent: '#ffd700',
    background: '#1a0500',
    glow_color: '#ff4500',
    glow_intensity: 0.7,
    gradient_stops: ['#ff0000', '#ff4500', '#ff8c00', '#ffd700'],
  },
  ice: {
    scheme: 'ice',
    primary: '#a0d2eb',
    secondary: '#e5e5e5',
    accent: '#ffffff',
    background: '#0a1628',
    glow_color: '#a0d2eb',
    glow_intensity: 0.6,
    gradient_stops: ['#0077b6', '#00b4d8', '#90e0ef', '#caf0f8'],
  },
  custom: {
    scheme: 'custom',
    primary: '#00ff00',
    secondary: '#00ff88',
    accent: '#00ffcc',
    background: '#000000',
    glow_color: '#00ff44',
    glow_intensity: 0.5,
  },
};

/**
 * Create a default visualizer config
 */
export function createDefaultVisualizerConfig(
  type: VisualizerType = 'bars',
  colorScheme: VisualizerColorScheme = 'neon_green'
): VisualizerConfig {
  return {
    name: 'New Visualizer',
    type,
    enabled: true,
    width: 400,
    height: 200,
    fps: 60,
    reactivity: 'normal',
    fft_size: 256,
    smoothing_time: 0.8,
    min_decibels: -90,
    max_decibels: -10,
    colors: { ...COLOR_SCHEMES[colorScheme] },
    ...DEFAULT_TYPE_CONFIGS[type],
  };
}
