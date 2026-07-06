import React, { useCallback, useRef } from 'react'
import type { AudioAnalysisData, RadialConfig, VisualizerConfig } from '../../types/audioVisualizer'
import { VisualizerCanvas, getGradientColor, hexToRgb } from './VisualizerCanvas'
/**
 * RadialVisualizer - Circular/Radial Bars
 *
 * Renders frequency data as bars radiating from center.
 */



interface RadialVisualizerProps {
  config: VisualizerConfig;
  audioData: AudioAnalysisData | null;
  width?: number;
  height?: number;
  className?: string;
  style?: React.CSSProperties;
}

const DEFAULT_RADIAL: RadialConfig = {
  bar_count: 64,
  inner_radius: 0.3,
  outer_radius: 0.9,
  rotation_speed: 0.5,
  mirror: true,
  glow: true,
};

const REACTIVITY_MULTS: Record<string, number> = {
  subtle: 0.5,
  normal: 1.0,
  intense: 1.8,
  chaotic: 3.0,
};

export const RadialVisualizer: React.FC<RadialVisualizerProps> = ({
  config,
  audioData,
  width,
  height,
  className,
  style,
}) => {
  const radialConfig = { ...DEFAULT_RADIAL, ...config.radial };
  const rotationRef = useRef<number>(0);
  const smoothedValuesRef = useRef<number[]>([]);

  const canvasWidth = width ?? config.width;
  const canvasHeight = height ?? config.height;
  const reactivityMult = REACTIVITY_MULTS[config.reactivity] ?? 1.0;

  const handleRender = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number, deltaTime: number) => {
      const { colors } = config;
      const { bar_count, inner_radius, outer_radius, rotation_speed, mirror, glow } = radialConfig;

      const centerX = w / 2;
      const centerY = h / 2;
      const maxRadius = Math.min(w, h) / 2;
      const innerR = maxRadius * inner_radius;
      const outerR = maxRadius * outer_radius;

      // Update rotation
      rotationRef.current += rotation_speed * deltaTime;

      // Initialize smoothed values
      if (smoothedValuesRef.current.length !== bar_count) {
        smoothedValuesRef.current = new Array(bar_count).fill(0);
      }

      // Get frequency data
      let values: number[] = new Array(bar_count).fill(0);
      if (audioData && audioData.frequencyData.length > 0) {
        const binCount = audioData.frequencyData.length;

        for (let i = 0; i < bar_count; i++) {
          const startBin = Math.floor((i / bar_count) * binCount);
          const endBin = Math.floor(((i + 1) / bar_count) * binCount);

          let sum = 0;
          for (let j = startBin; j < endBin; j++) {
            sum += audioData.frequencyData[j];
          }

          const avg = sum / Math.max(1, endBin - startBin);
          values[i] = (avg / 255) * reactivityMult;
        }
      }

      // Apply smoothing
      for (let i = 0; i < bar_count; i++) {
        smoothedValuesRef.current[i] =
          smoothedValuesRef.current[i] * 0.7 + values[i] * 0.3;
      }

      const angleStep = (Math.PI * 2) / bar_count;
      const barWidth = angleStep * 0.7;

      // Draw glow layer
      if (glow && colors.glow_intensity > 0) {
        ctx.save();
        ctx.filter = `blur(${10 * colors.glow_intensity}px)`;
        ctx.globalAlpha = colors.glow_intensity * 0.5;

        for (let i = 0; i < bar_count; i++) {
          const value = Math.max(0.02, smoothedValuesRef.current[i]);
          const barLength = value * (outerR - innerR);
          const angle = i * angleStep + rotationRef.current;

          const x1 = centerX + Math.cos(angle) * innerR;
          const y1 = centerY + Math.sin(angle) * innerR;
          const x2 = centerX + Math.cos(angle) * (innerR + barLength);
          const y2 = centerY + Math.sin(angle) * (innerR + barLength);

          ctx.strokeStyle = colors.glow_color;
          ctx.lineWidth = barWidth * innerR * 2;
          ctx.lineCap = 'round';
          ctx.beginPath();
          ctx.moveTo(x1, y1);
          ctx.lineTo(x2, y2);
          ctx.stroke();
        }

        ctx.restore();
      }

      // Draw bars
      for (let i = 0; i < bar_count; i++) {
        const value = Math.max(0.02, smoothedValuesRef.current[i]);
        const barLength = value * (outerR - innerR);
        const angle = i * angleStep + rotationRef.current;

        // Color based on value
        const color = colors.gradient_stops
          ? getGradientColor(value, colors.gradient_stops)
          : getGradientColor(value, [colors.primary, colors.secondary, colors.accent]);

        const x1 = centerX + Math.cos(angle) * innerR;
        const y1 = centerY + Math.sin(angle) * innerR;
        const x2 = centerX + Math.cos(angle) * (innerR + barLength);
        const y2 = centerY + Math.sin(angle) * (innerR + barLength);

        ctx.strokeStyle = color;
        ctx.lineWidth = barWidth * innerR;
        ctx.lineCap = 'round';
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();

        // Mirror (inward bars)
        if (mirror) {
          const mirrorLength = value * innerR * 0.5;
          const mx1 = centerX + Math.cos(angle) * innerR;
          const my1 = centerY + Math.sin(angle) * innerR;
          const mx2 = centerX + Math.cos(angle) * (innerR - mirrorLength);
          const my2 = centerY + Math.sin(angle) * (innerR - mirrorLength);

          ctx.globalAlpha = 0.6;
          ctx.beginPath();
          ctx.moveTo(mx1, my1);
          ctx.lineTo(mx2, my2);
          ctx.stroke();
          ctx.globalAlpha = 1;
        }
      }

      // Draw center circle
      const rgb = hexToRgb(colors.primary);
      if (rgb) {
        const gradient = ctx.createRadialGradient(
          centerX, centerY, 0,
          centerX, centerY, innerR * 0.8
        );
        gradient.addColorStop(0, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, 0.3)`);
        gradient.addColorStop(1, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, 0)`);

        ctx.fillStyle = gradient;
        ctx.beginPath();
        ctx.arc(centerX, centerY, innerR * 0.8, 0, Math.PI * 2);
        ctx.fill();
      }

      // Beat flash
      if (audioData?.beatDetected) {
        ctx.strokeStyle = colors.accent;
        ctx.lineWidth = 3;
        ctx.globalAlpha = 0.5;
        ctx.beginPath();
        ctx.arc(centerX, centerY, outerR, 0, Math.PI * 2);
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
    },
    [config, radialConfig, audioData, reactivityMult]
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
