import React, { useCallback, useEffect, useRef } from 'react'
import type { AudioAnalysisData, NeuralConfig, VisualizerConfig } from '../../types/audioVisualizer'
import { VisualizerCanvas, hexToRgb, lerpColor } from './VisualizerCanvas'
/**
 * NeuralVisualizer - AI-Themed Node Network
 *
 * Renders a network of connected nodes that pulse with audio.
 */



interface NeuralVisualizerProps {
  config: VisualizerConfig;
  audioData: AudioAnalysisData | null;
  width?: number;
  height?: number;
  className?: string;
  style?: React.CSSProperties;
}

interface Node {
  x: number;
  y: number;
  vx: number;
  vy: number;
  connections: number[];
  pulsePhase: number;
  size: number;
}

interface FlowParticle {
  fromNode: number;
  toNode: number;
  progress: number;
  speed: number;
}

const DEFAULT_NEURAL: NeuralConfig = {
  node_count: 20,
  min_connections: 2,
  max_connections: 5,
  node_size: 8,
  pulse_nodes: true,
  pulse_connections: true,
  flow_particles: true,
  layout: 'force',
};

const REACTIVITY_MULTS: Record<string, number> = {
  subtle: 0.5,
  normal: 1.0,
  intense: 1.8,
  chaotic: 3.0,
};

