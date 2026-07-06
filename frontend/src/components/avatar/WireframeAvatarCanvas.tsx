import React, { useEffect, useRef, useState } from 'react'
import { Alert, Box, CircularProgress, Typography } from '@mui/material'
import * as THREE from 'three'
import { getAgentAvatar, type Avatar } from '../../services/avatarApi'
import {
  AudioFeatures,
  AudioReactivity,
  FaceDefinition,
  FaceParams,
  IdleAnimation,
  WireframeMetadata,
  WireframeStyleConfig
} from '../../types/avatar'
import { audioFrameToParams, createDefaultFaceParams } from './AudioToParams'
import { applyExpressionToVertices, blendExpressionIntoParams, lerpFaceParams } from './FaceRig'
import { sampleIdleField } from '../../utils/idleField'
/**
 * Wireframe Avatar Canvas Component
 *
 * Renders 3D wireframe face using Three.js with real-time audio-driven animation.
 * Features:
 * - Procedural wireframe face from stored face definition
 * - Real-time lip-sync from TTS audio
 * - Expression changes via FaceRig
 * - Retro neon wireframe aesthetic
 * - Multiple face archetypes with unique visual styles
 * - Idle animations (breathing, pulsing, glitching)
 * - Audio reactivity variations
 * - Post-processing effects (glow, scanlines)
 */



/**
 * Audio reactivity multipliers for different archetype modes
 */
const AUDIO_REACTIVITY_MULTIPLIERS: Record<AudioReactivity, number> = {
  none: 0,
  minimal: 0.3,
  standard: 1.0,
  intense: 1.8,
  chaotic: 2.5,
};

/**
 * Idle animation parameters
 */
interface IdleAnimationState {
  type: IdleAnimation;
  time: number;
  breathPhase: number;
  pulsePhase: number;
  glitchTimer: number;
  glitchActive: boolean;
  glitchIntensity: number;
}

export interface WireframeAvatarCanvasProps {
  agentId: number;
  ecosystemId: number;
  refreshTrigger?: number;
  audioElement?: HTMLAudioElement;
  width?: number;
  height?: number;
  fitToContainer?: boolean;
  currentExpression?: string;
  debugMode?: boolean;
  onModelLoaded?: () => void;
  onError?: (error: Error) => void;
  /**
   * When provided, the canvas skips the `getAgentAvatar` API call and
   * uses this Avatar object directly. Intended for the dev workbench
   * (`/dev/avatar-workbench`) where we want to mount the canvas without
   * an authenticated agent, and for unit/integration tests that supply
   * a synthetic face_definition. Production chat surfaces pass
   * (agentId, ecosystemId) and ignore this prop.
   */
  avatarOverride?: Avatar;
  /**
   * Optional per-frame tap on the audio analysis pipeline. Fires once
   * per requestAnimationFrame with the AudioFeatures the canvas just
   * computed and the FaceParams it derived from them via
   * `audioFrameToParams`. The workbench's telemetry panel subscribes
   * here to render live bars; production surfaces leave this undefined.
   * Keep handlers cheap — they run inside the animation loop.
   */
  onAudioFrame?: (features: AudioFeatures, params: FaceParams) => void;
}

