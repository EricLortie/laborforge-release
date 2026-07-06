import React, {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef
} from 'react'
/**
 * VisualizerCanvas - Base Canvas Component
 *
 * Provides a canvas rendering context for all visualizers.
 * Handles resize, DPI scaling, and animation frame management.
 */



export interface VisualizerCanvasProps {
  width: number;
  height: number;
  backgroundColor?: string;
  fps?: number;
  className?: string;
  style?: React.CSSProperties;
  onRender?: (ctx: CanvasRenderingContext2D, width: number, height: number, deltaTime: number) => void;
}

export interface VisualizerCanvasRef {
  getContext: () => CanvasRenderingContext2D | null;
  getCanvas: () => HTMLCanvasElement | null;
}

export const VisualizerCanvas = forwardRef<VisualizerCanvasRef, VisualizerCanvasProps>(
  ({ width, height, backgroundColor = '#000000', fps = 60, className, style, onRender }, ref) => {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const animationFrameRef = useRef<number | null>(null);
    const lastFrameTimeRef = useRef<number>(0);
    const frameIntervalRef = useRef<number>(1000 / fps);

    useImperativeHandle(ref, () => ({
      getContext: () => canvasRef.current?.getContext('2d') ?? null,
      getCanvas: () => canvasRef.current,
    }));

    // Handle DPI scaling
    useEffect(() => {
      const canvas = canvasRef.current;
      if (!canvas) return;

      const dpr = window.devicePixelRatio || 1;
      canvas.width = width * dpr;
      canvas.height = height * dpr;
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;

      const ctx = canvas.getContext('2d');
      if (ctx) {
        ctx.scale(dpr, dpr);
      }
    }, [width, height]);

    // Animation loop
    const animate = useCallback(
      (timestamp: number) => {
        const elapsed = timestamp - lastFrameTimeRef.current;

        if (elapsed >= frameIntervalRef.current) {
          const deltaTime = elapsed / 1000;
          lastFrameTimeRef.current = timestamp - (elapsed % frameIntervalRef.current);

          const canvas = canvasRef.current;
          const ctx = canvas?.getContext('2d');

          if (ctx && canvas) {
            // Clear with background
            ctx.fillStyle = backgroundColor;
            ctx.fillRect(0, 0, width, height);

            // Call render callback
            onRender?.(ctx, width, height, deltaTime);
          }
        }

        animationFrameRef.current = requestAnimationFrame(animate);
      },
      [width, height, backgroundColor, onRender]
    );

    // Start/stop animation
    useEffect(() => {
      frameIntervalRef.current = 1000 / fps;
      lastFrameTimeRef.current = performance.now();
      animationFrameRef.current = requestAnimationFrame(animate);

      return () => {
        if (animationFrameRef.current) {
          cancelAnimationFrame(animationFrameRef.current);
        }
      };
    }, [fps, animate]);

    return (
      <canvas
        ref={canvasRef}
        className={className}
        style={{
          display: 'block',
          borderRadius: 4,
          ...style,
        }}
      />
    );
  }
);

VisualizerCanvas.displayName = 'VisualizerCanvas';

/**
 * Utility functions for visualizer rendering
 */

export function hexToRgb(hex: string): { r: number; g: number; b: number } | null {
  const result = /^#?([a-f\d]{2})([a-f\d]{2})([a-f\d]{2})$/i.exec(hex);
  return result
    ? {
        r: parseInt(result[1], 16),
        g: parseInt(result[2], 16),
        b: parseInt(result[3], 16),
      }
    : null;
}

export function rgbToHex(r: number, g: number, b: number): string {
  return '#' + [r, g, b].map((x) => x.toString(16).padStart(2, '0')).join('');
}

export function lerpColor(color1: string, color2: string, t: number): string {
  const c1 = hexToRgb(color1);
  const c2 = hexToRgb(color2);
  if (!c1 || !c2) return color1;

  const r = Math.round(c1.r + (c2.r - c1.r) * t);
  const g = Math.round(c1.g + (c2.g - c1.g) * t);
  const b = Math.round(c1.b + (c2.b - c1.b) * t);

  return rgbToHex(r, g, b);
}

export function getGradientColor(
  value: number,
  stops: string[],
  defaultColor: string = '#00ff00'
): string {
  if (!stops || stops.length === 0) return defaultColor;
  if (stops.length === 1) return stops[0];

  const clampedValue = Math.max(0, Math.min(1, value));
  const segmentCount = stops.length - 1;
  const segment = Math.floor(clampedValue * segmentCount);
  const segmentProgress = (clampedValue * segmentCount) % 1;

  const startColor = stops[Math.min(segment, stops.length - 1)];
  const endColor = stops[Math.min(segment + 1, stops.length - 1)];

  return lerpColor(startColor, endColor, segmentProgress);
}

export function drawGlow(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  radius: number,
  color: string,
  intensity: number = 0.5
): void {
  const gradient = ctx.createRadialGradient(x, y, 0, x, y, radius);
  const rgb = hexToRgb(color);
  if (!rgb) return;

  gradient.addColorStop(0, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${intensity})`);
  gradient.addColorStop(1, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, 0)`);

  ctx.fillStyle = gradient;
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.fill();
}

export function easeOutQuad(t: number): number {
  return t * (2 - t);
}

export function easeInOutCubic(t: number): number {
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}
