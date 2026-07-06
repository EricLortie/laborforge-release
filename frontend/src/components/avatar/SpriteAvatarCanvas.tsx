import React, { useEffect, useRef, useState } from 'react'
import { Alert, Box, CircularProgress, Typography } from '@mui/material'
import { getAgentAvatar, type Avatar } from '../../services/avatarApi'
/**
 * Sprite Avatar Canvas Component
 * 
 * Renders sprite-based avatars with multi-layer composition using HTML5 Canvas.
 * Features:
 * - Real-time lip-sync from TTS audio
 * - Expression changes
 * - Idle animations (blinking, breathing)
 * - Lightweight (no PixiJS dependency)
 */



export interface SpriteAvatarCanvasProps {
  agentId: number;
  ecosystemId: number;
  audioElement?: HTMLAudioElement;
  width?: number;
  height?: number;
  currentExpression?: string;
  onModelLoaded?: () => void;
  onError?: (error: Error) => void;
}

interface LayerImages {
  body?: HTMLImageElement;
  face_neutral?: HTMLImageElement;
  face_happy?: HTMLImageElement;
  face_sad?: HTMLImageElement;
  face_thinking?: HTMLImageElement;
  face_excited?: HTMLImageElement;
  mouth_closed?: HTMLImageElement;
  mouth_a?: HTMLImageElement;
  mouth_e?: HTMLImageElement;
  mouth_i?: HTMLImageElement;
  mouth_o?: HTMLImageElement;
  mouth_u?: HTMLImageElement;
  eyes_open?: HTMLImageElement;
  eyes_closed?: HTMLImageElement;
  eyes_half?: HTMLImageElement;
  [key: string]: HTMLImageElement | undefined;
}

type Viseme = 'A' | 'E' | 'I' | 'O' | 'U' | 'closed';

