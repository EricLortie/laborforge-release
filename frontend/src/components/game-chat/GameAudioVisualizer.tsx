import { useMemo } from 'react'
import { Box, styled } from '@mui/material'
import type { VisualizerColorScheme, VisualizerConfig, VisualizerReactivity, VisualizerType } from '../../types/audioVisualizer'
import { AudioVisualizer } from '../visualizer/AudioVisualizer'
import { shouldForwardTransientProp } from '../../utils/styled'

/**
 * GameAudioVisualizer Component
 *
 * Game-themed wrapper around the AudioVisualizer system.
 * Provides simplified props and game-styled presets.
 *
 * Phase 2: Visual Feedback
 */



/** Game-themed visualizer style presets */
export type GameVisualizerStyle =
  | 'neon'        // Bright cyan neon (default game theme)
  | 'cyberpunk'   // Pink/purple cyberpunk
  | 'minimal'     // Subtle monochrome
  | 'fire'        // Orange/red energy
  | 'ice'         // Blue/white cool
  | 'matrix'      // Green terminal

/** Ordered palette cycle for deriving a per-agent style (minimal omitted — too
 *  dull for a centerpiece). */
const AGENT_VISUALIZER_STYLES: GameVisualizerStyle[] = ['neon', 'cyberpunk', 'ice', 'fire', 'matrix']

/**
 * Deterministic per-agent visualizer style so each agent's audio visual reads as
 * its own vibe (stable across sessions). Defaults to neon.
 */
export function agentVisualizerStyle(agentId?: number | null): GameVisualizerStyle {
  if (!agentId || agentId < 1) return 'neon'
  return AGENT_VISUALIZER_STYLES[agentId % AGENT_VISUALIZER_STYLES.length]
}

// Verified (locally, against the live stack) to render a lively shape at REST —
// no audio — with the per-agent palette: orb (noise pulse), radial (rotating
// ring), neural (drifting node graph). particles renders empty until audio
// flows, and the bar-family goes flat when silent, so they're held back from the
// per-agent default.
const AGENT_VISUALIZER_TYPES: VisualizerType[] = ['orb', 'radial', 'neural']

/**
 * Deterministic per-agent visualizer type, so different agents present a
 * genuinely different audio visual (not just a recolor). Period 3 here vs the
 * style cycle's 5, so type + palette don't move in lockstep across agents.
 */
export function agentVisualizerType(agentId?: number | null): VisualizerType {
  if (!agentId || agentId < 1) return 'orb'
  return AGENT_VISUALIZER_TYPES[agentId % AGENT_VISUALIZER_TYPES.length]
}

/** Visualizer size presets */
export type GameVisualizerSize = 'xs' | 'sm' | 'md' | 'lg' | 'xl' | 'full'

/** Props for GameAudioVisualizer */
export interface GameAudioVisualizerProps {
  /** Visualizer type */
  type?: VisualizerType
  /** Game-themed style preset */
  style?: GameVisualizerStyle
  /** Size preset */
  size?: GameVisualizerSize
  /** Audio element to visualize (use this OR audioData, not both) */
  audioElement?: HTMLAudioElement | null
  /** Pre-analyzed audio data (use this OR audioElement, not both) - for LiveKit integration */
  audioData?: import('../../types/audioVisualizer').AudioAnalysisData | null
  /** Use microphone input instead */
  useMicrophone?: boolean
  /** Audio reactivity level */
  reactivity?: VisualizerReactivity
  /** Whether to show glow effects */
  glow?: boolean
  /** Custom width override */
  width?: number
  /** Custom height override */
  height?: number
  /** CSS class name */
  className?: string
  /** Show border/container */
  showContainer?: boolean
  /** Callback on beat detection */
  onBeat?: () => void
}

// Size dimensions map
const SIZE_DIMENSIONS: Record<GameVisualizerSize, { width: number; height: number }> = {
  xs: { width: 60, height: 40 },
  sm: { width: 120, height: 80 },
  md: { width: 200, height: 120 },
  lg: { width: 300, height: 180 },
  xl: { width: 400, height: 240 },
  full: { width: 0, height: 0 }, // Uses 100%
}