export default function WireframeAvatarCanvas({
  agentId,
  ecosystemId,
  refreshTrigger,
  audioElement,
  width = 400,
  height = 600,
  fitToContainer = false,
  currentExpression = 'neutral',
  debugMode = false,
  onModelLoaded,
  onError,
  avatarOverride,
  onAudioFrame,
}: WireframeAvatarCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<THREE.Scene | null>(null);
  const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
  const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
  const geometryRef = useRef<THREE.BufferGeometry | null>(null);
  const lineRef = useRef<THREE.LineSegments | null>(null);
  const glowLineRef = useRef<THREE.LineSegments | null>(null);
  const componentLinesRef = useRef<Map<string, { geometry: THREE.BufferGeometry; line: THREE.LineSegments }>>(new Map());
  const animationFrameRef = useRef<number | null>(null);
  const debugLabelsRef = useRef<THREE.Group | null>(null);
  const scanlineOverlayRef = useRef<THREE.Mesh | null>(null);
  const baseGlowOpacityRef = useRef<number>(0.35); // Store base glow opacity for animations

  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const sourceRef = useRef<MediaElementAudioSourceNode | null>(null);

  // Expression transition state
  const currentExpressionRef = useRef<string>('neutral');
  const expressionIntensityRef = useRef<number>(0);
  const targetExpressionRef = useRef<string>('neutral');
  const expressionTransitionSpeed = 0.08; // Lerp factor per frame (higher = faster)

  // Idle animation state
  const idleAnimationRef = useRef<IdleAnimationState>({
    type: 'subtle',
    time: 0,
    breathPhase: 0,
    pulsePhase: 0,
    glitchTimer: 0,
    glitchActive: false,
    glitchIntensity: 0,
  });

  // Time tracking for animations
  const lastFrameTimeRef = useRef<number>(performance.now());
  const audioReactivityRef = useRef<number>(1.0);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [avatarConfig, setAvatarConfig] = useState<Avatar | null>(null);
  const [faceDefinition, setFaceDefinition] = useState<FaceDefinition | null>(null);
  const [faceParams, setFaceParams] = useState<FaceParams>(createDefaultFaceParams());
  const [renderSize, setRenderSize] = useState<{ width: number; height: number }>({ width, height });
  const [wireframeMetadata, setWireframeMetadata] = useState<WireframeMetadata | null>(null);

  const displayWidth = fitToContainer ? '100%' : width;
  const displayHeight = fitToContainer ? '100%' : height;

  // Auto-fit to container for responsive panels (agent edit preview).
  useEffect(() => {
    if (!fitToContainer) {
      setRenderSize({ width, height });
      return;
    }
    if (!containerRef.current) return;

    const el = containerRef.current;
    const updateSize = () => {
      const w = Math.max(1, Math.floor(el.clientWidth || 1));
      const h = Math.max(1, Math.floor(el.clientHeight || 1));
      setRenderSize(prev => (prev.width === w && prev.height === h ? prev : { width: w, height: h }));
    };

    updateSize();
    const ro = new ResizeObserver(() => updateSize());
    ro.observe(el);
    return () => ro.disconnect();
  }, [fitToContainer, width, height]);
  
  // Load avatar configuration and face definition
  useEffect(() => {
    let mounted = true;

    const loadAvatar = async () => {
      try {
        setLoading(true);
        setError(null);

        // Workbench / test path: if the caller supplied an Avatar
        // object directly, skip the API entirely. This is what makes
        // `/dev/avatar-workbench` reachable without an authenticated
        // agent or an active ecosystem context. Production chat surfaces
        // omit `avatarOverride` and hit the API as before.
        const config = avatarOverride ?? (await getAgentAvatar(agentId, ecosystemId));

        if (!mounted) return;

        if (!config) {
          const avatarError = new Error('Wireframe avatar unavailable. Falling back to a simpler voice visual.')
          onError?.(avatarError);
          setError(avatarError.message);
          setLoading(false);
          return;
        }
        
        setAvatarConfig(config);

        // Extract face definition from avatar config
        // Face definition can be at avatar_config.face_definition or nested
        const faceDef = config.avatar_config?.face_definition;
        if (faceDef && typeof faceDef === 'object' && 'vertices' in faceDef) {
          setFaceDefinition(faceDef as FaceDefinition);

          // Extract wireframe metadata for styling and animations
          const metadata = (faceDef as FaceDefinition).metadata?.wireframe as WireframeMetadata | undefined;
          if (metadata) {
            setWireframeMetadata(metadata);

            // Configure idle animation based on archetype
            const idleType = metadata.style?.idle_animation || 'subtle';
            idleAnimationRef.current.type = idleType;

            // Configure audio reactivity
            const reactivity = metadata.style?.audio_reactivity || 'standard';
            audioReactivityRef.current = AUDIO_REACTIVITY_MULTIPLIERS[reactivity] ?? 1.0;
          }
        } else {
          const avatarError = new Error('Wireframe avatar unavailable. Falling back to a simpler voice visual.')
          onError?.(avatarError);
          setError(avatarError.message);
          setLoading(false);
          return;
        }
        
        setLoading(false);
        onModelLoaded?.();
      } catch (err) {
        if (!mounted) return;
        const error = err instanceof Error ? err : new Error('Failed to load avatar');
        setError(error.message);
        setLoading(false);
        onError?.(error);
      }
    };

    loadAvatar();

    return () => {
      mounted = false;
    };
  }, [agentId, ecosystemId, refreshTrigger, avatarOverride, onModelLoaded, onError]);

  // Initialize Three.js scene
  useEffect(() => {
    if (!containerRef.current || !faceDefinition || loading) return;

    const container = containerRef.current;

    // Extract style from wireframe metadata (archetype-based) or fall back to legacy config
    const legacyStyle = (avatarConfig?.avatar_config as any)?.wireframe?.style || {};
    const archetypeStyle = wireframeMetadata?.style || {};

    // Priority: archetype style hints > legacy style > defaults
    const primaryColor =
      archetypeStyle.suggested_primary_color ||
      (typeof legacyStyle.primaryColor === 'string' ? legacyStyle.primaryColor : '#00ff00');
    const glowColor =
      archetypeStyle.suggested_glow_color ||
      (typeof legacyStyle.glowColor === 'string' ? legacyStyle.glowColor : '#00ff88');
    const glowIntensity =
      archetypeStyle.suggested_glow_intensity ??
      (typeof legacyStyle.glowIntensity === 'number' ? legacyStyle.glowIntensity : 0.35);
    const backgroundColor =
      typeof legacyStyle.backgroundColor === 'string' ? legacyStyle.backgroundColor : '#0a0a12';
    const lineStyle = archetypeStyle.line_style || 'solid';
    
    // Scene setup
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(backgroundColor);
    sceneRef.current = scene;
    
    // Camera setup
    const camera = new THREE.PerspectiveCamera(50, renderSize.width / renderSize.height, 0.1, 1000);
    camera.position.set(0, 0, 3);
    camera.lookAt(0, 0, 0);
    cameraRef.current = camera;
    
    // Renderer setup
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setSize(renderSize.width, renderSize.height);
    renderer.setPixelRatio(window.devicePixelRatio);
    container.appendChild(renderer.domElement);
    rendererRef.current = renderer;
    
    // Lighting (minimal - lines don't need complex lighting)
    const ambientLight = new THREE.AmbientLight(0xffffff, 0.6);
    scene.add(ambientLight);
    
    const directionalLight = new THREE.DirectionalLight(0xffffff, 0.4);
    directionalLight.position.set(1, 1, 1);
    scene.add(directionalLight);
    
    // Component color mapping for debug mode
    const componentColors: Record<string, number> = {
      head: 0x00ffff,      // Cyan
      eye_left: 0xffff00,  // Yellow
      eye_right: 0xffff00, // Yellow
      mouth: 0xff00ff,     // Magenta
      brow_left: 0xff8800, // Orange
      brow_right: 0xff8800, // Orange
      nose: 0x0088ff,      // Blue
      hair: 0x00ff00,      // Green
      ear_left: 0x88ff88,  // Light green
      ear_right: 0x88ff88, // Light green
      glasses: 0xffffff,   // White
      facial_hair: 0xaaaaaa, // Gray
      marking: 0xff4444,   // Red
    };
    // Allow style overrides (hex strings) e.g. { head: "#00ffff" }
    if (legacyStyle.componentColors && typeof legacyStyle.componentColors === 'object') {
      Object.entries(legacyStyle.componentColors).forEach(([k, v]) => {
        if (typeof v === 'string' && v.startsWith('#')) {
          try {
            componentColors[k] = new THREE.Color(v).getHex();
          } catch {
            // ignore invalid
          }
        }
      });
    }
    
    // Helper to get component name from vertex name
    const getComponentName = (vertexName: string): string => {
      if (vertexName.startsWith('head_')) return 'head';
      if (vertexName.startsWith('eye_left_')) return 'eye_left';
      if (vertexName.startsWith('eye_right_')) return 'eye_right';
      if (vertexName.startsWith('mouth_')) return 'mouth';
      if (vertexName.startsWith('brow_left_')) return 'brow_left';
      if (vertexName.startsWith('brow_right_')) return 'brow_right';
      if (vertexName.startsWith('nose_')) return 'nose';
      if (vertexName.startsWith('hair_')) return 'hair';
      if (vertexName.startsWith('ear_left_')) return 'ear_left';
      if (vertexName.startsWith('ear_right_')) return 'ear_right';
      if (vertexName.startsWith('glasses_')) return 'glasses';
      if (vertexName.startsWith('facial_hair_')) return 'facial_hair';
      if (vertexName.startsWith('marking_')) return 'marking';
      return 'head'; // Default
    };
    
    // Build vertex array and index mapping
    const vertexMap = new Map<string, number>();
    faceDefinition.vertices.forEach((vertex, index) => {
      vertexMap.set(vertex.name, index);
    });
    
    if (debugMode) {
      // Debug mode: Create separate line segments for each component
      const componentEdges = new Map<string, Array<[string, string]>>();
      
      // Group edges by component
      faceDefinition.edges.forEach(([v1, v2]) => {
        const comp1 = getComponentName(v1);
        const comp2 = getComponentName(v2);
        // Use the first vertex's component (or head if they differ)
        const comp = comp1 === comp2 ? comp1 : 'head';
        
        if (!componentEdges.has(comp)) {
          componentEdges.set(comp, []);
        }
        componentEdges.get(comp)!.push([v1, v2]);
      });
      
      // Create geometry and line segment for each component
      componentLinesRef.current.clear();
      componentEdges.forEach((edges, compName) => {
        const compVertices: number[] = [];
        const compIndices: number[] = [];
        const compVertexMap = new Map<string, number>();
        
        // Collect unique vertices for this component
        edges.forEach(([v1, v2]) => {
          [v1, v2].forEach(vName => {
            if (!compVertexMap.has(vName)) {
              const vertex = faceDefinition.vertices.find(v => v.name === vName);
              if (vertex) {
                compVertexMap.set(vName, compVertices.length / 3);
                compVertices.push(...vertex.position);
              }
            }
          });
        });
        
        // Build indices for this component
        edges.forEach(([v1, v2]) => {
          const i1 = compVertexMap.get(v1);
          const i2 = compVertexMap.get(v2);
          if (i1 !== undefined && i2 !== undefined) {
            compIndices.push(i1, i2);
          }
        });
        
        const compGeometry = new THREE.BufferGeometry();
        compGeometry.setAttribute('position', new THREE.Float32BufferAttribute(compVertices, 3));
        compGeometry.setIndex(compIndices);
        
        const compColor = componentColors[compName] || 0x00ff00;
        const compMaterial = new THREE.LineBasicMaterial({
          color: compColor,
          linewidth: 2,
        });
        
        const compLine = new THREE.LineSegments(compGeometry, compMaterial);
        scene.add(compLine);
        
        componentLinesRef.current.set(compName, { geometry: compGeometry, line: compLine });
      });
    } else {
      // Normal mode: Single geometry and line segment
      const vertices: number[] = [];
      const indices: number[] = [];
      
      faceDefinition.vertices.forEach((vertex) => {
        vertices.push(...vertex.position);
      });
      
      faceDefinition.edges.forEach(([v1, v2]) => {
        const i1 = vertexMap.get(v1);
        const i2 = vertexMap.get(v2);
        if (i1 !== undefined && i2 !== undefined) {
          indices.push(i1, i2);
        }
      });
      
      const geometry = new THREE.BufferGeometry();
      geometry.setAttribute('position', new THREE.Float32BufferAttribute(vertices, 3));
      geometry.setIndex(indices);
      geometryRef.current = geometry;
      
      // Materials (main + subtle glow)
      const mainMaterial = new THREE.LineBasicMaterial({
        color: new THREE.Color(primaryColor),
        transparent: true,
        opacity: 1.0,
      });

      const line = new THREE.LineSegments(geometry, mainMaterial);
      scene.add(line);
      lineRef.current = line;

      if (glowIntensity > 0) {
        const baseGlowOpacity = Math.min(0.6, Math.max(0.05, glowIntensity));
        baseGlowOpacityRef.current = baseGlowOpacity; // Store for animation calculations
        const glowMaterial = new THREE.LineBasicMaterial({
          color: new THREE.Color(glowColor),
          transparent: true,
          opacity: baseGlowOpacity,
        });
        const glowLine = new THREE.LineSegments(geometry, glowMaterial);
        glowLine.position.z = -0.001; // tiny depth offset
        scene.add(glowLine);
        glowLineRef.current = glowLine;
      }

      // Add secondary outer glow layer for extra depth
      if (glowIntensity > 0.3) {
        const outerGlowMaterial = new THREE.LineBasicMaterial({
          color: new THREE.Color(glowColor),
          transparent: true,
          opacity: Math.min(0.2, glowIntensity * 0.3),
        });
        const outerGlowLine = new THREE.LineSegments(geometry.clone(), outerGlowMaterial);
        outerGlowLine.scale.set(1.02, 1.02, 1.02);
        outerGlowLine.position.z = -0.002;
        scene.add(outerGlowLine);
      }
    }

    // Create scanline overlay for retro CRT effect
    const createScanlineOverlay = () => {
      const overlayWidth = 4;
      const overlayHeight = 5;
      const canvas = document.createElement('canvas');
      const ctx = canvas.getContext('2d')!;
      canvas.width = 4;
      canvas.height = 256;

      // Create scanline pattern
      for (let y = 0; y < canvas.height; y++) {
        const alpha = y % 4 < 2 ? 0.08 : 0;
        ctx.fillStyle = `rgba(0, 0, 0, ${alpha})`;
        ctx.fillRect(0, y, canvas.width, 1);
      }

      const texture = new THREE.CanvasTexture(canvas);
      texture.wrapS = THREE.RepeatWrapping;
      texture.wrapT = THREE.RepeatWrapping;
      texture.repeat.set(1, 30);

      const overlayGeometry = new THREE.PlaneGeometry(overlayWidth, overlayHeight);
      const overlayMaterial = new THREE.MeshBasicMaterial({
        map: texture,
        transparent: true,
        depthTest: false,
        depthWrite: false,
        blending: THREE.MultiplyBlending,
      });

      const overlay = new THREE.Mesh(overlayGeometry, overlayMaterial);
      overlay.position.z = 2; // In front of face
      overlay.renderOrder = 999;
      scene.add(overlay);
      scanlineOverlayRef.current = overlay;
    };

    // Only add scanlines for certain archetypes/styles
    const archetype = wireframeMetadata?.archetype;
    if (archetype === 'robotic' || archetype === 'void' || archetype === 'geometric') {
      createScanlineOverlay();
    }

    // Debug labels group
    const debugGroup = new THREE.Group();
    debugLabelsRef.current = debugGroup;
    
    // Helper function to create text sprite
    const createTextSprite = (text: string, color: string = '#00ff00'): THREE.Sprite => {
      const canvas = document.createElement('canvas');
      const context = canvas.getContext('2d')!;
      canvas.width = 64;
      canvas.height = 32;
      
      context.fillStyle = 'rgba(0, 0, 0, 0.7)';
      context.fillRect(0, 0, canvas.width, canvas.height);
      
      context.font = '12px monospace';
      context.fillStyle = color;
      context.textAlign = 'center';
      context.textBaseline = 'middle';
      context.fillText(text, canvas.width / 2, canvas.height / 2);
      
      const texture = new THREE.CanvasTexture(canvas);
      texture.needsUpdate = true;
      
      const spriteMaterial = new THREE.SpriteMaterial({
        map: texture,
        transparent: true,
        depthTest: false,
        depthWrite: false,
      });
      
      const sprite = new THREE.Sprite(spriteMaterial);
      sprite.scale.set(0.1, 0.05, 1);
      
      return sprite;
    };
    
    // Add debug labels if debug mode is enabled
    if (debugMode && faceDefinition) {
      // Store vertex and edge mappings for later updates
      const vertexLabelMap = new Map<string, THREE.Sprite>();
      const edgeLabelMap = new Map<string, THREE.Sprite>();
      
      // Add vertex labels - show actual vertex names for better debugging
      faceDefinition.vertices.forEach((vertex) => {
        // Show shortened name (e.g., "eye_left_5" -> "EL5", "mouth_upper_3" -> "MU3")
        let shortName = vertex.name
          .replace(/eye_left_inner_/g, 'ELi')
          .replace(/eye_right_inner_/g, 'ERi')
          .replace(/eye_left_/g, 'EL')
          .replace(/eye_right_/g, 'ER')
          .replace(/mouth_inner_/g, 'Mi')
          .replace(/mouth_upper_/g, 'MU')
          .replace(/mouth_lower_/g, 'ML')
          .replace(/brow_left_/g, 'BL')
          .replace(/brow_right_/g, 'BR')
          .replace(/head_/g, 'H')
          .replace(/hair_/g, 'HR')
          .replace(/nose_bridge_/g, 'NB')
          .replace(/nose_left_/g, 'NL')
          .replace(/nose_right_/g, 'NR')
          .replace(/nose_tip/g, 'NT')
          .replace(/nose_top/g, 'NTop')
          .replace(/nose_/g, 'N');
        
        // Extract and append number suffix if present
        const numberMatch = vertex.name.match(/_(\d+)$/);
        if (numberMatch) {
          shortName += numberMatch[1];
        }
        
        // Get component color for label
        const compName = getComponentName(vertex.name);
        const compColor = componentColors[compName] || 0x00ff00;
        const colorHex = '#' + compColor.toString(16).padStart(6, '0');
        
        const sprite = createTextSprite(shortName, colorHex);
        sprite.position.set(...vertex.position);
        debugGroup.add(sprite);
        vertexLabelMap.set(vertex.name, sprite);
      });
      
      // Add edge labels at midpoints - show edge index
      faceDefinition.edges.forEach(([v1Name, v2Name], edgeIndex) => {
        const v1Index = vertexMap.get(v1Name);
        const v2Index = vertexMap.get(v2Name);
        
        if (v1Index !== undefined && v2Index !== undefined) {
          const v1 = faceDefinition.vertices[v1Index];
          const v2 = faceDefinition.vertices[v2Index];
          
          // Calculate midpoint
          const midpoint = [
            (v1.position[0] + v2.position[0]) / 2,
            (v1.position[1] + v2.position[1]) / 2,
            (v1.position[2] + v2.position[2]) / 2,
          ];
          
          const sprite = createTextSprite(`E${edgeIndex}`, '#ff00ff');
          sprite.position.set(...midpoint);
          debugGroup.add(sprite);
          edgeLabelMap.set(`${v1Name}-${v2Name}`, sprite);
        }
      });
      
      // Store maps on the group for later reference
      (debugGroup as any).vertexLabelMap = vertexLabelMap;
      (debugGroup as any).edgeLabelMap = edgeLabelMap;
      
      scene.add(debugGroup);
    }
    
    // Initial render
    renderer.render(scene, camera);
    
    return () => {
      // Cleanup
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
      }
      if (renderer) {
        container.removeChild(renderer.domElement);
        renderer.dispose();
      }
      if (geometryRef.current) {
        geometryRef.current.dispose();
      }
      if (lineRef.current) {
        (lineRef.current.material as THREE.Material).dispose();
      }
      if (glowLineRef.current) {
        (glowLineRef.current.material as THREE.Material).dispose();
      }
      // Cleanup scanline overlay
      if (scanlineOverlayRef.current) {
        const mesh = scanlineOverlayRef.current;
        (mesh.material as THREE.MeshBasicMaterial).map?.dispose();
        (mesh.material as THREE.MeshBasicMaterial).dispose();
        (mesh.geometry as THREE.BufferGeometry).dispose();
        scanlineOverlayRef.current = null;
      }
      // Cleanup component lines
      componentLinesRef.current.forEach(({ geometry, line }) => {
        geometry.dispose();
        (line.material as THREE.Material).dispose();
      });
      componentLinesRef.current.clear();
      if (debugLabelsRef.current) {
        debugLabelsRef.current.children.forEach((child) => {
          if (child instanceof THREE.Sprite) {
            (child.material as THREE.SpriteMaterial).map?.dispose();
            child.material.dispose();
          }
        });
        debugLabelsRef.current.clear();
      }
    };
  }, [faceDefinition, loading, debugMode, avatarConfig, wireframeMetadata, renderSize.width, renderSize.height]);

  // Keep renderer/camera sized to container changes without forcing a full scene rebuild.
  useEffect(() => {
    if (!rendererRef.current || !cameraRef.current) return;
    rendererRef.current.setSize(renderSize.width, renderSize.height);
    cameraRef.current.aspect = renderSize.width / renderSize.height;
    cameraRef.current.updateProjectionMatrix();
  }, [renderSize.width, renderSize.height]);

  // Audio analysis setup
  useEffect(() => {
    if (!audioElement) return;

    const setupAudioAnalysis = () => {
      try {
        // Create audio context if needed or if closed
        if (!audioContextRef.current || audioContextRef.current.state === 'closed') {
          const AudioContextClass = window.AudioContext || (window as any).webkitAudioContext;
          audioContextRef.current = new AudioContextClass();
        }
        
        const audioContext = audioContextRef.current;
        
        // Check if context is still usable
        if (audioContext.state === 'closed') {
          console.warn('AudioContext is closed, cannot set up audio analysis');
          return;
        }
        
        // Create analyser
        const analyser = audioContext.createAnalyser();
        analyser.fftSize = 256;
        analyser.smoothingTimeConstant = 0.3;
        analyserRef.current = analyser;
        
        // Connect audio element to analyser
        // Check if audio element is already connected to a source
        // If so, we need to create a new audio context or reuse existing source
        if (sourceRef.current) {
          try {
            sourceRef.current.disconnect();
          } catch (e) {
            // Ignore disconnect errors
          }
          sourceRef.current = null;
        }
        
        // Check if audio element is already connected (would throw error)
        // If it is, we can't create a new source - need to reuse or skip
        try {
          sourceRef.current = audioContext.createMediaElementSource(audioElement);
        } catch (err: any) {
          if (err.message && err.message.includes('already connected')) {
            // Audio element already connected - skip audio analysis for this element
            console.warn('Audio element already connected, skipping audio analysis');
            return;
          }
          throw err;
        }
        sourceRef.current.connect(analyser);
        analyser.connect(audioContext.destination);
        
        // Analyze audio
        const frequencyData = new Uint8Array(analyser.frequencyBinCount);
        const dataArray = new Uint8Array(analyser.fftSize);
        
        const analyze = () => {
          if (!analyserRef.current) return;
          
          analyserRef.current.getByteFrequencyData(frequencyData);
          analyserRef.current.getByteTimeDomainData(dataArray);
          
          // Calculate RMS (volume)
          let sum = 0;
          for (let i = 0; i < dataArray.length; i++) {
            const normalized = (dataArray[i] - 128) / 128;
            sum += normalized * normalized;
          }
          const rms = Math.sqrt(sum / dataArray.length);
          
          // Calculate pitch (simple zero-crossing method)
          let zeroCrossings = 0;
          for (let i = 1; i < dataArray.length; i++) {
            if ((dataArray[i] >= 128) !== (dataArray[i - 1] >= 128)) {
              zeroCrossings++;
            }
          }
          const pitch = (zeroCrossings / 2) * (audioContext.sampleRate / dataArray.length);
          
          // Frequency bands
          const lowFreq = frequencyData.slice(0, 10);
          const midFreq = frequencyData.slice(10, 50);
          const highFreq = frequencyData.slice(50, 100);
          
          const average = (arr: Uint8Array) => arr.reduce((sum, val) => sum + val, 0) / arr.length;
          const energyLow = average(lowFreq);
          const energyMid = average(midFreq);
          const energyHigh = average(highFreq);

          // Categorical viseme detection used to live here (`if (energyLow >
          // 100) viseme = 'O'` etc.). The new math in `AudioToParams.ts`
          // ignores the `viseme` field entirely — discrete buckets were
          // the source of the "popping mouth shape" complaint, and the
          // log-perceptual loudness + JALI-style two-axis approach
          // makes them redundant. Field stays optional on `AudioFeatures`
          // for backwards compatibility; we just don't compute it.
          const audioFeatures: AudioFeatures = {
            rms: Math.min(rms, 1),
            pitch: Math.max(pitch, 0),
            energyLow,
            energyMid,
            energyHigh,
          };
          
          // Convert to face parameters. We also expose the (features,
          // params) pair to an optional consumer (the workbench
          // telemetry panel) before committing to React state, so the
          // tap stays in sync with what the canvas actually renders
          // this frame.
          setFaceParams(prev => {
            const next = audioFrameToParams(audioFeatures, prev);
            if (onAudioFrame) {
              try {
                onAudioFrame(audioFeatures, next);
              } catch {
                // Don't let a workbench-side handler crash the canvas.
              }
            }
            return next;
          });

          requestAnimationFrame(analyze);
        };
        
        analyze();
      } catch (err) {
        console.error('Audio analysis setup failed:', err);
      }
    };
    
    // Store cleanup flag to prevent setup after cleanup
    let isCleanedUp = false;
    
    const setupAudioAnalysisSafe = () => {
      if (isCleanedUp) return;
      setupAudioAnalysis();
    };
    
    if (audioElement.readyState >= 2) {
      setupAudioAnalysisSafe();
    } else {
      audioElement.addEventListener('loadeddata', setupAudioAnalysisSafe);
    }
    
    return () => {
      isCleanedUp = true;
      
      // Remove event listener
      audioElement.removeEventListener('loadeddata', setupAudioAnalysisSafe);
      
      // Cleanup audio
      if (sourceRef.current) {
        try {
          sourceRef.current.disconnect();
        } catch (e) {
          // Ignore errors during cleanup
        }
        sourceRef.current = null;
      }
      
      if (analyserRef.current) {
        analyserRef.current = null;
      }
      
      if (audioContextRef.current && audioContextRef.current.state !== 'closed') {
        try {
          audioContextRef.current.close();
        } catch (e) {
          // Ignore errors during cleanup
        }
      }
    };
  }, [audioElement]);

  // Track expression changes for smooth transitions
  useEffect(() => {
    if (currentExpression !== targetExpressionRef.current) {
      // Start transitioning to new expression
      targetExpressionRef.current = currentExpression;
      // If changing to a new expression type, reset intensity to 0 to fade in
      if (currentExpression !== currentExpressionRef.current) {
        expressionIntensityRef.current = 0;
      }
    }
  }, [currentExpression]);

  // Animation loop - update vertex positions based on expression parameters
  useEffect(() => {
    if (!sceneRef.current || !cameraRef.current || !rendererRef.current || !faceDefinition) return;
    if (!debugMode && !geometryRef.current) return;
    if (debugMode && componentLinesRef.current.size === 0) return;

    const scene = sceneRef.current;
    const camera = cameraRef.current;
    const renderer = rendererRef.current;
    
    // Helper to get component name from vertex name (same as in scene setup)
    const getComponentName = (vertexName: string): string => {
      if (vertexName.startsWith('head_')) return 'head';
      if (vertexName.startsWith('eye_left_')) return 'eye_left';
      if (vertexName.startsWith('eye_right_')) return 'eye_right';
      if (vertexName.startsWith('mouth_')) return 'mouth';
      if (vertexName.startsWith('brow_left_')) return 'brow_left';
      if (vertexName.startsWith('brow_right_')) return 'brow_right';
      if (vertexName.startsWith('nose_')) return 'nose';
      if (vertexName.startsWith('hair_')) return 'hair';
      if (vertexName.startsWith('ear_left_')) return 'ear_left';
      if (vertexName.startsWith('ear_right_')) return 'ear_right';
      if (vertexName.startsWith('glasses_')) return 'glasses';
      if (vertexName.startsWith('facial_hair_')) return 'facial_hair';
      if (vertexName.startsWith('marking_')) return 'marking';
      return 'head'; // Default
    };
    
    const animate = () => {
      // Calculate delta time for smooth animations
      const now = performance.now();
      const deltaTime = (now - lastFrameTimeRef.current) / 1000;
      lastFrameTimeRef.current = now;

      // Update idle animation state
      const idle = idleAnimationRef.current;
      idle.time += deltaTime;

      // Idle animation effects based on type
      let idleBreathScale = 1.0;
      let idlePulseOpacity = 1.0;
      let idleGlitchOffset = { x: 0, y: 0 };

      switch (idle.type) {
        case 'breathing':
          // Slow breathing effect - subtle scale oscillation
          idle.breathPhase += deltaTime * 0.8;
          idleBreathScale = 1.0 + Math.sin(idle.breathPhase) * 0.008;
          break;

        case 'pulsing':
          // Rhythmic pulse effect
          idle.pulsePhase += deltaTime * 2.5;
          idlePulseOpacity = 0.85 + Math.sin(idle.pulsePhase) * 0.15;
          idleBreathScale = 1.0 + Math.sin(idle.pulsePhase * 0.5) * 0.003;
          break;

        case 'glitching':
          // Noise-field driven head sway. The old version used boolean
          // glitch timers + Math.random per frame, which reads as "stuck
          // animation that occasionally seizes" — the exact opposite of
          // alive. Replaced with a continuous simplex/value-noise field
          // (see `idleField.ts`). Two decorrelated channels (X / Y) plus
          // a third high-frequency tremor on Z give the face a subtle
          // never-repeating wobble — the "glitching" archetype's
          // signature feel without resorting to actual flickers.
          //
          // Amplitudes are tuned to the same scale the old random offset
          // used (~0.03 head-bounds units) so we don't blow out the
          // scene framing. Frequencies sit in the 0.4-0.7 Hz range —
          // fast enough to feel agitated, slow enough not to read as
          // a true tremor.
          {
            const swaySeed = agentId | 0
            const swayX = sampleIdleField(swaySeed, idle.time, 0.6)
            const swayY = sampleIdleField(swaySeed ^ 0xa, idle.time, 0.5)
            // High-frequency micro-tremor — drops out when sway is low,
            // amplifies when the underlying noise is energetic.
            const tremor =
              sampleIdleField(swaySeed ^ 0xb, idle.time, 3.5) *
              Math.abs(swayX + swayY) *
              0.5
            const amp = 0.025
            idleGlitchOffset.x = swayX * amp + tremor * amp * 0.4
            idleGlitchOffset.y = swayY * amp
          }
          break;

        case 'subtle':
        default:
          // Very subtle breathing
          idle.breathPhase += deltaTime * 0.5;
          idleBreathScale = 1.0 + Math.sin(idle.breathPhase) * 0.003;
          break;

        case 'none':
          // No idle animation
          break;
      }

      // Apply idle animation to line materials
      if (lineRef.current) {
        const material = lineRef.current.material as THREE.LineBasicMaterial;
        material.opacity = idlePulseOpacity;
        lineRef.current.scale.setScalar(idleBreathScale);
      }
      if (glowLineRef.current) {
        const glowMaterial = glowLineRef.current.material as THREE.LineBasicMaterial;
        // Use base opacity multiplied by pulse, not accumulated opacity
        glowMaterial.opacity = baseGlowOpacityRef.current * idlePulseOpacity;
        glowLineRef.current.scale.setScalar(idleBreathScale * 1.001);
      }

      // Smoothly transition expression intensity
      const targetExpression = targetExpressionRef.current;
      const currentExpr = currentExpressionRef.current;

      if (targetExpression !== currentExpr) {
        // Fading out old expression
        expressionIntensityRef.current = Math.max(0, expressionIntensityRef.current - expressionTransitionSpeed);
        if (expressionIntensityRef.current <= 0) {
          // Switch to new expression and start fading in
          currentExpressionRef.current = targetExpression;
          expressionIntensityRef.current = 0;
        }
      } else if (expressionIntensityRef.current < 1) {
        // Fading in current expression
        expressionIntensityRef.current = Math.min(1, expressionIntensityRef.current + expressionTransitionSpeed);
      }

      // Apply audio reactivity multiplier to face params
      const audioMultiplier = audioReactivityRef.current;
      const scaledParams: FaceParams = {
        jawOpen: faceParams.jawOpen * audioMultiplier,
        mouthWide: faceParams.mouthWide * audioMultiplier,
        smile: faceParams.smile * audioMultiplier,
        browUp: faceParams.browUp * audioMultiplier,
        browPinch: faceParams.browPinch * audioMultiplier,
        headNod: faceParams.headNod * audioMultiplier,
        headTilt: faceParams.headTilt * audioMultiplier,
      };

      // Blend expression preset into audio-driven face params
      const blendedParams = blendExpressionIntoParams(
        scaledParams,
        currentExpressionRef.current,
        expressionIntensityRef.current
      );

      // Apply expression parameters to vertices
      let positions = applyExpressionToVertices(faceDefinition.vertices, blendedParams);

      // Apply glitch offset to positions
      if (idleGlitchOffset.x !== 0 || idleGlitchOffset.y !== 0) {
        const glitchedPositions = new Map<string, [number, number, number]>();
        positions.forEach((pos, name) => {
          glitchedPositions.set(name, [
            pos[0] + idleGlitchOffset.x,
            pos[1] + idleGlitchOffset.y,
            pos[2],
          ]);
        });
        positions = glitchedPositions;
      }
      
      if (debugMode) {
        // Rebuild component geometries with updated positions
        const componentEdges = new Map<string, Array<[string, string]>>();
        faceDefinition.edges.forEach(([v1, v2]) => {
          const comp1 = getComponentName(v1);
          const comp2 = getComponentName(v2);
          const comp = comp1 === comp2 ? comp1 : 'head';
          if (!componentEdges.has(comp)) {
            componentEdges.set(comp, []);
          }
          componentEdges.get(comp)!.push([v1, v2]);
        });
        
        componentLinesRef.current.forEach(({ geometry }, compName) => {
          const edges = componentEdges.get(compName) || [];
          const compVertices: number[] = [];
          const compIndices: number[] = [];
          const compVertexMap = new Map<string, number>();
          
          edges.forEach(([v1, v2]) => {
            [v1, v2].forEach(vName => {
              if (!compVertexMap.has(vName)) {
                const pos = positions.get(vName);
                if (pos) {
                  compVertexMap.set(vName, compVertices.length / 3);
                  compVertices.push(...pos);
                }
              }
            });
          });
          
          edges.forEach(([v1, v2]) => {
            const i1 = compVertexMap.get(v1);
            const i2 = compVertexMap.get(v2);
            if (i1 !== undefined && i2 !== undefined) {
              compIndices.push(i1, i2);
            }
          });
          
          geometry.setAttribute('position', new THREE.Float32BufferAttribute(compVertices, 3));
          geometry.setIndex(compIndices);
          geometry.attributes.position.needsUpdate = true;
        });
      } else {
        // Normal mode: Update single geometry
        const geometry = geometryRef.current!;
        const positionAttribute = geometry.getAttribute('position') as THREE.BufferAttribute;
        const positionArray = positionAttribute.array as Float32Array;
        
        faceDefinition.vertices.forEach((vertex, index) => {
          const pos = positions.get(vertex.name) || vertex.position;
          positionArray[index * 3] = pos[0];
          positionArray[index * 3 + 1] = pos[1];
          positionArray[index * 3 + 2] = pos[2];
        });
        
        positionAttribute.needsUpdate = true;
      }
      
      // Update debug labels positions if in debug mode
      if (debugMode && debugLabelsRef.current && faceDefinition) {
        const debugGroup = debugLabelsRef.current;
        const vertexLabelMap = (debugGroup as any).vertexLabelMap as Map<string, THREE.Sprite> | undefined;
        const edgeLabelMap = (debugGroup as any).edgeLabelMap as Map<string, THREE.Sprite> | undefined;
        
        // Update vertex label positions
        if (vertexLabelMap) {
          faceDefinition.vertices.forEach((vertex) => {
            const sprite = vertexLabelMap.get(vertex.name);
            if (sprite) {
              const pos = positions.get(vertex.name) || vertex.position;
              sprite.position.set(pos[0], pos[1], pos[2]);
            }
          });
        }
        
        // Update edge label positions (at midpoints)
        if (edgeLabelMap) {
          faceDefinition.edges.forEach(([v1Name, v2Name]) => {
            const edgeKey = `${v1Name}-${v2Name}`;
            const sprite = edgeLabelMap.get(edgeKey);
            if (sprite) {
              const v1Pos = positions.get(v1Name);
              const v2Pos = positions.get(v2Name);
              
              if (v1Pos && v2Pos) {
                const midpoint = [
                  (v1Pos[0] + v2Pos[0]) / 2,
                  (v1Pos[1] + v2Pos[1]) / 2,
                  (v1Pos[2] + v2Pos[2]) / 2,
                ];
                sprite.position.set(...midpoint);
              }
            }
          });
        }
      }
      
      // Render
      renderer.render(scene, camera);
      
      animationFrameRef.current = requestAnimationFrame(animate);
    };
    
    animate();
    
    return () => {
      if (animationFrameRef.current) {
        cancelAnimationFrame(animationFrameRef.current);
      }
    };
  }, [faceDefinition, faceParams, debugMode, wireframeMetadata]);

  // Render states
  if (loading) {
    return (
      <Box
        sx={{
          width: displayWidth,
          height: displayHeight,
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
          Loading wireframe avatar...
        </Typography>
      </Box>
    );
  }

  if (error) {
    return (
      <Box
        sx={{
          width: displayWidth,
          height: displayHeight,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          bgcolor: 'action.hover',
          borderRadius: 2,
          p: 2,
        }}
      >
        <Alert severity="error" sx={{ width: '100%' }}>
          {error}
        </Alert>
      </Box>
    );
  }

  return (
    <Box
      ref={containerRef}
      sx={{
        width: displayWidth,
        height: displayHeight,
        bgcolor: 'black',
        borderRadius: 2,
        overflow: 'hidden',
      }}
    />
  );
}