export default function SpriteAvatarCanvas({
  agentId,
  ecosystemId,
  audioElement,
  width = 400,
  height = 600,
  currentExpression = 'neutral',
  onModelLoaded,
  onError
}: SpriteAvatarCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const animationFrameRef = useRef<number | null>(null);
  const blinkIntervalRef = useRef<NodeJS.Timeout | null>(null);
  const breathingPhaseRef = useRef<number>(0);
  
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [avatarConfig, setAvatarConfig] = useState<Avatar | null>(null);
  const [layers, setLayers] = useState<LayerImages>({});
  const [currentViseme, setCurrentViseme] = useState<Viseme>('closed');
  const [eyesOpen, setEyesOpen] = useState(true);
  const [expression, setExpression] = useState(currentExpression);

  // Load avatar configuration
  useEffect(() => {
    let mounted = true;

    const loadAvatar = async () => {
      try {
        setLoading(true);
        setError(null);
        
        const config = await getAgentAvatar(agentId, ecosystemId);
        
        if (!mounted) return;
        
        if (!config) {
          setError('No avatar configured for this agent');
          setLoading(false);
          return;
        }
        
        if (config.processing_status !== 'ready') {
          setError(`Avatar is ${config.processing_status}`);
          setLoading(false);
          return;
        }
        
        setAvatarConfig(config);
        
        // Load all layer images
        await loadLayers(config);
        
        if (mounted) {
          setLoading(false);
          onModelLoaded?.();
        }
      } catch (err) {
        if (!mounted) return;
        const errorMsg = err instanceof Error ? err.message : 'Failed to load avatar';
        setError(errorMsg);
        setLoading(false);
        onError?.(err instanceof Error ? err : new Error(errorMsg));
      }
    };

    loadAvatar();

    return () => {
      mounted = false;
    };
  }, [agentId, ecosystemId, onModelLoaded, onError]);

  // Load layer images
  const loadLayers = async (config: Avatar) => {
    const layerUrls = config.avatar_config?.layers || {};
    const loadedLayers: LayerImages = {};
    
    const loadPromises = Object.entries(layerUrls).map(async ([name, url]) => {
      try {
        const img = new Image();
        img.crossOrigin = 'anonymous';
        await new Promise((resolve, reject) => {
          img.onload = resolve;
          img.onerror = reject;
          img.src = url as string;
        });
        loadedLayers[name] = img;
      } catch (err) {
        console.warn(`Failed to load layer ${name}:`, err);
      }
    });
    
    await Promise.all(loadPromises);
    setLayers(loadedLayers);
  };

  // Setup audio analysis for lip-sync
  useEffect(() => {
    if (!audioElement || !avatarConfig) return;
    
    const lipSyncConfig = avatarConfig.avatar_config?.lip_sync;
    if (!lipSyncConfig?.enabled) return;

    try {
      // Create audio context
      const audioContext = new (window.AudioContext || (window as any).webkitAudioContext)();
      audioContextRef.current = audioContext;

      // Create analyser
      const analyser = audioContext.createAnalyser();
      analyser.fftSize = 256;
      analyserRef.current = analyser;

      // Connect audio to analyser
      const source = audioContext.createMediaElementSource(audioElement);
      source.connect(analyser);
      analyser.connect(audioContext.destination);

      // Start analysis loop
      const frequencyData = new Uint8Array(analyser.frequencyBinCount);
      
      const analyzeLipSync = () => {
        if (!analyserRef.current) return;

        analyserRef.current.getByteFrequencyData(frequencyData);
        const viseme = analyzeAudioForViseme(frequencyData);
        setCurrentViseme(viseme);
        
        animationFrameRef.current = requestAnimationFrame(analyzeLipSync);
      };

      analyzeLipSync();

    } catch (err) {
      console.error('Failed to setup audio analysis:', err);
    }

    return () => {
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
      }
      if (audioContextRef.current) {
        audioContextRef.current.close();
      }
    };
  }, [audioElement, avatarConfig]);

  // Handle expression changes
  useEffect(() => {
    setExpression(currentExpression);
  }, [currentExpression]);

  // Setup idle animations
  useEffect(() => {
    if (!avatarConfig || loading) return;
    
    const idleConfig = avatarConfig.avatar_config?.idle_animation;
    if (!idleConfig?.enabled) return;

    // Blinking animation
    const blinkInterval = idleConfig.blink_interval_ms || 3000;
    blinkIntervalRef.current = setInterval(() => {
      setEyesOpen(false);
      setTimeout(() => setEyesOpen(true), 100);
    }, blinkInterval);

    return () => {
      if (blinkIntervalRef.current) {
        clearInterval(blinkIntervalRef.current);
      }
    };
  }, [avatarConfig, loading]);

  // Render canvas
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !avatarConfig || loading || Object.keys(layers).length === 0) return;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const render = () => {
      // Clear canvas
      ctx.clearRect(0, 0, width, height);

      // Get layer positions from config
      const positions = avatarConfig.avatar_config?.metadata?.layer_positions || {};
      
      // Draw body layer
      if (layers.body) {
        const bodyPos = positions.body || { x: 0, y: 0 };
        ctx.drawImage(layers.body, bodyPos.x, bodyPos.y);
      }

      // Draw face layer (current expression)
      const faceLayer = getCurrentFaceLayer();
      if (faceLayer) {
        const facePos = positions.face || { x: 150, y: 50 };
        ctx.drawImage(faceLayer, facePos.x, facePos.y);
      }

      // Draw eyes layer (current state)
      const eyesLayer = getCurrentEyesLayer();
      if (eyesLayer) {
        const eyesPos = positions.eyes || { x: 170, y: 80 };
        
        // Apply breathing animation
        const idleConfig = avatarConfig.avatar_config?.idle_animation;
        if (idleConfig?.enabled) {
          breathingPhaseRef.current += 0.01 * (idleConfig.breathing_speed || 1.0);
          const breathValue = Math.sin(breathingPhaseRef.current) * 0.05;
          ctx.save();
          ctx.translate(eyesPos.x, eyesPos.y);
          ctx.scale(1, 1 + breathValue * 0.02);
          ctx.drawImage(eyesLayer, 0, 0);
          ctx.restore();
        } else {
          ctx.drawImage(eyesLayer, eyesPos.x, eyesPos.y);
        }
      }

      // Draw mouth layer (current viseme)
      const mouthLayer = getCurrentMouthLayer();
      if (mouthLayer) {
        const mouthPos = positions.mouth || { x: 180, y: 120 };
        ctx.drawImage(mouthLayer, mouthPos.x, mouthPos.y);
      }

      requestAnimationFrame(render);
    };

    render();
  }, [layers, avatarConfig, loading, currentViseme, eyesOpen, expression, width, height]);

  const analyzeAudioForViseme = (frequencyData: Uint8Array): Viseme => {
    // Analyze frequency bands
    const lowFreq = frequencyData.slice(0, 10);   // 0-500 Hz
    const midFreq = frequencyData.slice(10, 50);  // 500-2500 Hz
    const highFreq = frequencyData.slice(50, 100); // 2500+ Hz
    
    const lowPower = average(lowFreq);
    const midPower = average(midFreq);
    const highPower = average(highFreq);
    
    // Map to visemes based on frequency distribution
    if (lowPower > 100) return 'O';
    if (highPower > 80) return 'E';
    if (midPower > 90) return 'A';
    if (highPower > 60 && lowPower < 50) return 'I';
    if (midPower > 60) return 'U';
    return 'closed';
  };

  const average = (arr: Uint8Array): number => {
    return arr.reduce((sum, val) => sum + val, 0) / arr.length;
  };

  const getCurrentFaceLayer = (): HTMLImageElement | undefined => {
    const expressionMap = avatarConfig?.avatar_config?.expressions || {};
    const layerName = expressionMap[expression] || 'face_neutral';
    return layers[layerName] || layers.face_neutral;
  };

  const getCurrentEyesLayer = (): HTMLImageElement | undefined => {
    if (!eyesOpen) return layers.eyes_closed;
    return layers.eyes_open;
  };

  const getCurrentMouthLayer = (): HTMLImageElement | undefined => {
    const visemeMap = avatarConfig?.avatar_config?.visemes || {};
    const layerName = visemeMap[currentViseme] || 'mouth_closed';
    return layers[layerName] || layers.mouth_closed;
  };

  // Render states
  if (loading) {
    return (
      <Box
        sx={{
          width,
          height,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          bgcolor: 'action.hover',
          borderRadius: 2,
        }}
      >
        <CircularProgress size={60} />
        <Typography variant="body2" sx={{ mt: 2, color: 'text.secondary' }}>
          Loading avatar...
        </Typography>
      </Box>
    );
  }

  if (error) {
    return (
      <Box
        sx={{
          width,
          height,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          p: 3,
        }}
      >
        <Alert severity="info" sx={{ maxWidth: '100%' }}>
          <Typography variant="body2">
            {error}
          </Typography>
          <Typography variant="caption" sx={{ mt: 1, display: 'block' }}>
            Avatar will appear here once configured.
          </Typography>
        </Alert>
      </Box>
    );
  }

  return (
    <Box
      sx={{
        width,
        height,
        position: 'relative',
        overflow: 'hidden',
        borderRadius: 2,
        bgcolor: 'background.paper',
      }}
    >
      <canvas
        ref={canvasRef}
        width={width}
        height={height}
        style={{
          display: 'block',
          borderRadius: '8px',
        }}
      />
    </Box>
  );
}