// Style presets with game theme colors
const STYLE_PRESETS: Record<GameVisualizerStyle, Partial<VisualizerConfig['colors']>> = {
  neon: {
    scheme: 'custom' as VisualizerColorScheme,
    primary: '#00f0ff',       // Cyan
    secondary: '#00d4ff',
    accent: '#66f7ff',
    background: 'transparent',
    glow_color: 'rgba(0, 240, 255, 0.5)',
    glow_intensity: 0.8,
    gradient_stops: ['#00f0ff', '#00d4ff', '#0099ff'],
  },
  cyberpunk: {
    scheme: 'cyberpunk' as VisualizerColorScheme,
    primary: '#ff00ff',       // Magenta
    secondary: '#8b5cf6',     // Purple
    accent: '#ec4899',        // Pink
    background: 'transparent',
    glow_color: 'rgba(255, 0, 255, 0.5)',
    glow_intensity: 0.8,
    gradient_stops: ['#ff00ff', '#8b5cf6', '#ec4899'],
  },
  minimal: {
    scheme: 'monochrome' as VisualizerColorScheme,
    primary: '#94a3b8',       // Slate
    secondary: '#64748b',
    accent: '#cbd5e1',
    background: 'transparent',
    glow_color: 'rgba(148, 163, 184, 0.3)',
    glow_intensity: 0.3,
    gradient_stops: ['#94a3b8', '#64748b', '#475569'],
  },
  fire: {
    scheme: 'fire' as VisualizerColorScheme,
    primary: '#f97316',       // Orange
    secondary: '#ef4444',     // Red
    accent: '#fbbf24',        // Amber
    background: 'transparent',
    glow_color: 'rgba(249, 115, 22, 0.5)',
    glow_intensity: 0.7,
    gradient_stops: ['#fbbf24', '#f97316', '#ef4444'],
  },
  ice: {
    scheme: 'ice' as VisualizerColorScheme,
    primary: '#38bdf8',       // Sky blue
    secondary: '#0ea5e9',
    accent: '#e0f2fe',        // Light blue
    background: 'transparent',
    glow_color: 'rgba(56, 189, 248, 0.5)',
    glow_intensity: 0.6,
    gradient_stops: ['#e0f2fe', '#38bdf8', '#0284c7'],
  },
  matrix: {
    scheme: 'neon_green' as VisualizerColorScheme,
    primary: '#22c55e',       // Green
    secondary: '#16a34a',
    accent: '#4ade80',
    background: 'transparent',
    glow_color: 'rgba(34, 197, 94, 0.5)',
    glow_intensity: 0.7,
    gradient_stops: ['#4ade80', '#22c55e', '#16a34a'],
  },
}

// Default configs per visualizer type
const TYPE_DEFAULTS: Partial<Record<VisualizerType, Partial<VisualizerConfig>>> = {
  bars: {
    bars: {
      bar_count: 32,
      bar_width: 4,
      bar_spacing: 2,
      bar_radius: 2,
      mirror: false,
      symmetrical: true,
      smoothing: 0.8,
      min_height: 2,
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
      // inner_radius / outer_radius are FRACTIONS of the canvas maxRadius in
      // RadialVisualizer (innerR = maxRadius * inner_radius), not pixels — pixel
      // values made the bars dozens of times the canvas and filled it solid.
      bar_count: 64,
      inner_radius: 0.3,
      outer_radius: 0.9,
      rotation_speed: 0.5,
      mirror: true,
      glow: true,
    },
  },
  orb: {
    orb: {
      // base_radius / pulse_intensity are FRACTIONS of the canvas' maxRadius in
      // OrbVisualizer (baseR = maxRadius * base_radius), not pixels. A pixel
      // value here (e.g. 40) makes the orb ~40× the canvas and fills it solid —
      // that was the "cyan rectangle" in the avatar/voice fallback.
      base_radius: 0.34,
      pulse_intensity: 0.5,
      distortion: 0.4,
      layers: 3,
      inner_glow: true,
      outer_rings: true,
      noise_scale: 0.7,
    },
  },
  neural: {
    neural: {
      node_count: 20,
      min_connections: 1,
      max_connections: 4,
      node_size: 4,
      pulse_nodes: true,
      pulse_connections: true,
      flow_particles: false,
      layout: 'force',
    },
  },
  spectrum: {
    spectrum: {
      segments: 64,
      height: 200,
      peaks_enabled: true,
      peak_fall_speed: 0.95,
      peak_hold_time: 200,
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
      wave_effect: false,
    },
  },
  particles: {
    particles: {
      particle_count: 100,
      min_size: 2,
      max_size: 6,
      speed_factor: 1,
      spawn_rate: 0.5,
      gravity: 0,
      trail_length: 8,
      connection_distance: 80,
    },
  },
}

