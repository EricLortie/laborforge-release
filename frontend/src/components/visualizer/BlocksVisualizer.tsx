import React, { useCallback, useRef } from 'react'
import type { AudioAnalysisData, BlocksConfig, VisualizerConfig } from '../../types/audioVisualizer'
import { VisualizerCanvas, getGradientColor, hexToRgb, lerpColor } from './VisualizerCanvas'
/**
 * BlocksVisualizer - Grid of Reactive Blocks
 *
 * Renders a grid of blocks that light up based on audio.
 */



interface BlocksVisualizerProps {
  config: VisualizerConfig;
  audioData: AudioAnalysisData | null;
  width?: number;
  height?: number;
  className?: string;
  style?: React.CSSProperties;
}

const DEFAULT_BLOCKS: BlocksConfig = {
  grid_cols: 16,
  grid_rows: 8,
  gap: 2,
  block_radius: 2,
  mode: 'frequency',
  wave_effect: true,
};

const REACTIVITY_MULTS: Record<string, number> = {
  subtle: 0.5,
  normal: 1.0,
  intense: 1.8,
  chaotic: 3.0,
};

export const BlocksVisualizer: React.FC<BlocksVisualizerProps> = ({
  config,
  audioData,
  width,
  height,
  className,
  style,
}) => {
  const blocksConfig = { ...DEFAULT_BLOCKS, ...config.blocks };
  const smoothedValuesRef = useRef<number[][]>([]);
  const wavePhaseRef = useRef<number>(0);

  const canvasWidth = width ?? config.width;
  const canvasHeight = height ?? config.height;
  const reactivityMult = REACTIVITY_MULTS[config.reactivity] ?? 1.0;

  const handleRender = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number, deltaTime: number) => {
      const { colors } = config;
      const { grid_cols, grid_rows, gap, block_radius, mode, wave_effect } = blocksConfig;

      // Calculate block dimensions
      const blockWidth = (w - gap * (grid_cols + 1)) / grid_cols;
      const blockHeight = (h - gap * (grid_rows + 1)) / grid_rows;

      // Initialize smoothed values grid
      if (
        smoothedValuesRef.current.length !== grid_rows ||
        (smoothedValuesRef.current[0] && smoothedValuesRef.current[0].length !== grid_cols)
      ) {
        smoothedValuesRef.current = Array(grid_rows)
          .fill(null)
          .map(() => new Array(grid_cols).fill(0));
      }

      // Update wave phase
      wavePhaseRef.current += deltaTime * 2;

      // Calculate target values based on mode
      const targetValues: number[][] = Array(grid_rows)
        .fill(null)
        .map(() => new Array(grid_cols).fill(0));

      const rms = (audioData?.rms ?? 0) * reactivityMult;
      const bass = (audioData?.bass ?? 0) * reactivityMult;
      const mid = (audioData?.mid ?? 0) * reactivityMult;
      const treble = (audioData?.treble ?? 0) * reactivityMult;

      switch (mode) {
        case 'frequency': {
          // Map frequency data to columns
          if (audioData && audioData.frequencyData.length > 0) {
            for (let col = 0; col < grid_cols; col++) {
              const startBin = Math.floor((col / grid_cols) * audioData.frequencyData.length);
              const endBin = Math.floor(((col + 1) / grid_cols) * audioData.frequencyData.length);

              let sum = 0;
              for (let j = startBin; j < endBin; j++) {
                sum += audioData.frequencyData[j];
              }
              const avg = (sum / Math.max(1, endBin - startBin)) / 255;

              // Fill column from bottom based on value
              const filledRows = Math.ceil(avg * reactivityMult * grid_rows);
              for (let row = 0; row < grid_rows; row++) {
                const rowFromBottom = grid_rows - 1 - row;
                targetValues[row][col] = rowFromBottom < filledRows ? 1 : 0;
              }
            }
          }
          break;
        }

        case 'amplitude': {
          // Ripple effect from center based on amplitude
          const centerCol = grid_cols / 2;
          const centerRow = grid_rows / 2;
          const maxDist = Math.sqrt(centerCol * centerCol + centerRow * centerRow);

          for (let row = 0; row < grid_rows; row++) {
            for (let col = 0; col < grid_cols; col++) {
              const dx = col - centerCol;
              const dy = row - centerRow;
              const dist = Math.sqrt(dx * dx + dy * dy);
              const normalizedDist = dist / maxDist;

              // Ripple wave
              const wave = Math.sin(normalizedDist * 4 - wavePhaseRef.current * 3) * 0.5 + 0.5;
              targetValues[row][col] = wave * rms * 2;
            }
          }
          break;
        }

        case 'random': {
          // Random blocks light up based on overall volume
          for (let row = 0; row < grid_rows; row++) {
            for (let col = 0; col < grid_cols; col++) {
              if (Math.random() < rms * 0.5) {
                targetValues[row][col] = 0.5 + Math.random() * 0.5;
              }
            }
          }
          break;
        }
      }

      // Apply wave effect overlay
      if (wave_effect && mode !== 'amplitude') {
        for (let row = 0; row < grid_rows; row++) {
          for (let col = 0; col < grid_cols; col++) {
            const wave = Math.sin(col * 0.3 + row * 0.2 - wavePhaseRef.current) * 0.5 + 0.5;
            targetValues[row][col] = Math.min(1, targetValues[row][col] + wave * bass * 0.3);
          }
        }
      }

      // Smooth transitions
      for (let row = 0; row < grid_rows; row++) {
        for (let col = 0; col < grid_cols; col++) {
          const target = targetValues[row][col];
          const current = smoothedValuesRef.current[row][col];
          // Faster attack, slower decay
          const smoothing = target > current ? 0.3 : 0.9;
          smoothedValuesRef.current[row][col] = current * smoothing + target * (1 - smoothing);
        }
      }

      // Draw glow layer
      if (colors.glow_intensity > 0) {
        ctx.save();
        ctx.filter = `blur(${6 * colors.glow_intensity}px)`;
        ctx.globalAlpha = colors.glow_intensity * 0.4;

        for (let row = 0; row < grid_rows; row++) {
          for (let col = 0; col < grid_cols; col++) {
            const value = smoothedValuesRef.current[row][col];
            if (value < 0.1) continue;

            const x = gap + col * (blockWidth + gap);
            const y = gap + row * (blockHeight + gap);

            ctx.fillStyle = colors.glow_color;
            roundRect(ctx, x, y, blockWidth, blockHeight, block_radius);
            ctx.fill();
          }
        }

        ctx.restore();
      }

      // Draw blocks
      for (let row = 0; row < grid_rows; row++) {
        for (let col = 0; col < grid_cols; col++) {
          const value = smoothedValuesRef.current[row][col];
          const x = gap + col * (blockWidth + gap);
          const y = gap + row * (blockHeight + gap);

          // Color based on value and position
          let color: string;
          if (value < 0.1) {
            // Dim block
            const rgb = hexToRgb(colors.primary);
            color = rgb ? `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, 0.1)` : colors.primary;
          } else {
            // Active block - color based on row
            const rowProgress = row / grid_rows;
            color = getGradientColor(
              1 - rowProgress,
              colors.gradient_stops || [colors.primary, colors.secondary, colors.accent]
            );
          }

          ctx.fillStyle = color;
          ctx.globalAlpha = Math.max(0.1, value);

          ctx.beginPath();
          roundRect(ctx, x, y, blockWidth, blockHeight, block_radius);
          ctx.fill();
        }
      }

      ctx.globalAlpha = 1;

      // Beat flash - highlight all active blocks
      if (audioData?.beatDetected) {
        ctx.fillStyle = colors.accent;
        ctx.globalAlpha = 0.3;

        for (let row = 0; row < grid_rows; row++) {
          for (let col = 0; col < grid_cols; col++) {
            if (smoothedValuesRef.current[row][col] > 0.3) {
              const x = gap + col * (blockWidth + gap);
              const y = gap + row * (blockHeight + gap);

              ctx.beginPath();
              roundRect(ctx, x, y, blockWidth, blockHeight, block_radius);
              ctx.fill();
            }
          }
        }

        ctx.globalAlpha = 1;
      }
    },
    [config, blocksConfig, audioData, reactivityMult]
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
