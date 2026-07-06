import React, { useEffect, useRef } from 'react'
import { useAudioAnalyzer, useAudioAnalyzerWithConfig } from '../../hooks/useAudioAnalyzer'
import type { AudioAnalysisData, VisualizerConfig, VisualizerProps, VisualizerType } from '../../types/audioVisualizer'
import { BarsVisualizer } from './BarsVisualizer'
import { BlocksVisualizer } from './BlocksVisualizer'
import { NeuralVisualizer } from './NeuralVisualizer'
import { OrbVisualizer } from './OrbVisualizer'
import { ParticlesVisualizer } from './ParticlesVisualizer'
import { RadialVisualizer } from './RadialVisualizer'
import { SpectrumVisualizer } from './SpectrumVisualizer'
import { WaveformVisualizer } from './WaveformVisualizer'
/**
 * AudioVisualizer - Unified Visualizer Component
 *
 * Main entry point that renders the appropriate visualizer based on config.
 * Handles audio analysis and provides a consistent interface.
 */



/**
 * Map of visualizer types to their components
 */
const VISUALIZER_COMPONENTS: Record<VisualizerType, React.FC<VisualizerProps>> = {
  bars: BarsVisualizer,
  waveform: WaveformVisualizer,
  radial: RadialVisualizer,
  orb: OrbVisualizer,
  neural: NeuralVisualizer,
  particles: ParticlesVisualizer,
  spectrum: SpectrumVisualizer,
  blocks: BlocksVisualizer,
};

export interface AudioVisualizerProps {
  /** Visualizer configuration */
  config: VisualizerConfig;
  /** Optional audio element to analyze (alternative to audioData) */
  audioElement?: HTMLAudioElement | null;
  /** Optional pre-analyzed audio data (alternative to audioElement) */
  audioData?: AudioAnalysisData | null;
  /** Connect to microphone instead of audio element */
  useMicrophone?: boolean;
  /** Override width */
  width?: number;
  /** Override height */
  height?: number;
  /** CSS class name */
  className?: string;
  /** Inline styles */
  style?: React.CSSProperties;
  /** Callback when audio analysis updates */
  onAudioUpdate?: (data: AudioAnalysisData | null) => void;
  /** Callback on beat detection */
  onBeat?: () => void;
}

/**
 * Main AudioVisualizer component
 *
 * Usage:
 * ```tsx
 * // With audio element
 * <AudioVisualizer config={config} audioElement={audioRef.current} />
 *
 * // With microphone
 * <AudioVisualizer config={config} useMicrophone />
 *
 * // With external audio data
 * <AudioVisualizer config={config} audioData={myAudioData} />
 * ```
 */
export const AudioVisualizer: React.FC<AudioVisualizerProps> = ({
  config,
  audioElement,
  audioData: externalAudioData,
  useMicrophone = false,
  width,
  height,
  className,
  style,
  onAudioUpdate,
  onBeat,
}) => {
  const prevBeatRef = useRef<boolean>(false);

  // Use internal audio analyzer if no external data provided
  const {
    audioData: internalAudioData,
    connectAudioElement,
    connectMicrophone,
    disconnect,
    error,
  } = useAudioAnalyzerWithConfig(externalAudioData ? null : config);

  // Determine which audio data to use
  const audioData = externalAudioData ?? internalAudioData;

  // Connect to audio element when provided
  useEffect(() => {
    if (externalAudioData) return; // Using external data

    if (useMicrophone) {
      connectMicrophone();
    } else if (audioElement) {
      connectAudioElement(audioElement);
    }

    return () => {
      if (!externalAudioData) {
        disconnect();
      }
    };
  }, [audioElement, useMicrophone, externalAudioData, connectAudioElement, connectMicrophone, disconnect]);

  // Notify on audio updates
  useEffect(() => {
    onAudioUpdate?.(audioData);
  }, [audioData, onAudioUpdate]);

  // Detect beats and notify
  useEffect(() => {
    if (audioData?.beatDetected && !prevBeatRef.current) {
      onBeat?.();
    }
    prevBeatRef.current = audioData?.beatDetected ?? false;
  }, [audioData?.beatDetected, onBeat]);

  // Get the appropriate visualizer component
  const VisualizerComponent = VISUALIZER_COMPONENTS[config.type];

  if (!VisualizerComponent) {
    console.warn(`Unknown visualizer type: ${config.type}`);
    return null;
  }

  if (!config.enabled) {
    return null;
  }

  return (
    <div className={className} style={{ position: 'relative', ...style }}>
      <VisualizerComponent
        config={config}
        audioData={audioData}
        width={width}
        height={height}
      />
      {error && (
        <div
          style={{
            position: 'absolute',
            bottom: 4,
            left: 4,
            fontSize: 10,
            color: '#ff4444',
            backgroundColor: 'rgba(0,0,0,0.8)',
            padding: '2px 6px',
            borderRadius: 2,
          }}
        >
          {error}
        </div>
      )}
    </div>
  );
};

/**
 * Hook to get available visualizer types
 */
export function useVisualizerTypes(): VisualizerType[] {
  return Object.keys(VISUALIZER_COMPONENTS) as VisualizerType[];
}

/**
 * Check if a visualizer type is valid
 */
export function isValidVisualizerType(type: string): type is VisualizerType {
  return type in VISUALIZER_COMPONENTS;
}

export default AudioVisualizer;