export const NeuralVisualizer: React.FC<NeuralVisualizerProps> = ({
  config,
  audioData,
  width,
  height,
  className,
  style,
}) => {
  const neuralConfig = { ...DEFAULT_NEURAL, ...config.neural };
  const nodesRef = useRef<Node[]>([]);
  const particlesRef = useRef<FlowParticle[]>([]);
  const initializedRef = useRef<{ w: number; h: number } | null>(null);
  const timeRef = useRef<number>(0);
  const smoothedRmsRef = useRef<number>(0);

  const canvasWidth = width ?? config.width;
  const canvasHeight = height ?? config.height;
  const reactivityMult = REACTIVITY_MULTS[config.reactivity] ?? 1.0;

  // Initialize nodes when dimensions change
  const initializeNodes = useCallback((w: number, h: number) => {
    const { node_count, min_connections, max_connections, layout } = neuralConfig;

    const nodes: Node[] = [];
    const padding = 50;

    for (let i = 0; i < node_count; i++) {
      let x: number, y: number;

      switch (layout) {
        case 'circular': {
          const angle = (i / node_count) * Math.PI * 2;
          const radius = Math.min(w, h) * 0.35;
          x = w / 2 + Math.cos(angle) * radius;
          y = h / 2 + Math.sin(angle) * radius;
          break;
        }
        case 'grid': {
          const cols = Math.ceil(Math.sqrt(node_count));
          const cellW = (w - padding * 2) / cols;
          const cellH = (h - padding * 2) / Math.ceil(node_count / cols);
          x = padding + (i % cols) * cellW + cellW / 2;
          y = padding + Math.floor(i / cols) * cellH + cellH / 2;
          break;
        }
        case 'force':
        default:
          x = padding + Math.random() * (w - padding * 2);
          y = padding + Math.random() * (h - padding * 2);
      }

      nodes.push({
        x,
        y,
        vx: (Math.random() - 0.5) * 0.5,
        vy: (Math.random() - 0.5) * 0.5,
        connections: [],
        pulsePhase: Math.random() * Math.PI * 2,
        size: 0.8 + Math.random() * 0.4,
      });
    }

    // Create connections
    for (let i = 0; i < node_count; i++) {
      const numConnections = min_connections + Math.floor(Math.random() * (max_connections - min_connections + 1));

      // Find nearest nodes
      const distances: { index: number; dist: number }[] = [];
      for (let j = 0; j < node_count; j++) {
        if (j !== i && !nodes[i].connections.includes(j)) {
          const dx = nodes[j].x - nodes[i].x;
          const dy = nodes[j].y - nodes[i].y;
          distances.push({ index: j, dist: Math.sqrt(dx * dx + dy * dy) });
        }
      }

      distances.sort((a, b) => a.dist - b.dist);

      const toAdd = Math.min(numConnections - nodes[i].connections.length, distances.length);
      for (let k = 0; k < toAdd; k++) {
        const targetIndex = distances[k].index;
        if (!nodes[i].connections.includes(targetIndex)) {
          nodes[i].connections.push(targetIndex);
        }
        if (!nodes[targetIndex].connections.includes(i)) {
          nodes[targetIndex].connections.push(i);
        }
      }
    }

    nodesRef.current = nodes;
    particlesRef.current = [];
    initializedRef.current = { w, h };
  }, [neuralConfig]);

  const handleRender = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number, deltaTime: number) => {
      const { colors } = config;
      const { node_size, pulse_nodes, pulse_connections, flow_particles, layout } = neuralConfig;

      // Initialize or reinitialize nodes
      if (!initializedRef.current || initializedRef.current.w !== w || initializedRef.current.h !== h) {
        initializeNodes(w, h);
      }

      timeRef.current += deltaTime;
      const t = timeRef.current;
      const nodes = nodesRef.current;
      const particles = particlesRef.current;

      // Smooth audio values
      const targetRms = audioData?.rms ?? 0;
      smoothedRmsRef.current += (targetRms * reactivityMult - smoothedRmsRef.current) * 0.15;
      const rms = smoothedRmsRef.current;

      // Update node positions (force-directed)
      if (layout === 'force') {
        const padding = 50;
        for (let i = 0; i < nodes.length; i++) {
          const node = nodes[i];

          // Apply velocity with audio influence
          node.x += node.vx * (1 + rms * 2);
          node.y += node.vy * (1 + rms * 2);

          // Boundary bounce
          if (node.x < padding || node.x > w - padding) {
            node.vx *= -0.8;
            node.x = Math.max(padding, Math.min(w - padding, node.x));
          }
          if (node.y < padding || node.y > h - padding) {
            node.vy *= -0.8;
            node.y = Math.max(padding, Math.min(h - padding, node.y));
          }

          // Small random movement
          node.vx += (Math.random() - 0.5) * 0.1;
          node.vy += (Math.random() - 0.5) * 0.1;

          // Damping
          node.vx *= 0.98;
          node.vy *= 0.98;
        }
      }

      // Spawn flow particles on beat
      if (flow_particles && audioData?.beatDetected) {
        const spawnCount = 3 + Math.floor(rms * 5);
        for (let i = 0; i < spawnCount; i++) {
          const fromNode = Math.floor(Math.random() * nodes.length);
          if (nodes[fromNode].connections.length > 0) {
            const toNode = nodes[fromNode].connections[
              Math.floor(Math.random() * nodes[fromNode].connections.length)
            ];
            particles.push({
              fromNode,
              toNode,
              progress: 0,
              speed: 0.5 + Math.random() * 0.5,
            });
          }
        }
      }

      // Draw connections
      for (let i = 0; i < nodes.length; i++) {
        const node = nodes[i];
        for (const connIndex of node.connections) {
          if (connIndex > i) continue; // Draw each connection once

          const target = nodes[connIndex];
          const dx = target.x - node.x;
          const dy = target.y - node.y;
          const dist = Math.sqrt(dx * dx + dy * dy);

          // Connection opacity based on distance
          let opacity = Math.max(0.1, 1 - dist / 300);

          // Pulse connections
          if (pulse_connections) {
            const pulse = Math.sin(t * 3 + node.pulsePhase) * 0.5 + 0.5;
            opacity *= (0.5 + pulse * 0.5) * (1 + rms);
          }

          ctx.strokeStyle = colors.secondary;
          ctx.globalAlpha = opacity;
          ctx.lineWidth = 1 + rms;
          ctx.beginPath();
          ctx.moveTo(node.x, node.y);
          ctx.lineTo(target.x, target.y);
          ctx.stroke();
        }
      }
      ctx.globalAlpha = 1;

      // Update and draw flow particles
      for (let i = particles.length - 1; i >= 0; i--) {
        const particle = particles[i];
        particle.progress += deltaTime * particle.speed * (1 + rms);

        if (particle.progress >= 1) {
          particles.splice(i, 1);
          continue;
        }

        const from = nodes[particle.fromNode];
        const to = nodes[particle.toNode];
        const x = from.x + (to.x - from.x) * particle.progress;
        const y = from.y + (to.y - from.y) * particle.progress;

        const rgb = hexToRgb(colors.accent);
        if (rgb) {
          ctx.fillStyle = `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${1 - particle.progress * 0.5})`;
          ctx.beginPath();
          ctx.arc(x, y, 3 + rms * 3, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Draw glow layer for nodes
      if (colors.glow_intensity > 0) {
        ctx.save();
        ctx.filter = `blur(${8 * colors.glow_intensity}px)`;
        ctx.globalAlpha = colors.glow_intensity * 0.5;

        for (const node of nodes) {
          const size = node_size * node.size * (1 + rms * 0.5);
          ctx.fillStyle = colors.glow_color;
          ctx.beginPath();
          ctx.arc(node.x, node.y, size * 2, 0, Math.PI * 2);
          ctx.fill();
        }

        ctx.restore();
      }

      // Draw nodes
      for (const node of nodes) {
        let size = node_size * node.size;

        // Pulse nodes
        if (pulse_nodes) {
          const pulse = Math.sin(t * 4 + node.pulsePhase) * 0.5 + 0.5;
          size *= (1 + pulse * 0.3 + rms * 0.5);
        }

        // Gradient fill
        const gradient = ctx.createRadialGradient(
          node.x, node.y, 0,
          node.x, node.y, size
        );
        gradient.addColorStop(0, colors.primary);
        gradient.addColorStop(0.7, colors.secondary);
        gradient.addColorStop(1, colors.accent);

        ctx.fillStyle = gradient;
        ctx.beginPath();
        ctx.arc(node.x, node.y, size, 0, Math.PI * 2);
        ctx.fill();

        // Inner highlight
        ctx.fillStyle = 'rgba(255, 255, 255, 0.3)';
        ctx.beginPath();
        ctx.arc(node.x - size * 0.2, node.y - size * 0.2, size * 0.3, 0, Math.PI * 2);
        ctx.fill();
      }
    },
    [config, neuralConfig, audioData, reactivityMult, initializeNodes]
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
