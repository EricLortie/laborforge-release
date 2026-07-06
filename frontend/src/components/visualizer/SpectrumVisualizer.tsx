import React, { useCallback, useRef } from 'react'
import type { AudioAnalysisData, SpectrumConfig, VisualizerConfig } from '../../types/audioVisualizer'
import { VisualizerCanvas, getGradientColor, hexToRgb } from './VisualizerCanvas'
/**
 * SpectrumVisualizer - Gradient Spectrum Display
 *
 * Renders frequency data as a smooth gradient spectrum with peak indicators.
 */



interface SpectrumVisualizerProps {
  config: VisualizerConfig;
  audioData: AudioAnalysisData | null;
  width?: number;
  height?: number;
  className?: string;
  style?: React.CSSProperties;
}

const DEFAULT_SPECTRUM: SpectrumConfig = {
  segments: 64,
  height: 1,
  peaks_enabled: true,
  peak_fall_speed: 0.02,
  peak_hold_time: 30,
  gradient: true,
};

const REACTIVITY_MULTS: Record<string, number> = {
  subtle: 0.5,
  normal: 1.0,
  intense: 1.8,
  chaotic: 3.0,
};

export const SpectrumVisualizer: React.FC<SpectrumVisualizerProps> = ({
  config,
  audioData,
  width,
  height,
  className,
  style,
}) => {
  const spectrumConfig = { ...DEFAULT_SPECTRUM, ...config.spectrum };
  const smoothedValuesRef = useRef<number[]>([]);
  const peaksRef = useRef<number[]>([]);
  const peakHoldRef = useRef<number[]>([]);

  const canvasWidth = width ?? config.width;
  const canvasHeight = height ?? config.height;
  const reactivityMult = REACTIVITY_MULTS[config.reactivity] ?? 1.0;

  const handleRender = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number, deltaTime: number) => {
      const { colors } = config;
      const { segments, height: heightMult, peaks_enabled, peak_fall_speed, peak_hold_time, gradient } = spectrumConfig;

      // Initialize arrays
      if (smoothedValuesRef.current.length !== segments) {
        smoothedValuesRef.current = new Array(segments).fill(0);
        peaksRef.current = new Array(segments).fill(0);
        peakHoldRef.current = new Array(segments).fill(0);
      }

      const maxHeight = h * heightMult;
      const segmentWidth = w / segments;

      // Get frequency data
      let values: number[] = new Array(segments).fill(0);
      if (audioData && audioData.frequencyData.length > 0) {
        const binCount = audioData.frequencyData.length;

        for (let i = 0; i < segments; i++) {
          const startBin = Math.floor((i / segments) * binCount);
          const endBin = Math.floor(((i + 1) / segments) * binCount);

          let sum = 0;
          for (let j = startBin; j < endBin; j++) {
            sum += audioData.frequencyData[j];
          }

          const avg = sum / Math.max(1, endBin - startBin);
          values[i] = (avg / 255) * reactivityMult;
        }
      }

      // Apply smoothing and update peaks
      for (let i = 0; i < segments; i++) {
        smoothedValuesRef.current[i] =
          smoothedValuesRef.current[i] * 0.6 + values[i] * 0.4;

        // Update peaks
        if (smoothedValuesRef.current[i] > peaksRef.current[i]) {
          peaksRef.current[i] = smoothedValuesRef.current[i];
          peakHoldRef.current[i] = peak_hold_time;
        } else if (peakHoldRef.current[i] > 0) {
          peakHoldRef.current[i]--;
        } else {
          peaksRef.current[i] = Math.max(0, peaksRef.current[i] - peak_fall_speed);
        }
      }

      // Draw glow layer
      if (colors.glow_intensity > 0) {
        ctx.save();
        ctx.filter = `blur(${10 * colors.glow_intensity}px)`;
        ctx.globalAlpha = colors.glow_intensity * 0.5;

        for (let i = 0; i < segments; i++) {
          const value = smoothedValuesRef.current[i];
          const barHeight = Math.max(2, value * maxHeight);
          const x = i * segmentWidth;
          const y = h - barHeight;

          ctx.fillStyle = colors.glow_color;
          ctx.fillRect(x, y, segmentWidth - 1, barHeight);
        }

        ctx.restore();
      }

      // Draw spectrum bars with gradient
      for (let i = 0; i < segments; i++) {
        const value = smoothedValuesRef.current[i];
        const barHeight = Math.max(2, value * maxHeight);
        const x = i * segmentWidth;
        const y = h - barHeight;

        if (gradient) {
          // Vertical gradient per bar
          const barGradient = ctx.createLinearGradient(x, h, x, y);

          if (colors.gradient_stops && colors.gradient_stops.length > 1) {
            colors.gradient_stops.forEach((color, idx) => {
              barGradient.addColorStop(idx / (colors.gradient_stops!.length - 1), color);
            });
          } else {
            barGradient.addColorStop(0, colors.primary);
            barGradient.addColorStop(0.5, colors.secondary);
            barGradient.addColorStop(1, colors.accent);
          }

          ctx.fillStyle = barGradient;
        } else {
          // Color based on position
          const colorValue = i / segments;
          const color = getGradientColor(
            colorValue,
            colors.gradient_stops || [colors.primary, colors.secondary, colors.accent]
          );
          ctx.fillStyle = color;
        }

        // Draw with slight gap
        ctx.fillRect(x + 1, y, segmentWidth - 2, barHeight);
      }

      // Draw peaks
      if (peaks_enabled) {
        ctx.fillStyle = colors.accent;

        for (let i = 0; i < segments; i++) {
          const peakValue = peaksRef.current[i];
          if (peakValue > 0.01) {
            const peakY = h - peakValue * maxHeight;
            const x = i * segmentWidth;

            // Peak indicator
            ctx.fillRect(x + 1, peakY - 2, segmentWidth - 2, 2);
          }
        }
      }

      // Draw reflection
      ctx.save();
      ctx.globalAlpha = 0.2;
      ctx.scale(1, -1);
      ctx.translate(0, -h * 2);

      for (let i = 0; i < segments; i++) {
        const value = smoothedValuesRef.current[i];
        const barHeight = Math.max(2, value * maxHeight * 0.3);
        const x = i * segmentWidth;
        const y = h - barHeight;

        const reflectGradient = ctx.createLinearGradient(x, h, x, h - barHeight);
        reflectGradient.addColorStop(0, colors.primary);
        reflectGradient.addColorStop(1, 'transparent');

        ctx.fillStyle = reflectGradient;
        ctx.fillRect(x + 1, y, segmentWidth - 2, barHeight);
      }

      ctx.restore();

      // Draw horizontal grid lines
      ctx.strokeStyle = colors.secondary;
      ctx.lineWidth = 0.5;
      ctx.globalAlpha = 0.1;

      const gridLines = 5;
      for (let i = 1; i < gridLines; i++) {
        const y = h - (i / gridLines) * maxHeight;
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }

      ctx.globalAlpha = 1;

      // Beat flash
      if (audioData?.beatDetected) {
        ctx.fillStyle = colors.accent;
        ctx.globalAlpha = 0.1;
        ctx.fillRect(0, 0, w, h);
        ctx.globalAlpha = 1;
      }
    },
    [config, spectrumConfig, audioData, reactivityMult]
  );

  return (
    <VisualizerCanvas
      width={canvasWidth}
      height={canvasHeight}
      backgroundColor={config.colors.background}
      fps={config.fps}
      className={className}
      style={style}
      onRender={handleRender}
    />
  );
};
