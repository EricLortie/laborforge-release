import React, { useCallback, useRef } from 'react'
import type { AudioAnalysisData, OrbConfig, VisualizerConfig } from '../../types/audioVisualizer'
import { VisualizerCanvas, hexToRgb, lerpColor } from './VisualizerCanvas'
/**
 * OrbVisualizer - Pulsing Energy Orb
 *
 * Renders a dynamic orb that pulses and distorts with audio.
 */



interface OrbVisualizerProps {
  config: VisualizerConfig;
  audioData: AudioAnalysisData | null;
  width?: number;
  height?: number;
  className?: string;
  style?: React.CSSProperties;
}

const DEFAULT_ORB: OrbConfig = {
  base_radius: 0.3,
  pulse_intensity: 0.3,
  distortion: 0.5,
  layers: 3,
  inner_glow: true,
  outer_rings: true,
  noise_scale: 1,
};

const REACTIVITY_MULTS: Record<string, number> = {
  subtle: 0.5,
  normal: 1.0,
  intense: 1.8,
  chaotic: 3.0,
};

// Simple noise function for organic distortion
function noise(x: number, y: number, t: number): number {
  return (
    Math.sin(x * 2.1 + t) * 0.5 +
    Math.sin(y * 1.7 + t * 1.3) * 0.5 +
    Math.sin((x + y) * 1.3 + t * 0.7) * 0.5
  ) / 1.5;
}

export const OrbVisualizer: React.FC<OrbVisualizerProps> = ({
  config,
  audioData,
  width,
  height,
  className,
  style,
}) => {
  const orbConfig = { ...DEFAULT_ORB, ...config.orb };
  const timeRef = useRef<number>(0);
  const smoothedRmsRef = useRef<number>(0);
  const smoothedBassRef = useRef<number>(0);

  const canvasWidth = width ?? config.width;
  const canvasHeight = height ?? config.height;
  const reactivityMult = REACTIVITY_MULTS[config.reactivity] ?? 1.0;

  const handleRender = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number, deltaTime: number) => {
      const { colors } = config;
      const { base_radius, pulse_intensity, distortion, layers, inner_glow, outer_rings, noise_scale } = orbConfig;

      const centerX = w / 2;
      const centerY = h / 2;
      const maxRadius = Math.min(w, h) / 2;
      const baseR = maxRadius * base_radius;

      timeRef.current += deltaTime;
      const t = timeRef.current;

      // Smooth audio values
      const targetRms = audioData?.rms ?? 0;
      const targetBass = audioData?.bass ?? 0;
      smoothedRmsRef.current += (targetRms * reactivityMult - smoothedRmsRef.current) * 0.15;
      smoothedBassRef.current += (targetBass * reactivityMult - smoothedBassRef.current) * 0.1;

      const rms = smoothedRmsRef.current;
      const bass = smoothedBassRef.current;

      // Calculate current radius with pulse
      const pulseAmount = rms * pulse_intensity * maxRadius;
      const currentRadius = baseR + pulseAmount;

      // Draw outer rings
      if (outer_rings) {
        const ringCount = 3;
        for (let i = 0; i < ringCount; i++) {
          const ringRadius = currentRadius + (i + 1) * 20 + rms * 30;
          const ringOpacity = (0.3 - i * 0.1) * (1 + bass * 0.5);

          ctx.strokeStyle = colors.secondary;
          ctx.globalAlpha = Math.max(0, ringOpacity);
          ctx.lineWidth = 2 - i * 0.5;
          ctx.beginPath();
          ctx.arc(centerX, centerY, ringRadius, 0, Math.PI * 2);
          ctx.stroke();
        }
        ctx.globalAlpha = 1;
      }

      // Draw glow layers
      if (inner_glow && colors.glow_intensity > 0) {
        const rgb = hexToRgb(colors.glow_color);
        if (rgb) {
          const glowRadius = currentRadius * 2;
          const gradient = ctx.createRadialGradient(
            centerX, centerY, currentRadius * 0.5,
            centerX, centerY, glowRadius
          );
          gradient.addColorStop(0, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${colors.glow_intensity * 0.5})`);
          gradient.addColorStop(0.5, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${colors.glow_intensity * 0.2})`);
          gradient.addColorStop(1, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, 0)`);

          ctx.fillStyle = gradient;
          ctx.beginPath();
          ctx.arc(centerX, centerY, glowRadius, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Draw orb layers (back to front)
      for (let layer = layers - 1; layer >= 0; layer--) {
        const layerScale = 1 - layer * 0.15;
        const layerRadius = currentRadius * layerScale;
        const layerOpacity = 0.3 + layer * 0.2;

        // Color interpolation
        const layerColor = layer === 0
          ? colors.primary
          : layer === layers - 1
            ? colors.accent
            : colors.secondary;

        const rgb = hexToRgb(layerColor);
        if (!rgb) continue;

        // Draw distorted orb
        ctx.fillStyle = `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${layerOpacity})`;
        ctx.beginPath();

        const points = 64;
        for (let i = 0; i <= points; i++) {
          const angle = (i / points) * Math.PI * 2;

          // Add distortion based on audio and noise
          const distortionAmount = distortion * noise_scale * (
            noise(Math.cos(angle), Math.sin(angle), t * 2 + layer) * bass +
            noise(Math.cos(angle * 2), Math.sin(angle * 2), t * 3) * rms * 0.5
          );

          const r = layerRadius * (1 + distortionAmount * 0.3);
          const x = centerX + Math.cos(angle) * r;
          const y = centerY + Math.sin(angle) * r;

          if (i === 0) {
            ctx.moveTo(x, y);
          } else {
            ctx.lineTo(x, y);
          }
        }

        ctx.closePath();
        ctx.fill();
      }

      // Draw highlight
      const highlightRgb = hexToRgb(colors.accent);
      if (highlightRgb) {
        const highlightGradient = ctx.createRadialGradient(
          centerX - currentRadius * 0.3,
          centerY - currentRadius * 0.3,
          0,
          centerX,
          centerY,
          currentRadius
        );
        highlightGradient.addColorStop(0, `rgba(255, 255, 255, 0.3)`);
        highlightGradient.addColorStop(0.5, `rgba(255, 255, 255, 0.05)`);
        highlightGradient.addColorStop(1, `rgba(255, 255, 255, 0)`);

        ctx.fillStyle = highlightGradient;
        ctx.beginPath();
        ctx.arc(centerX, centerY, currentRadius, 0, Math.PI * 2);
        ctx.fill();
      }

      // Beat flash
      if (audioData?.beatDetected) {
        ctx.fillStyle = colors.accent;
        ctx.globalAlpha = 0.2;
        ctx.beginPath();
        ctx.arc(centerX, centerY, currentRadius * 1.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
      }
    },
    [config, orbConfig, audioData, reactivityMult]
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
