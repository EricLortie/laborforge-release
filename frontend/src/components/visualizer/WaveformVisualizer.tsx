import React, { useCallback } from 'react'
import type { AudioAnalysisData, VisualizerConfig, WaveformConfig } from '../../types/audioVisualizer'
import { VisualizerCanvas, hexToRgb } from './VisualizerCanvas'
/**
 * WaveformVisualizer - Oscilloscope-style Waveform
 *
 * Renders time-domain audio data as a flowing waveform.
 */



interface WaveformVisualizerProps {
  config: VisualizerConfig;
  audioData: AudioAnalysisData | null;
  width?: number;
  height?: number;
  className?: string;
  style?: React.CSSProperties;
}

const DEFAULT_WAVEFORM: WaveformConfig = {
  line_width: 2,
  samples: 128,
  fill: true,
  fill_opacity: 0.3,
  smoothing: 0.5,
  centered: true,
};

const REACTIVITY_MULTS: Record<string, number> = {
  subtle: 0.5,
  normal: 1.0,
  intense: 1.8,
  chaotic: 3.0,
};

export const WaveformVisualizer: React.FC<WaveformVisualizerProps> = ({
  config,
  audioData,
  width,
  height,
  className,
  style,
}) => {
  const waveformConfig = { ...DEFAULT_WAVEFORM, ...config.waveform };
  const canvasWidth = width ?? config.width;
  const canvasHeight = height ?? config.height;
  const reactivityMult = REACTIVITY_MULTS[config.reactivity] ?? 1.0;

  const handleRender = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number, deltaTime: number) => {
      const { colors } = config;
      const { line_width, samples, fill, fill_opacity, smoothing, centered } = waveformConfig;

      const centerY = h / 2;

      // Get time domain data
      let data: number[] = [];
      if (audioData && audioData.timeDomainData.length > 0) {
        const rawData = audioData.timeDomainData;
        const step = Math.floor(rawData.length / samples);

        for (let i = 0; i < samples; i++) {
          const idx = i * step;
          // Normalize to -1 to 1
          const normalized = (rawData[idx] - 128) / 128;
          data.push(normalized * reactivityMult);
        }
      } else {
        // Silent - flat line
        data = new Array(samples).fill(0);
      }

      // Apply simple smoothing between points
      if (smoothing > 0) {
        const smoothed: number[] = [...data];
        for (let i = 1; i < data.length - 1; i++) {
          smoothed[i] = data[i] * (1 - smoothing) + ((data[i - 1] + data[i + 1]) / 2) * smoothing;
        }
        data = smoothed;
      }

      const sliceWidth = w / (samples - 1);

      // Draw glow layer
      if (colors.glow_intensity > 0) {
        ctx.save();
        ctx.filter = `blur(${12 * colors.glow_intensity}px)`;
        ctx.globalAlpha = colors.glow_intensity * 0.6;
        ctx.strokeStyle = colors.glow_color;
        ctx.lineWidth = line_width * 3;
        ctx.lineCap = 'round';
        ctx.lineJoin = 'round';

        ctx.beginPath();
        for (let i = 0; i < samples; i++) {
          const x = i * sliceWidth;
          const amplitude = data[i] * (h * 0.4);
          const y = centered ? centerY + amplitude : h - (data[i] + 1) * 0.5 * h;

          if (i === 0) {
            ctx.moveTo(x, y);
          } else {
            ctx.lineTo(x, y);
          }
        }
        ctx.stroke();
        ctx.restore();
      }

      // Draw fill under waveform
      if (fill) {
        const gradient = ctx.createLinearGradient(0, 0, 0, h);
        const rgb = hexToRgb(colors.primary);
        if (rgb) {
          gradient.addColorStop(0, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${fill_opacity})`);
          gradient.addColorStop(0.5, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${fill_opacity * 0.5})`);
          gradient.addColorStop(1, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, 0)`);
        }

        ctx.fillStyle = gradient;
        ctx.beginPath();
        ctx.moveTo(0, centerY);

        for (let i = 0; i < samples; i++) {
          const x = i * sliceWidth;
          const amplitude = data[i] * (h * 0.4);
          const y = centered ? centerY + amplitude : h - (data[i] + 1) * 0.5 * h;
          ctx.lineTo(x, y);
        }

        ctx.lineTo(w, centerY);
        ctx.closePath();
        ctx.fill();

        // Mirror fill for centered mode
        if (centered) {
          ctx.beginPath();
          ctx.moveTo(0, centerY);

          for (let i = 0; i < samples; i++) {
            const x = i * sliceWidth;
            const amplitude = data[i] * (h * 0.4);
            const y = centerY - amplitude;
            ctx.lineTo(x, y);
          }

          ctx.lineTo(w, centerY);
          ctx.closePath();
          ctx.fill();
        }
      }

      // Draw main waveform line
      const gradient = ctx.createLinearGradient(0, 0, w, 0);
      gradient.addColorStop(0, colors.primary);
      gradient.addColorStop(0.5, colors.secondary);
      gradient.addColorStop(1, colors.accent);

      ctx.strokeStyle = gradient;
      ctx.lineWidth = line_width;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';

      ctx.beginPath();
      for (let i = 0; i < samples; i++) {
        const x = i * sliceWidth;
        const amplitude = data[i] * (h * 0.4);
        const y = centered ? centerY + amplitude : h - (data[i] + 1) * 0.5 * h;

        if (i === 0) {
          ctx.moveTo(x, y);
        } else {
          // Use quadratic curve for smoother appearance
          const prevX = (i - 1) * sliceWidth;
          const prevAmplitude = data[i - 1] * (h * 0.4);
          const prevY = centered ? centerY + prevAmplitude : h - (data[i - 1] + 1) * 0.5 * h;

          const cpX = (prevX + x) / 2;
          ctx.quadraticCurveTo(prevX, prevY, cpX, (prevY + y) / 2);
        }
      }
      ctx.stroke();

      // Draw center line
      if (centered) {
        ctx.strokeStyle = colors.secondary;
        ctx.lineWidth = 1;
        ctx.globalAlpha = 0.2;
        ctx.setLineDash([5, 5]);
        ctx.beginPath();
        ctx.moveTo(0, centerY);
        ctx.lineTo(w, centerY);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.globalAlpha = 1;
      }

      // Draw beat flash
      if (audioData?.beatDetected) {
        ctx.fillStyle = colors.accent;
        ctx.globalAlpha = 0.1;
        ctx.fillRect(0, 0, w, h);
        ctx.globalAlpha = 1;
      }
    },
    [config, waveformConfig, audioData, reactivityMult]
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
