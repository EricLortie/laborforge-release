import React, { useCallback, useRef } from 'react'
import type { AudioAnalysisData, ParticlesConfig, VisualizerConfig } from '../../types/audioVisualizer'
import { VisualizerCanvas, getGradientColor, hexToRgb } from './VisualizerCanvas'
/**
 * ParticlesVisualizer - Reactive Particle System
 *
 * Renders particles that spawn and move based on audio.
 */



interface ParticlesVisualizerProps {
  config: VisualizerConfig;
  audioData: AudioAnalysisData | null;
  width?: number;
  height?: number;
  className?: string;
  style?: React.CSSProperties;
}

interface Particle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  size: number;
  life: number;
  maxLife: number;
  color: string;
  trail: { x: number; y: number }[];
}

const DEFAULT_PARTICLES: ParticlesConfig = {
  particle_count: 100,
  min_size: 2,
  max_size: 8,
  speed_factor: 1,
  spawn_rate: 0.5,
  gravity: 0,
  trail_length: 5,
  connection_distance: 100,
};

const REACTIVITY_MULTS: Record<string, number> = {
  subtle: 0.5,
  normal: 1.0,
  intense: 1.8,
  chaotic: 3.0,
};

export const ParticlesVisualizer: React.FC<ParticlesVisualizerProps> = ({
  config,
  audioData,
  width,
  height,
  className,
  style,
}) => {
  const particlesConfig = { ...DEFAULT_PARTICLES, ...config.particles };
  const particlesRef = useRef<Particle[]>([]);
  const smoothedRmsRef = useRef<number>(0);
  const smoothedBassRef = useRef<number>(0);

  const canvasWidth = width ?? config.width;
  const canvasHeight = height ?? config.height;
  const reactivityMult = REACTIVITY_MULTS[config.reactivity] ?? 1.0;

  const spawnParticle = useCallback((w: number, h: number, bass: number): Particle => {
    const { min_size, max_size, speed_factor, trail_length } = particlesConfig;
    const { colors } = config;

    // Spawn from edges or center based on bass
    let x: number, y: number;
    if (bass > 0.5 && Math.random() > 0.5) {
      // Spawn from center
      x = w / 2 + (Math.random() - 0.5) * 50;
      y = h / 2 + (Math.random() - 0.5) * 50;
    } else {
      // Spawn from edges
      const edge = Math.floor(Math.random() * 4);
      switch (edge) {
        case 0: x = Math.random() * w; y = 0; break;
        case 1: x = w; y = Math.random() * h; break;
        case 2: x = Math.random() * w; y = h; break;
        default: x = 0; y = Math.random() * h;
      }
    }

    const angle = Math.random() * Math.PI * 2;
    const speed = (1 + Math.random() * 2) * speed_factor;

    const colorOptions = colors.gradient_stops || [colors.primary, colors.secondary, colors.accent];
    const color = colorOptions[Math.floor(Math.random() * colorOptions.length)];

    return {
      x,
      y,
      vx: Math.cos(angle) * speed,
      vy: Math.sin(angle) * speed,
      size: min_size + Math.random() * (max_size - min_size),
      life: 1,
      maxLife: 3 + Math.random() * 3,
      color,
      trail: [],
    };
  }, [particlesConfig, config.colors]);

  const handleRender = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number, deltaTime: number) => {
      const { colors } = config;
      const { particle_count, speed_factor, spawn_rate, gravity, trail_length, connection_distance } = particlesConfig;

      const particles = particlesRef.current;

      // Smooth audio values
      const targetRms = audioData?.rms ?? 0;
      const targetBass = audioData?.bass ?? 0;
      smoothedRmsRef.current += (targetRms * reactivityMult - smoothedRmsRef.current) * 0.15;
      smoothedBassRef.current += (targetBass * reactivityMult - smoothedBassRef.current) * 0.1;

      const rms = smoothedRmsRef.current;
      const bass = smoothedBassRef.current;

      // Spawn new particles
      const spawnThreshold = 1 - spawn_rate;
      const spawnBoost = audioData?.beatDetected ? 5 : 1;
      const spawnCount = Math.floor((rms + 0.1) * spawnBoost * 3);

      for (let i = 0; i < spawnCount; i++) {
        if (particles.length < particle_count && Math.random() > spawnThreshold) {
          particles.push(spawnParticle(w, h, bass));
        }
      }

      // Update particles
      for (let i = particles.length - 1; i >= 0; i--) {
        const p = particles[i];

        // Store trail position
        if (trail_length > 0) {
          p.trail.unshift({ x: p.x, y: p.y });
          if (p.trail.length > trail_length) {
            p.trail.pop();
          }
        }

        // Apply velocity with audio influence
        const speedMult = 1 + rms * 2;
        p.x += p.vx * deltaTime * 60 * speedMult;
        p.y += p.vy * deltaTime * 60 * speedMult;

        // Apply gravity
        p.vy += gravity * deltaTime * 60;

        // Audio-reactive forces
        if (bass > 0.5) {
          // Push away from center on bass
          const dx = p.x - w / 2;
          const dy = p.y - h / 2;
          const dist = Math.sqrt(dx * dx + dy * dy) || 1;
          p.vx += (dx / dist) * bass * 0.5;
          p.vy += (dy / dist) * bass * 0.5;
        }

        // Decrease life
        p.life -= deltaTime / p.maxLife;

        // Remove dead or out-of-bounds particles
        if (p.life <= 0 || p.x < -50 || p.x > w + 50 || p.y < -50 || p.y > h + 50) {
          particles.splice(i, 1);
        }
      }

      // Draw connections
      if (connection_distance > 0) {
        ctx.strokeStyle = colors.secondary;
        ctx.lineWidth = 0.5;

        for (let i = 0; i < particles.length; i++) {
          for (let j = i + 1; j < particles.length; j++) {
            const dx = particles[j].x - particles[i].x;
            const dy = particles[j].y - particles[i].y;
            const dist = Math.sqrt(dx * dx + dy * dy);

            if (dist < connection_distance) {
              const opacity = (1 - dist / connection_distance) * Math.min(particles[i].life, particles[j].life) * 0.5;
              ctx.globalAlpha = opacity;
              ctx.beginPath();
              ctx.moveTo(particles[i].x, particles[i].y);
              ctx.lineTo(particles[j].x, particles[j].y);
              ctx.stroke();
            }
          }
        }
        ctx.globalAlpha = 1;
      }

      // Draw glow layer
      if (colors.glow_intensity > 0) {
        ctx.save();
        ctx.filter = `blur(${6 * colors.glow_intensity}px)`;
        ctx.globalAlpha = colors.glow_intensity * 0.4;

        for (const p of particles) {
          const rgb = hexToRgb(colors.glow_color);
          if (rgb) {
            ctx.fillStyle = `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${p.life})`;
            ctx.beginPath();
            ctx.arc(p.x, p.y, p.size * 2, 0, Math.PI * 2);
            ctx.fill();
          }
        }

        ctx.restore();
      }

      // Draw trails
      if (trail_length > 0) {
        for (const p of particles) {
          const rgb = hexToRgb(p.color);
          if (!rgb || p.trail.length < 2) continue;

          ctx.beginPath();
          ctx.moveTo(p.x, p.y);

          for (let i = 0; i < p.trail.length; i++) {
            const point = p.trail[i];
            ctx.lineTo(point.x, point.y);
          }

          const gradient = ctx.createLinearGradient(
            p.x, p.y,
            p.trail[p.trail.length - 1].x, p.trail[p.trail.length - 1].y
          );
          gradient.addColorStop(0, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${p.life * 0.8})`);
          gradient.addColorStop(1, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, 0)`);

          ctx.strokeStyle = gradient;
          ctx.lineWidth = p.size * 0.8;
          ctx.lineCap = 'round';
          ctx.stroke();
        }
      }

      // Draw particles
      for (const p of particles) {
        const rgb = hexToRgb(p.color);
        if (!rgb) continue;

        const gradient = ctx.createRadialGradient(
          p.x, p.y, 0,
          p.x, p.y, p.size
        );
        gradient.addColorStop(0, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${p.life})`);
        gradient.addColorStop(0.5, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${p.life * 0.5})`);
        gradient.addColorStop(1, `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, 0)`);

        ctx.fillStyle = gradient;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.size, 0, Math.PI * 2);
        ctx.fill();
      }

      // Beat flash
      if (audioData?.beatDetected) {
        ctx.fillStyle = colors.accent;
        ctx.globalAlpha = 0.05;
        ctx.fillRect(0, 0, w, h);
        ctx.globalAlpha = 1;
      }
    },
    [config, particlesConfig, audioData, reactivityMult, spawnParticle]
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