const VisualizerContainer = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $showContainer: boolean }>(({ $showContainer }) => ({
  position: 'relative',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  overflow: 'hidden',
  ...$showContainer && {
    backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.9))',
    border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
    borderRadius: '12px',
    padding: '12px',
  },
}))

/**
 * GameAudioVisualizer - Game-themed audio visualizer
 *
 * Wraps the base AudioVisualizer with game-styled presets
 * and simplified configuration options.
 *
 * @example
 * ```tsx
 * // Simple usage with audio element
 * <GameAudioVisualizer
 *   type="bars"
 *   style="neon"
 *   size="md"
 *   audioElement={audioRef.current}
 * />
 *
 * // With microphone
 * <GameAudioVisualizer
 *   type="orb"
 *   style="cyberpunk"
 *   useMicrophone
 *   reactivity="intense"
 * />
 * ```
 */
export function GameAudioVisualizer({
  type = 'bars',
  style = 'neon',
  size = 'md',
  audioElement,
  audioData,
  useMicrophone = false,
  reactivity = 'normal',
  glow = true,
  width: customWidth,
  height: customHeight,
  className,
  showContainer = false,
  onBeat,
}: GameAudioVisualizerProps) {
  // Build the full config from presets
  const config = useMemo<VisualizerConfig>(() => {
    const styleColors = STYLE_PRESETS[style]
    const typeDefaults = TYPE_DEFAULTS[type] || {}
    const dimensions = SIZE_DIMENSIONS[size]

    return {
      enabled: true,
      type,
      colors: {
        scheme: styleColors.scheme || 'custom',
        primary: styleColors.primary || '#00f0ff',
        secondary: styleColors.secondary || '#00d4ff',
        accent: styleColors.accent || '#66f7ff',
        background: styleColors.background || 'transparent',
        glow_color: glow ? styleColors.glow_color || 'rgba(0, 240, 255, 0.5)' : 'transparent',
        glow_intensity: glow ? styleColors.glow_intensity || 0.5 : 0,
        gradient_stops: styleColors.gradient_stops,
      },
      reactivity,
      ...typeDefaults,
    } as VisualizerConfig
  }, [type, style, glow, reactivity])

  // Determine dimensions
  const dimensions = SIZE_DIMENSIONS[size]
  const finalWidth = customWidth || (size === 'full' ? undefined : dimensions.width)
  const finalHeight = customHeight || (size === 'full' ? undefined : dimensions.height)

  return (
    <VisualizerContainer
      $showContainer={showContainer}
      className={className}
      sx={{
        width: size === 'full' ? '100%' : finalWidth,
        height: size === 'full' ? '100%' : finalHeight,
      }}
    >
      <AudioVisualizer
        config={config}
        audioElement={audioData ? undefined : audioElement}
        audioData={audioData}
        useMicrophone={audioData ? false : useMicrophone}
        width={finalWidth}
        height={finalHeight}
        onBeat={onBeat}
      />
    </VisualizerContainer>
  )
}

export default GameAudioVisualizer
