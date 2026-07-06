import React, { useCallback, useRef } from 'react'
import type { AudioAnalysisData, BarsConfig, REACTIVITY_MULTIPLIERS, VisualizerConfig } from '../../types/audioVisualizer'
import { VisualizerCanvas, easeOutQuad, getGradientColor, hexToRgb } from './VisualizerCanvas'
/**
 * BarsVisualizer - Classic Equalizer Bars
 *
 * Renders frequency data as vertical bars with configurable styling.
 */



interface BarsVisualizerProps {
  config: VisualizerConfig;
  audioData: AudioAnalysisData | null;
  width?: number;
  height?: number;
  className?: string;
  style?: React.CSSProperties;
}

const DEFAULT_BARS: BarsConfig = {
  bar_count: 32,
  bar_width: 0.8,
  bar_spacing: 0.2,
  bar_radius: 2,
  mirror: false,
  symmetrical: false,
  smoothing: 0.7,
  min_height: 0.02,
};

const REACTIVITY_MULTS: Record<string, number> = {
  subtle: 0.5,
  normal: 1.0,
  intense: 1.8,
  chaotic: 3.0,
};

export const BarsVisualizer: React.FC<BarsVisualizerProps> = ({
  config,
  audioData,
  width,
  height,
  className,
  style,
}) => {
  const barsConfig = { ...DEFAULT_BARS, ...config.bars };
  const smoothedValuesRef = useRef<number[]>([]);
  const peaksRef = useRef<number[]>([]);
  const peakHoldRef = useRef<number[]>([]);

  const canvasWidth = width ?? config.width;
  const canvasHeight = height ?? config.height;
  const reactivityMult = REACTIVITY_MULTS[config.reactivity] ?? 1.0;

  const handleRender = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number, deltaTime: number) => {
      const { colors } = config;
      const {
        bar_count,
        bar_width,
        bar_spacing,
        bar_radius,
        mirror,
        symmetrical,
        smoothing,
        min_height,
      } = barsConfig;

      // Initialize arrays if needed
      if (smoothedValuesRef.current.length !== bar_count) {
        smoothedValuesRef.current = new Array(bar_count).fill(0);
        peaksRef.current = new Array(bar_count).fill(0);
        peakHoldRef.current = new Array(bar_count).fill(0);
      }

      // Calculate bar dimensions
      const totalWidth = w;
      const totalHeight = mirror ? h / 2 : h;
      const barTotalWidth = totalWidth / bar_count;
      const barWidth = barTotalWidth * bar_width;
      const spacing = barTotalWidth * bar_spacing;

      // Get frequency data
      let values: number[] = new Array(bar_count).fill(0);
      if (audioData && audioData.frequencyData.length > 0) {
        const binCount = audioData.frequencyData.length;
        const binsPerBar = Math.floor(binCount / bar_count);

        for (let i = 0; i < bar_count; i++) {
          let sum = 0;
          const startBin = Math.floor((i / bar_count) * binCount);
          const endBin = Math.floor(((i + 1) / bar_count) * binCount);

          for (let j = startBin; j < endBin; j++) {
            sum += audioData.frequencyData[j];
          }

          const avg = sum / Math.max(1, endBin - startBin);
          values[i] = (avg / 255) * reactivityMult;
        }
      }

      // Make symmetrical if enabled
      if (symmetrical) {
        const half = Math.ceil(bar_count / 2);
        for (let i = 0; i < half; i++) {
          const mirrorIndex = bar_count - 1 - i;
          const avg = (values[i] + values[mirrorIndex]) / 2;
          values[i] = avg;
          values[mirrorIndex] = avg;
        }
      }

      // Apply smoothing and update peaks
      for (let i = 0; i < bar_count; i++) {
        smoothedValuesRef.current[i] =
          smoothedValuesRef.current[i] * smoothing + values[i] * (1 - smoothing);

        // Update peaks
        if (smoothedValuesRef.current[i] > peaksRef.current[i]) {
          peaksRef.current[i] = smoothedValuesRef.current[i];
          peakHoldRef.current[i] = 30; // Hold for 30 frames
        } else if (peakHoldRef.current[i] > 0) {
          peakHoldRef.current[i]--;
        } else {
          peaksRef.current[i] = Math.max(
            0,
            peaksRef.current[i] - 0.02
          );
        }
      }

      // Create gradient
      const gradient = ctx.createLinearGradient(0, totalHeight, 0, 0);
      if (colors.gradient_stops && colors.gradient_stops.length > 1) {
        colors.gradient_stops.forEach((color, i) => {
          gradient.addColorStop(i / (colors.gradient_stops!.length - 1), color);
        });
      } else {
        gradient.addColorStop(0, colors.primary);
        gradient.addColorStop(0.5, colors.secondary);
        gradient.addColorStop(1, colors.accent);
      }

      // Draw glow layer if enabled
      if (colors.glow_intensity > 0) {
        ctx.save();
        ctx.filter = `blur(${8 * colors.glow_intensity}px)`;
        ctx.globalAlpha = colors.glow_intensity * 0.5;

        for (let i = 0; i < bar_count; i++) {
          const value = Math.max(min_height, smoothedValuesRef.current[i]);
          const barHeight = value * totalHeight;
          const x = i * barTotalWidth + spacing / 2;
          const y = mirror ? h / 2 - barHeight : totalHeight - barHeight;

          ctx.fillStyle = colors.glow_color;
          roundRect(ctx, x, y, barWidth, barHeight, bar_radius);
          ctx.fill();

          if (mirror) {
            roundRect(ctx, x, h / 2, barWidth, barHeight, bar_radius);
            ctx.fill();
          }
        }

        ctx.restore();
      }

      // Draw bars
      ctx.fillStyle = gradient;

      for (let i = 0; i < bar_count; i++) {
        const value = Math.max(min_height, smoothedValuesRef.current[i]);
        const barHeight = value * totalHeight;
        const x = i * barTotalWidth + spacing / 2;
        const y = mirror ? h / 2 - barHeight : totalHeight - barHeight;

        ctx.beginPath();
        roundRect(ctx, x, y, barWidth, barHeight, bar_radius);
        ctx.fill();

        // Mirror
        if (mirror) {
          ctx.beginPath();
          roundRect(ctx, x, h / 2, barWidth, barHeight, bar_radius);
          ctx.fill();
        }

        // Draw peak indicators
        const peakValue = peaksRef.current[i];
        if (peakValue > min_height) {
          const peakY = mirror ? h / 2 - peakValue * totalHeight : totalHeight - peakValue * totalHeight;
          ctx.fillStyle = colors.accent;
          ctx.fillRect(x, peakY - 2, barWidth, 2);

          if (mirror) {
            ctx.fillRect(x, h / 2 + peakValue * totalHeight, barWidth, 2);
          }
        }
      }

      // Draw center line for mirror mode
      if (mirror) {
        ctx.strokeStyle = colors.secondary;
        ctx.lineWidth = 1;
        ctx.globalAlpha = 0.3;
        ctx.beginPath();
        ctx.moveTo(0, h / 2);
        ctx.lineTo(w, h / 2);
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
    },
    [config, barsConfig, audioData, reactivityMult]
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

// Helper to draw rounded rectangles
function roundRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  width: number,
  height: number,
  radius: number
): void {
  if (radius <= 0) {
    ctx.rect(x, y, width, height);
    return;
  }

  const r = Math.min(radius, width / 2, height / 2);
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + width - r, y);
  ctx.arcTo(x + width, y, x + width, y + r, r);
  ctx.lineTo(x + width, y + height - r);
  ctx.arcTo(x + width, y + height, x + width - r, y + height, r);
  ctx.lineTo(x + r, y + height);
  ctx.arcTo(x, y + height, x, y + height - r, r);
  ctx.lineTo(x, y + r);
  ctx.arcTo(x, y, x + r, y, r);
}
