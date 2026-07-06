import React, { useEffect, useState } from 'react'
import WireframeIcon from '@mui/icons-material/AccountTree'
import GenerateIcon from '@mui/icons-material/AutoFixHigh'
import RandomIcon from '@mui/icons-material/Casino'
import CopyIcon from '@mui/icons-material/ContentCopy'
import VisualizerIcon from '@mui/icons-material/Equalizer'
import AvatarIcon from '@mui/icons-material/Face'
import RefreshIcon from '@mui/icons-material/Refresh'
import SaveIcon from '@mui/icons-material/Save'
import VolumeUpIcon from '@mui/icons-material/VolumeUp'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Divider,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputAdornment,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Slider,
  Stack,
  Switch,
  Tab,
  Tabs,
  TextField,
  Typography
} from '@mui/material'
import { useVisualizerPresets } from '../../../hooks/useVisualizerPresets'
import {
  createAvatar,
  generateTestTTS,
  getAgentAvatar,
  triggerAgentSelfDesign,
  type Avatar,
  type CreateAvatarRequest,
  updateAvatar
} from '../../../services/avatarApi'
import { ModelRegistry, getAllModels } from '../../../services/live2dModelRegistry'
import type { VisualizerConfig } from '../../../types/audioVisualizer'
import type { Live2DModelMetadata } from '../../../types/live2d'
import Live2DAvatarCanvas from '../../avatar/Live2DAvatarCanvas'
import WireframeAvatarCanvas from '../../avatar/WireframeAvatarCanvas'
import { useEcosystem } from '../../EcosystemProvider'
import { AudioVisualizer } from '../../visualizer'
import { GameChip, GameTooltip } from '../../game'
/**
 * Avatar Configuration Section
 *
 * Allows configuration of avatar types for agents:
 * - Wireframe: 3D procedural wireframe face with customizable features
 * - Visualizer: Audio-reactive visualizations (bars, waveform, orb, etc.)
 * - Live2D: Animated 2D character models with lip sync
 */

interface AvatarConfigSectionProps {
  agentId: number;
  onAvatarCreated?: () => void;
}

export default function AvatarConfigSection({ 
  agentId,
  onAvatarCreated 
}: AvatarConfigSectionProps) {
  const { id: ecosystemId } = useEcosystem();
  const [loading, setLoading] = useState(false);
  const [avatar, setAvatar] = useState<Avatar | null>(null);
  const [avatarType, setAvatarType] = useState<'live2d' | 'wireframe' | 'visualizer'>('wireframe');
  const [seed, setSeed] = useState<number | null>(null);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [avatarEnabled, setAvatarEnabled] = useState(false);
  const [testAudioElement, setTestAudioElement] = useState<HTMLAudioElement | null>(null);
  const [testingAnimation, setTestingAnimation] = useState(false);
  const [debugMode, setDebugMode] = useState(false);
  const [randomizeComponent, setRandomizeComponent] = useState<string>('full_face');
  const [avatarRefreshTrigger, setAvatarRefreshTrigger] = useState(0);
  const [editorTab, setEditorTab] = useState<'quick' | 'advanced'>('quick');

  // Expanded wireframe “character creator” controls
  const [detailLevel, setDetailLevel] = useState<'low' | 'medium' | 'high'>('medium');
  const [features, setFeatures] = useState({
    hair: true,
    ears: true,
    glasses: false,
    facial_hair: false,
    markings: false,
  });
  const [stylePreset, setStylePreset] = useState<'neon_green' | 'cyan' | 'magenta' | 'amber' | 'mono'>('neon_green');
  const [styleConfig, setStyleConfig] = useState({
    primaryColor: '#00ff00',
    glowColor: '#00ff88',
    backgroundColor: '#000000',
    glowIntensity: 0.35,
  });
  const [selections, setSelections] = useState({
    eye_style: 'auto',
    mouth_style: 'auto',
    hair_style: 'auto',
    glasses_style: 'auto',
    facial_hair_style: 'auto',
    marking_kind: 'auto',
  });

  // Live2D configuration state
  const [live2dModelId, setLive2dModelId] = useState<string>('haru');
  const [live2dScale, setLive2dScale] = useState<number>(1.0);
  const [live2dBgColor, setLive2dBgColor] = useState<string>('#1a1a2e');
  const [live2dLipSyncSensitivity, setLive2dLipSyncSensitivity] = useState<number>(1.0);
  const [live2dLipSyncSmoothing, setLive2dLipSyncSmoothing] = useState<number>(0.5);
  const [live2dRefreshTrigger, setLive2dRefreshTrigger] = useState(0);
  const [live2dTestAudioElement, setLive2dTestAudioElement] = useState<HTMLAudioElement | null>(null);
  const [live2dTestingAnimation, setLive2dTestingAnimation] = useState(false);

  // Get available Live2D models
  const availableLive2DModels = getAllModels();

  // Visualizer configuration state
  const [visualizerPresetId, setVisualizerPresetId] = useState<number | null>(null);
  const [visualizerType, setVisualizerType] = useState<string>('bars');
  const [visualizerRefreshTrigger, setVisualizerRefreshTrigger] = useState(0);
  const [visualizerTestAudioElement, setVisualizerTestAudioElement] = useState<HTMLAudioElement | null>(null);
  const [visualizerTestingAnimation, setVisualizerTestingAnimation] = useState(false);
  const [visualizerUseMicrophone, setVisualizerUseMicrophone] = useState(false);

  // Fetch visualizer presets
  const { data: presetsData, isLoading: presetsLoading } = useVisualizerPresets({ limit: 100 });

  // Load existing avatar
  useEffect(() => {
    if (!agentId || !ecosystemId) return;
    
    const loadAvatar = async () => {
      try {
        setLoading(true);
        const existing = await getAgentAvatar(agentId, ecosystemId);
        if (existing) {
          setAvatar(existing);
          // Map old 'sprite' type to 'wireframe' as fallback
          const loadedType = existing.avatar_config?.avatar_type;
          const validType = (loadedType === 'wireframe' || loadedType === 'live2d' || loadedType === 'visualizer')
            ? loadedType
            : 'wireframe';
          setAvatarType(validType);
          setAvatarEnabled(true);
          if (existing.avatar_config?.face_definition?.identity_seed) {
            setSeed(existing.avatar_config.face_definition.identity_seed);
          }

          // Restore creator settings if present
          const wf = (existing.avatar_config as any)?.wireframe || {};
          const metaWf = (existing.avatar_config as any)?.face_definition?.metadata?.wireframe || {};
          const restoredDetail = (wf.detail_level || metaWf.detail_level) as any;
          if (restoredDetail === 'low' || restoredDetail === 'medium' || restoredDetail === 'high') {
            setDetailLevel(restoredDetail);
          }
          const restoredFeatures = (wf.features || metaWf.features);
          if (restoredFeatures && typeof restoredFeatures === 'object') {
            setFeatures(prev => ({
              ...prev,
              ...restoredFeatures,
            }));
          }
          const restoredStyle = wf.style;
          if (restoredStyle && typeof restoredStyle === 'object') {
            setStyleConfig(prev => ({
              ...prev,
              ...restoredStyle,
            }));
          }

          const restoredSelections = wf.selections || metaWf.selections;
          if (restoredSelections && typeof restoredSelections === 'object') {
            setSelections(prev => ({ ...prev, ...restoredSelections }));
          }

          // Restore Live2D settings if present
          const live2d = (existing.avatar_config as any)?.live2d || {};
          if (live2d.modelId) setLive2dModelId(live2d.modelId);
          if (live2d.scale) setLive2dScale(live2d.scale);
          if (live2d.backgroundColor) setLive2dBgColor(live2d.backgroundColor);
          if (live2d.lipSyncSensitivity) setLive2dLipSyncSensitivity(live2d.lipSyncSensitivity);
          if (live2d.lipSyncSmoothing) setLive2dLipSyncSmoothing(live2d.lipSyncSmoothing);

          // Restore Visualizer settings if present
          const visualizer = (existing.avatar_config as any)?.visualizer || {};
          if (visualizer.presetId) setVisualizerPresetId(visualizer.presetId);
          if (visualizer.visualizerType) setVisualizerType(visualizer.visualizerType);
        }
      } catch (err: any) {
        if (err?.response?.status !== 404 && err?.response?.status !== 422) {
          console.error('Failed to load avatar:', err);
        }
      } finally {
        setLoading(false);
      }
    };

    loadAvatar();
  }, [agentId, ecosystemId]);

  const applyStylePreset = (preset: typeof stylePreset) => {
    setStylePreset(preset);
    if (preset === 'cyan') {
      setStyleConfig({ primaryColor: '#00ffff', glowColor: '#66ffff', backgroundColor: '#000000', glowIntensity: 0.35 });
    } else if (preset === 'magenta') {
      setStyleConfig({ primaryColor: '#ff00ff', glowColor: '#ff66ff', backgroundColor: '#000000', glowIntensity: 0.35 });
    } else if (preset === 'amber') {
      setStyleConfig({ primaryColor: '#ff9900', glowColor: '#ffcc66', backgroundColor: '#000000', glowIntensity: 0.30 });
    } else if (preset === 'mono') {
      setStyleConfig({ primaryColor: '#e0e0e0', glowColor: '#ffffff', backgroundColor: '#000000', glowIntensity: 0.15 });
    } else {
      // neon_green
      setStyleConfig({ primaryColor: '#00ff00', glowColor: '#00ff88', backgroundColor: '#000000', glowIntensity: 0.35 });
    }
  };

  const buildWireframeAvatarConfig = (requestSeed?: number) => {
    return {
      avatar_type: 'wireframe' as const,
      wireframe: {
        detail_level: detailLevel,
        features,
        style: styleConfig,
        selections,
      },
      ...(typeof requestSeed === 'number'
        ? { face_definition: { identity_seed: requestSeed } }
        : {}),
    };
  };

  // Generate wireframe face
  const handleGenerateWireframe = async (useCustomSeed: boolean = false) => {
    if (!agentId || !ecosystemId) return;
    
    setGenerating(true);
    setError(null);
    setSuccess(null);
    
    try {
      const requestSeed = useCustomSeed && seed !== null ? seed : undefined;
      
      // Call API to generate wireframe avatar
      const newAvatar = await createAvatar(agentId, ecosystemId, {
        model_url: '',
        design_type: 'wireframe',
        avatar_config: {
          ...buildWireframeAvatarConfig(requestSeed),
        },
      });

      setAvatar(newAvatar);
      setAvatarType('wireframe');
      setAvatarEnabled(true);
      setAvatarRefreshTrigger(prev => prev + 1);
      
      // Extract seed from generated face definition
      if (newAvatar.avatar_config?.face_definition?.identity_seed) {
        setSeed(newAvatar.avatar_config.face_definition.identity_seed);
      }
      
      setSuccess('Wireframe avatar generated successfully!');
      onAvatarCreated?.();
    } catch (err: any) {
      console.error('Avatar creation error:', err.response?.data);
      console.error('Error details:', JSON.stringify(err.response?.data, null, 2));

      // Handle Pydantic validation errors
      let errorMessage = 'Failed to generate wireframe avatar';

      if (err.response?.data?.detail) {
        const detail = err.response.data.detail;
        if (Array.isArray(detail)) {
          // Array of Pydantic validation errors
          errorMessage = detail.map((error: any) =>
            `${error.loc?.join('.') || 'field'}: ${error.msg}`
          ).join(', ');
        } else if (typeof detail === 'object' && detail.type && detail.loc && detail.msg) {
          // Single Pydantic validation error object
          errorMessage = `${detail.loc?.join('.') || 'field'}: ${detail.msg}`;
        } else if (typeof detail === 'string') {
          errorMessage = detail;
        } else if (typeof detail === 'object' && detail.message) {
          errorMessage = detail.message;
        } else {
          // Fallback: try to stringify the detail object
          try {
            errorMessage = JSON.stringify(detail);
          } catch {
            errorMessage = 'Unknown validation error';
          }
        }
      } else if (err.message) {
        errorMessage = err.message;
      }

      setError(errorMessage);
    } finally {
      setGenerating(false);
    }
  };

  // Merge specific component from new face into existing face
  const mergeComponentIntoFace = (
    existingFace: any,
    newFace: any,
    component: string
  ): any => {
    const componentPrefixes: Record<string, string[]> = {
      eyes: ['eye_left_', 'eye_right_'],
      mouth: ['mouth_'],
      head: ['head_'],
      brows: ['brow_left_', 'brow_right_'],
      nose: ['nose_'],
      hair: ['hair_'],
      ears: ['ear_left_', 'ear_right_'],
      glasses: ['glasses_'],
      facial_hair: ['facial_hair_'],
      markings: ['marking_'],
    };

    const prefixes = componentPrefixes[component] || [];
    if (prefixes.length === 0) {
      // Full face - return new face
      return newFace;
    }

    // Filter vertices and edges for the selected component from new face
    const componentVertices = newFace.vertices.filter((v: any) =>
      prefixes.some(prefix => v.name.startsWith(prefix))
    );
    const componentVertexNames = new Set(componentVertices.map((v: any) => v.name));
    
    const componentEdges = newFace.edges.filter(([v1, v2]: [string, string]) =>
      componentVertexNames.has(v1) && componentVertexNames.has(v2)
    );

    // Identify old component vertices to remove from existing face
    const oldComponentVertices = existingFace.vertices.filter((v: any) =>
      prefixes.some(prefix => v.name.startsWith(prefix))
    );
    const oldComponentVertexNames = new Set(oldComponentVertices.map((v: any) => v.name));

    // Remove old component vertices and edges from existing face
    const existingVertices = existingFace.vertices.filter((v: any) =>
      !prefixes.some(prefix => v.name.startsWith(prefix))
    );
    const existingEdges = existingFace.edges.filter(([v1, v2]: [string, string]) =>
      !(oldComponentVertexNames.has(v1) || oldComponentVertexNames.has(v2))
    );

    // Merge: existing + new component
    return {
      ...existingFace,
      vertices: [...existingVertices, ...componentVertices],
      edges: [...existingEdges, ...componentEdges],
      identity_seed: newFace.identity_seed, // Update seed
    };
  };

  // Randomize (generate with new random seed, optionally for specific component)
  const handleRandomize = async () => {
    if (!agentId || !ecosystemId) return;
    
    // If randomizing a specific component, we need to merge it into existing face
    if (randomizeComponent !== 'full_face' && avatar?.avatar_config?.face_definition) {
      setGenerating(true);
      setError(null);
      setSuccess(null);
      
      try {
        // Generate new full face (we'll extract just the component we need)
        const newAvatar = await createAvatar(agentId, ecosystemId, {
          model_url: '',
          design_type: 'wireframe',
          avatar_config: {
            ...buildWireframeAvatarConfig(undefined),
          },
        });

        // Merge the selected component into existing face
        const mergedFace = mergeComponentIntoFace(
          avatar.avatar_config.face_definition,
          newAvatar.avatar_config?.face_definition,
          randomizeComponent
        );

        // Update the newly created avatar with merged face (old avatar was deactivated)
        const updatedAvatar = await updateAvatar(newAvatar.id, ecosystemId, {
          avatar_config: {
            ...newAvatar.avatar_config,
            face_definition: mergedFace,
          },
        });

        setAvatar(updatedAvatar);
        setSeed(mergedFace.identity_seed);
        setAvatarRefreshTrigger(prev => prev + 1);
        setSuccess(`Randomized ${randomizeComponent.replace('_', ' ')} successfully!`);
        onAvatarCreated?.();
      } catch (err: any) {
        setError(err.response?.data?.detail || err.message || 'Failed to randomize component');
      } finally {
        setGenerating(false);
      }
    } else {
      // Full face randomization - use existing flow
      setSeed(null);
      handleGenerateWireframe(false);
    }
  };

  // Save/update avatar
  const handleSave = async () => {
    if (!avatar || !agentId || !ecosystemId) return;
    
    setLoading(true);
    setError(null);
    setSuccess(null);
    
    try {
      await updateAvatar(avatar.id, ecosystemId, {
        avatar_config: {
          ...avatar.avatar_config,
          // Ensure creator settings are persisted even if avatar_config was edited elsewhere
          wireframe: {
            detail_level: detailLevel,
            features,
            style: styleConfig,
          },
        } as any,
        is_active: avatarEnabled,
      });
      
      setSuccess('Avatar saved successfully!');
      onAvatarCreated?.();
    } catch (err: any) {
      setError(err.message || 'Failed to save avatar');
    } finally {
      setLoading(false);
    }
  };

  // Test animation with TTS
  const handleTestAnimation = async () => {
    if (!agentId || !ecosystemId || !avatar) return;
    
    setTestingAnimation(true);
    setError(null);
    setSuccess(null);
    
    try {
      // Generate TTS audio
      const audioBlob = await generateTestTTS(agentId, ecosystemId, "Hello! This is what I sound like.");
      
      // Ensure the blob has the correct MIME type (voice sidecar returns MP3)
      const mp3Blob = audioBlob.type === 'audio/mpeg' ? audioBlob : new Blob([audioBlob], { type: 'audio/mpeg' });
      const audioURL = URL.createObjectURL(mp3Blob);
      
      // Create audio element
      const audio = new Audio(audioURL);
      
      // Clean up previous audio element
      if (testAudioElement) {
        testAudioElement.pause();
        testAudioElement.src = '';
        if (testAudioElement.src.startsWith('blob:')) {
          URL.revokeObjectURL(testAudioElement.src);
        }
      }
      
      // Set up audio element
      audio.preload = 'auto';
      
      // Clean up blob URL when audio is done
      audio.addEventListener('ended', () => {
        URL.revokeObjectURL(audioURL);
      });
      
      audio.addEventListener('error', (e) => {
        // Get more details about the error
        const mediaError = audio.error;
        const errorDetails = mediaError ? 
          `Code: ${mediaError.code}, Message: ${mediaError.message || 'Unknown'}` : 
          'No media error details';
        console.error('Audio playback error:', e, 'Media error:', errorDetails, 'Blob type:', mp3Blob.type, 'Blob size:', mp3Blob.size);
        setError(`Failed to play audio: ${errorDetails}. Please check your audio settings.`);
        URL.revokeObjectURL(audioURL);
      });
      
      // Pass to preview canvas
      setTestAudioElement(audio);
      
      // Play audio
      await audio.play();
      
      setSuccess('Animation test started! The avatar will animate with the audio.');
    } catch (err: any) {
      console.error('Failed to generate test TTS:', err);
      setError(err.response?.data?.detail || err.message || 'Failed to generate test audio');
    } finally {
      setTestingAnimation(false);
    }
  };

  // Cleanup audio on unmount
  useEffect(() => {
    return () => {
      if (testAudioElement) {
        testAudioElement.pause();
        testAudioElement.src = '';
        if (testAudioElement.src.startsWith('blob:')) {
          URL.revokeObjectURL(testAudioElement.src);
        }
      }
    };
  }, [testAudioElement]);

  if (loading && !avatar) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', p: 3 }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box>
      <Paper elevation={0} variant="outlined" sx={{ p: 3, mb: 3 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
          <Box sx={{ width: 4, height: 24, bgcolor: 'primary.main', borderRadius: 1 }} />
          <Typography variant="h6">
            Avatar Configuration
          </Typography>
        </Box>
        
        <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
          Configure visual avatar representation for voice chat
        </Typography>

        {/* Avatar Type Selection */}
        <Grid container spacing={3} sx={{ mb: 3 }}>
          <Grid item xs={12} md={6}>
            <FormControl fullWidth>
              <InputLabel>Avatar Type</InputLabel>
              <Select
                value={avatarType}
                onChange={(e) => setAvatarType(e.target.value as 'live2d' | 'wireframe' | 'visualizer')}
                label="Avatar Type"
              >
                <MenuItem value="wireframe">
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <WireframeIcon fontSize="small" />
                    <Box>
                      <Typography variant="body2">Wireframe</Typography>
                      <Typography variant="caption" color="text.secondary">
                        3D procedural wireframe face
                      </Typography>
                    </Box>
                  </Box>
                </MenuItem>
                <MenuItem value="visualizer">
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <VisualizerIcon fontSize="small" />
                    <Box>
                      <Typography variant="body2">Audio Visualizer</Typography>
                      <Typography variant="caption" color="text.secondary">
                        Dynamic audio-reactive visuals
                      </Typography>
                    </Box>
                  </Box>
                </MenuItem>
                {/* Live2D option hidden until Cubism 3/4 models are available
                <MenuItem value="live2d">
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <AvatarIcon fontSize="small" />
                    <Box>
                      <Typography variant="body2">Live2D</Typography>
                      <Typography variant="caption" color="text.secondary">
                        Animated 2D character model
                      </Typography>
                    </Box>
                  </Box>
                </MenuItem>
                */}
              </Select>
            </FormControl>
          </Grid>

          <Grid item xs={12} md={6}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
              <FormControlLabel
                control={
                  <Switch
                    checked={avatarEnabled}
                    onChange={(e) => setAvatarEnabled(e.target.checked)}
                    disabled={!avatar}
                  />
                }
                label={
                  <Box>
                    <Typography variant="body2">
                      {avatarEnabled ? 'Avatar Enabled' : 'Avatar Disabled'}
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      {!avatar
                        ? 'Create an avatar first to enable it'
                        : avatarEnabled
                          ? 'Shown during voice conversations'
                          : 'Hidden during voice conversations'
                      }
                    </Typography>
                  </Box>
                }
              />
            </Box>
          </Grid>
        </Grid>

        {/* Wireframe Avatar Configuration */}
        {avatarType === 'wireframe' && (
          <>
            <Divider sx={{ my: 3 }} />
            
            <Typography variant="subtitle1" sx={{ mb: 2 }}>
              Wireframe Face Generation
            </Typography>

            <Grid container spacing={3} sx={{ mb: 3 }}>
              {/* Left Column: Controls */}
              <Grid item xs={12} md={6}>
                <Paper sx={{ p: 1.5, bgcolor: 'background.default' }}>
                  <Tabs
                    value={editorTab}
                    onChange={(_, v) => setEditorTab(v)}
                    sx={{ minHeight: 40, mb: 1 }}
                    variant="fullWidth"
                  >
                    <Tab value="quick" label="Quick" sx={{ minHeight: 40 }} />
                    <Tab value="advanced" label="Advanced" sx={{ minHeight: 40 }} />
                  </Tabs>

                  {editorTab === 'quick' && (
                    <Stack spacing={2}>
                      {/* Generation Actions */}
                      <Box>
                        <Typography variant="caption" color="text.secondary" sx={{ mb: 0.5, display: 'block' }}>
                          Generate
                        </Typography>
                        <Grid container spacing={1}>
                          <Grid item xs={6}>
                            <Button
                              variant="contained"
                              fullWidth
                              disabled={generating}
                              onClick={() => {
                                setSeed(null);
                                handleGenerateWireframe(false);
                              }}
                              startIcon={<RandomIcon />}
                              sx={{ height: 40 }}
                            >
                              {generating ? 'Creating...' : 'Random Face'}
                            </Button>
                          </Grid>
                          <Grid item xs={6}>
                            <Button
                              variant="outlined"
                              fullWidth
                              disabled={generating || !avatar}
                              onClick={() => handleGenerateWireframe(seed !== null)}
                              startIcon={<GenerateIcon />}
                              sx={{ height: 40 }}
                            >
                              Apply Changes
                            </Button>
                          </Grid>
                        </Grid>
                      </Box>

                      <Divider />

                      {/* Complexity */}
                      <Box>
                        <Typography variant="caption" color="text.secondary" sx={{ mb: 0.5, display: 'block' }}>
                          Complexity
                        </Typography>
                        <FormControl fullWidth size="small">
                          <Select
                            value={detailLevel}
                            onChange={(e) => setDetailLevel(e.target.value as any)}
                            displayEmpty
                          >
                            <MenuItem value="low">Low - Clean, minimal lines</MenuItem>
                            <MenuItem value="medium">Medium - Balanced detail</MenuItem>
                            <MenuItem value="high">High - Dense wireframe mesh</MenuItem>
                          </Select>
                        </FormControl>
                      </Box>

                      {/* Features */}
                      <Box>
                        <Typography variant="caption" color="text.secondary" sx={{ mb: 0.5, display: 'block' }}>
                          Features
                        </Typography>
                        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                          {[
                            { key: 'hair', label: 'Hair' },
                            { key: 'ears', label: 'Ears' },
                            { key: 'glasses', label: 'Glasses' },
                            { key: 'facial_hair', label: 'Beard' },
                            { key: 'markings', label: 'Markings' },
                          ].map(({ key, label }) => (
                            <GameChip
                              key={key}
                              label={label}
                              size="small"
                              variant={features[key as keyof typeof features] ? 'filled' : 'outlined'}
                              color={features[key as keyof typeof features] ? 'primary' : 'default'}
                              onClick={() => setFeatures(p => ({ ...p, [key]: !p[key as keyof typeof features] }))}
                              sx={{ cursor: 'pointer' }}
                            />
                          ))}
                        </Box>
                      </Box>

                      <Divider />

                      {/* Color Theme */}
                      <Box>
                        <Typography variant="caption" color="text.secondary" sx={{ mb: 0.5, display: 'block' }}>
                          Color Theme
                        </Typography>
                        <Box sx={{ display: 'flex', gap: 0.5, mb: 1.5 }}>
                          {[
                            { key: 'neon_green', color: '#00ff00', label: 'Green' },
                            { key: 'cyan', color: '#00ffff', label: 'Cyan' },
                            { key: 'magenta', color: '#ff00ff', label: 'Magenta' },
                            { key: 'amber', color: '#ff9900', label: 'Amber' },
                            { key: 'mono', color: '#e0e0e0', label: 'Mono' },
                          ].map(({ key, color, label }) => (
                            <GameTooltip key={key} title={label}>
                              <Box
                                onClick={() => applyStylePreset(key as typeof stylePreset)}
                                sx={{
                                  width: 32,
                                  height: 32,
                                  borderRadius: 1,
                                  bgcolor: color,
                                  cursor: 'pointer',
                                  border: stylePreset === key ? '2px solid' : '1px solid',
                                  borderColor: stylePreset === key ? 'primary.main' : 'divider',
                                  boxShadow: stylePreset === key ? `0 0 8px ${color}` : 'none',
                                  transition: 'all 0.2s',
                                  '&:hover': { transform: 'scale(1.1)' },
                                }}
                              />
                            </GameTooltip>
                          ))}
                        </Box>

                        {/* Custom Colors */}
                        <Grid container spacing={1}>
                          <Grid item xs={4}>
                            <Typography variant="caption" color="text.secondary">Line</Typography>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                              <input
                                type="color"
                                value={styleConfig.primaryColor}
                                onChange={(e) => setStyleConfig(p => ({ ...p, primaryColor: e.target.value }))}
                                style={{ width: 32, height: 24, border: 'none', cursor: 'pointer', borderRadius: 4 }}
                              />
                              <Typography variant="caption" sx={{ fontFamily: 'monospace', fontSize: '0.65rem' }}>
                                {styleConfig.primaryColor}
                              </Typography>
                            </Box>
                          </Grid>
                          <Grid item xs={4}>
                            <Typography variant="caption" color="text.secondary">Glow</Typography>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                              <input
                                type="color"
                                value={styleConfig.glowColor}
                                onChange={(e) => setStyleConfig(p => ({ ...p, glowColor: e.target.value }))}
                                style={{ width: 32, height: 24, border: 'none', cursor: 'pointer', borderRadius: 4 }}
                              />
                              <Typography variant="caption" sx={{ fontFamily: 'monospace', fontSize: '0.65rem' }}>
                                {styleConfig.glowColor}
                              </Typography>
                            </Box>
                          </Grid>
                          <Grid item xs={4}>
                            <Typography variant="caption" color="text.secondary">BG</Typography>
                            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                              <input
                                type="color"
                                value={styleConfig.backgroundColor}
                                onChange={(e) => setStyleConfig(p => ({ ...p, backgroundColor: e.target.value }))}
                                style={{ width: 32, height: 24, border: 'none', cursor: 'pointer', borderRadius: 4 }}
                              />
                              <Typography variant="caption" sx={{ fontFamily: 'monospace', fontSize: '0.65rem' }}>
                                {styleConfig.backgroundColor}
                              </Typography>
                            </Box>
                          </Grid>
                        </Grid>

                        {/* Glow Intensity */}
                        <Box sx={{ mt: 1.5 }}>
                          <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                            <Typography variant="caption" color="text.secondary">Glow Intensity</Typography>
                            <Typography variant="caption" sx={{ fontFamily: 'monospace' }}>
                              {Math.round(styleConfig.glowIntensity * 100)}%
                            </Typography>
                          </Box>
                          <Slider
                            size="small"
                            value={styleConfig.glowIntensity}
                            onChange={(_, v) => setStyleConfig(p => ({ ...p, glowIntensity: v as number }))}
                            min={0}
                            max={1}
                            step={0.05}
                            sx={{ py: 0.5 }}
                          />
                        </Box>
                      </Box>

                      {/* Test Avatar */}
                      {avatar && avatar.avatar_config?.face_definition && (
                        <>
                          <Divider />
                          <Box>
                            <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                              Test Avatar
                            </Typography>
                            <Button
                              variant="outlined"
                              fullWidth
                              onClick={handleTestAnimation}
                              disabled={testingAnimation}
                              startIcon={<VolumeUpIcon />}
                              sx={{ height: 40 }}
                            >
                              {testingAnimation ? 'Generating Audio...' : 'Test with Voice'}
                            </Button>
                          </Box>
                        </>
                      )}
                    </Stack>
                  )}

                  {editorTab === 'advanced' && (
                    <Stack spacing={2}>
                      {/* Fine-tune Feature Styles */}
                      <Box>
                        <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                          Feature Styles
                        </Typography>
                        <Grid container spacing={1}>
                          <Grid item xs={6}>
                            <FormControl fullWidth size="small">
                              <InputLabel>Eyes</InputLabel>
                              <Select
                                value={selections.eye_style}
                                label="Eyes"
                                onChange={(e) => setSelections(p => ({ ...p, eye_style: e.target.value }))}
                              >
                                <MenuItem value="auto">Auto</MenuItem>
                                <MenuItem value="simple">Simple</MenuItem>
                                <MenuItem value="varied">Varied</MenuItem>
                                <MenuItem value="complex">Complex</MenuItem>
                              </Select>
                            </FormControl>
                          </Grid>
                          <Grid item xs={6}>
                            <FormControl fullWidth size="small">
                              <InputLabel>Mouth</InputLabel>
                              <Select
                                value={selections.mouth_style}
                                label="Mouth"
                                onChange={(e) => setSelections(p => ({ ...p, mouth_style: e.target.value }))}
                              >
                                <MenuItem value="auto">Auto</MenuItem>
                                <MenuItem value="simple">Simple</MenuItem>
                                <MenuItem value="varied">Varied</MenuItem>
                                <MenuItem value="complex">Complex</MenuItem>
                              </Select>
                            </FormControl>
                          </Grid>
                          <Grid item xs={6}>
                            <FormControl fullWidth size="small">
                              <InputLabel>Hair</InputLabel>
                              <Select
                                value={selections.hair_style}
                                label="Hair"
                                onChange={(e) => setSelections(p => ({ ...p, hair_style: e.target.value }))}
                                disabled={!features.hair}
                              >
                                <MenuItem value="auto">Auto</MenuItem>
                                <MenuItem value="simple">Simple</MenuItem>
                                <MenuItem value="wavy">Wavy</MenuItem>
                                <MenuItem value="complex">Complex</MenuItem>
                              </Select>
                            </FormControl>
                          </Grid>
                          <Grid item xs={6}>
                            <FormControl fullWidth size="small">
                              <InputLabel>Glasses</InputLabel>
                              <Select
                                value={selections.glasses_style}
                                label="Glasses"
                                onChange={(e) => setSelections(p => ({ ...p, glasses_style: e.target.value }))}
                                disabled={!features.glasses}
                              >
                                <MenuItem value="auto">Auto</MenuItem>
                                <MenuItem value="round">Round</MenuItem>
                                <MenuItem value="square">Square</MenuItem>
                                <MenuItem value="aviator">Aviator</MenuItem>
                              </Select>
                            </FormControl>
                          </Grid>
                          <Grid item xs={6}>
                            <FormControl fullWidth size="small">
                              <InputLabel>Beard Style</InputLabel>
                              <Select
                                value={selections.facial_hair_style}
                                label="Beard Style"
                                onChange={(e) => setSelections(p => ({ ...p, facial_hair_style: e.target.value }))}
                                disabled={!features.facial_hair}
                              >
                                <MenuItem value="auto">Auto</MenuItem>
                                <MenuItem value="mustache">Mustache</MenuItem>
                                <MenuItem value="goatee">Goatee</MenuItem>
                                <MenuItem value="beard">Full Beard</MenuItem>
                              </Select>
                            </FormControl>
                          </Grid>
                          <Grid item xs={6}>
                            <FormControl fullWidth size="small">
                              <InputLabel>Markings</InputLabel>
                              <Select
                                value={selections.marking_kind}
                                label="Markings"
                                onChange={(e) => setSelections(p => ({ ...p, marking_kind: e.target.value }))}
                                disabled={!features.markings}
                              >
                                <MenuItem value="auto">Auto</MenuItem>
                                <MenuItem value="scar">Scar</MenuItem>
                                <MenuItem value="cheek_line">Cheek Line</MenuItem>
                                <MenuItem value="beauty_mark">Beauty Mark</MenuItem>
                              </Select>
                            </FormControl>
                          </Grid>
                        </Grid>
                      </Box>

                      <Divider />

                      {/* Randomize Specific Parts */}
                      <Box>
                        <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                          Randomize Part
                        </Typography>
                        <Box sx={{ display: 'flex', gap: 1 }}>
                          <FormControl size="small" sx={{ flex: 1 }}>
                            <Select
                              value={randomizeComponent}
                              onChange={(e) => setRandomizeComponent(e.target.value)}
                              displayEmpty
                            >
                              <MenuItem value="full_face">Entire Face</MenuItem>
                              <MenuItem value="eyes">Eyes Only</MenuItem>
                              <MenuItem value="mouth">Mouth Only</MenuItem>
                              <MenuItem value="nose">Nose Only</MenuItem>
                              <MenuItem value="brows">Eyebrows Only</MenuItem>
                              <MenuItem value="head">Head Shape</MenuItem>
                              <MenuItem value="hair" disabled={!features.hair}>Hair</MenuItem>
                              <MenuItem value="ears" disabled={!features.ears}>Ears</MenuItem>
                              <MenuItem value="glasses" disabled={!features.glasses}>Glasses</MenuItem>
                              <MenuItem value="facial_hair" disabled={!features.facial_hair}>Beard</MenuItem>
                              <MenuItem value="markings" disabled={!features.markings}>Markings</MenuItem>
                            </Select>
                          </FormControl>
                          <Button
                            variant="outlined"
                            onClick={handleRandomize}
                            disabled={generating || !avatar}
                            startIcon={<RefreshIcon />}
                            sx={{ minWidth: 100 }}
                          >
                            {generating ? '...' : 'Shuffle'}
                          </Button>
                        </Box>
                      </Box>

                      <Divider />

                      {/* Face Code - for reproducibility */}
                      <Box>
                        <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                          Face Code
                        </Typography>
                        <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block', fontStyle: 'italic' }}>
                          Save this code to recreate this exact face later
                        </Typography>
                        <Box sx={{ display: 'flex', gap: 1 }}>
                          <TextField
                            size="small"
                            value={seed || ''}
                            onChange={(e) => setSeed(e.target.value ? parseInt(e.target.value) : null)}
                            placeholder="Auto-generated"
                            sx={{ flex: 1 }}
                            InputProps={{
                              endAdornment: seed ? (
                                <InputAdornment position="end">
                                  <GameTooltip title="Copy code">
                                    <IconButton
                                      size="small"
                                      onClick={() => {
                                        navigator.clipboard.writeText(String(seed));
                                        setSuccess('Face code copied!');
                                      }}
                                    >
                                      <CopyIcon fontSize="small" />
                                    </IconButton>
                                  </GameTooltip>
                                </InputAdornment>
                              ) : null,
                            }}
                          />
                          <Button
                            variant="outlined"
                            onClick={() => handleGenerateWireframe(true)}
                            disabled={generating || seed === null}
                            sx={{ minWidth: 100 }}
                          >
                            Restore
                          </Button>
                        </Box>
                      </Box>

                      <Divider />

                      {/* Developer Options */}
                      <Box>
                        <Typography variant="caption" color="text.secondary" sx={{ mb: 0.5, display: 'block' }}>
                          Developer
                        </Typography>
                        <FormControlLabel
                          control={<Switch checked={debugMode} onChange={(e) => setDebugMode(e.target.checked)} size="small" />}
                          label={<Typography variant="caption">Show vertex/edge IDs on hover</Typography>}
                        />
                      </Box>
                    </Stack>
                  )}
                </Paper>
              </Grid>

              {/* Right Column: Preview */}
              <Grid item xs={12} md={6} sx={{ alignSelf: 'flex-start' }}>
                <Box
                  sx={{
                    position: { md: 'sticky' },
                    top: { md: 88 },
                  }}
                >
                  <Paper
                    sx={{
                      p: 1.5,
                      bgcolor: 'background.default',
                      borderRadius: 1,
                      border: 1,
                      borderColor: 'divider',
                      display: 'flex',
                      flexDirection: 'column',
                      width: '100%',
                      minHeight: { xs: 420, md: 560 },
                      height: { xs: 520, md: 'calc(100vh - 280px)' },
                      maxHeight: { md: 880 },
                    }}
                  >
                    <Typography variant="caption" color="text.secondary" sx={{ mb: 1 }}>
                      Preview {testAudioElement ? '(playing)' : '(static)'}
                    </Typography>

                    <Box sx={{ flex: 1, minHeight: 0 }}>
                      {avatar && avatar.avatar_config?.face_definition ? (
                        <WireframeAvatarCanvas
                          key={`avatar-${avatar?.id}-${avatarRefreshTrigger}`}
                          agentId={agentId}
                          ecosystemId={ecosystemId}
                          refreshTrigger={avatarRefreshTrigger}
                          audioElement={testAudioElement || undefined}
                          debugMode={debugMode}
                          fitToContainer
                        />
                      ) : (
                        <Box
                          sx={{
                            height: '100%',
                            borderRadius: 2,
                            border: 1,
                            borderColor: 'divider',
                            borderStyle: 'dashed',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            p: 3,
                          }}
                        >
                          <Typography variant="body2" color="text.secondary" align="center">
                            {generating ? 'Generating wireframe avatar...' : 'Generate a wireframe avatar to see preview'}
                          </Typography>
                        </Box>
                      )}
                    </Box>
                  </Paper>
                </Box>
              </Grid>
            </Grid>

            {/* Current Avatar Status */}
            {avatar && avatar.avatar_config?.face_definition && (
              <Alert severity="success" sx={{ mt: 2 }} icon={false}>
                <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                  <Box>
                    <Typography variant="body2" fontWeight={500}>
                      Wireframe Avatar Active
                    </Typography>
                    <Typography variant="caption" color="text.secondary">
                      Face Code: {avatar.avatar_config.face_definition.identity_seed || 'Random'}
                    </Typography>
                  </Box>
                  {avatar.avatar_config.face_definition.identity_seed && (
                    <GameTooltip title="Copy face code">
                      <IconButton
                        size="small"
                        onClick={() => {
                          navigator.clipboard.writeText(String(avatar.avatar_config.face_definition.identity_seed));
                          setSuccess('Face code copied!');
                        }}
                      >
                        <CopyIcon fontSize="small" />
                      </IconButton>
                    </GameTooltip>
                  )}
                </Box>
              </Alert>
            )}
          </>
        )}

        {/* Live2D Avatar Configuration */}
        {avatarType === 'live2d' && (
          <>
            <Divider sx={{ my: 3 }} />

            <Typography variant="subtitle1" sx={{ mb: 2 }}>
              Live2D Model Selection
            </Typography>

            {availableLive2DModels.length <= 1 && (
              <Alert severity="info" sx={{ mb: 2 }}>
                Limited models available. Only Cubism 3/4 format models (.model3.json) are supported.
                Additional models can be added to the model registry.
              </Alert>
            )}

            <Grid container spacing={3} sx={{ mb: 3 }}>
              {/* Left Column: Controls */}
              <Grid item xs={12} md={6}>
                <Paper sx={{ p: 2, bgcolor: 'background.default' }}>
                  <Stack spacing={2}>
                    {/* Model Selection */}
                    <Box>
                      <Typography variant="caption" color="text.secondary" sx={{ mb: 0.5, display: 'block' }}>
                        Character Model
                      </Typography>
                      <FormControl fullWidth size="small">
                        <Select
                          value={live2dModelId}
                          onChange={(e) => {
                            setLive2dModelId(e.target.value);
                            setLive2dRefreshTrigger(prev => prev + 1);
                          }}
                          displayEmpty
                        >
                          {availableLive2DModels.map((model) => (
                            <MenuItem key={model.id} value={model.id}>
                              <Box>
                                <Typography variant="body2">{model.name}</Typography>
                                <Typography variant="caption" color="text.secondary">
                                  {model.description}
                                </Typography>
                              </Box>
                            </MenuItem>
                          ))}
                        </Select>
                      </FormControl>

                      {/* Model Capabilities */}
                      {live2dModelId && (() => {
                        const model = ModelRegistry.getById(live2dModelId);
                        return model ? (
                          <Box sx={{ mt: 1, display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
                            {model.capabilities.lipSync && (
                              <GameChip label="Lip Sync" size="small" color="success" variant="outlined" />
                            )}
                            {model.capabilities.expressions && (
                              <GameChip label="Expressions" size="small" color="success" variant="outlined" />
                            )}
                            {model.capabilities.physics && (
                              <GameChip label="Physics" size="small" color="info" variant="outlined" />
                            )}
                            <GameChip label={model.style} size="small" variant="outlined" />
                          </Box>
                        ) : null;
                      })()}
                    </Box>

                    <Divider />

                    {/* Display Settings */}
                    <Box>
                      <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                        Display
                      </Typography>

                      {/* Scale Slider */}
                      <Box sx={{ mb: 2 }}>
                        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <Typography variant="caption">Size</Typography>
                          <Typography variant="caption" sx={{ fontFamily: 'monospace' }}>
                            {Math.round(live2dScale * 100)}%
                          </Typography>
                        </Box>
                        <Slider
                          size="small"
                          value={live2dScale}
                          onChange={(_, v) => setLive2dScale(v as number)}
                          onChangeCommitted={() => setLive2dRefreshTrigger(prev => prev + 1)}
                          min={0.5}
                          max={2.0}
                          step={0.1}
                          marks={[
                            { value: 0.5, label: '50%' },
                            { value: 1.0, label: '100%' },
                            { value: 2.0, label: '200%' },
                          ]}
                          sx={{ mt: 0.5 }}
                        />
                      </Box>

                      {/* Background Color */}
                      <Box>
                        <Typography variant="caption">Background</Typography>
                        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 0.5 }}>
                          <input
                            type="color"
                            value={live2dBgColor}
                            onChange={(e) => {
                              setLive2dBgColor(e.target.value);
                              setLive2dRefreshTrigger(prev => prev + 1);
                            }}
                            style={{ width: 40, height: 28, border: 'none', cursor: 'pointer', borderRadius: 4 }}
                          />
                          <Typography variant="caption" sx={{ fontFamily: 'monospace' }}>
                            {live2dBgColor}
                          </Typography>
                        </Box>
                      </Box>
                    </Box>

                    <Divider />

                    {/* Lip Sync Settings */}
                    <Box>
                      <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                        Lip Sync
                      </Typography>

                      {/* Sensitivity Slider */}
                      <Box sx={{ mb: 2 }}>
                        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <Typography variant="caption">Sensitivity</Typography>
                          <Typography variant="caption" sx={{ fontFamily: 'monospace' }}>
                            {live2dLipSyncSensitivity.toFixed(1)}x
                          </Typography>
                        </Box>
                        <Slider
                          size="small"
                          value={live2dLipSyncSensitivity}
                          onChange={(_, v) => setLive2dLipSyncSensitivity(v as number)}
                          min={0.1}
                          max={3.0}
                          step={0.1}
                          marks={[
                            { value: 0.5, label: 'Low' },
                            { value: 1.0, label: 'Normal' },
                            { value: 2.0, label: 'High' },
                          ]}
                          sx={{ mt: 0.5 }}
                        />
                        <Typography variant="caption" color="text.secondary">
                          How much the mouth responds to audio volume
                        </Typography>
                      </Box>

                      {/* Smoothing Slider */}
                      <Box>
                        <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                          <Typography variant="caption">Smoothing</Typography>
                          <Typography variant="caption" sx={{ fontFamily: 'monospace' }}>
                            {Math.round(live2dLipSyncSmoothing * 100)}%
                          </Typography>
                        </Box>
                        <Slider
                          size="small"
                          value={live2dLipSyncSmoothing}
                          onChange={(_, v) => setLive2dLipSyncSmoothing(v as number)}
                          min={0}
                          max={0.9}
                          step={0.1}
                          marks={[
                            { value: 0, label: 'Sharp' },
                            { value: 0.5, label: 'Smooth' },
                            { value: 0.9, label: 'Slow' },
                          ]}
                          sx={{ mt: 0.5 }}
                        />
                        <Typography variant="caption" color="text.secondary">
                          How smoothly mouth movements transition
                        </Typography>
                      </Box>
                    </Box>

                    <Divider />

                    {/* Actions */}
                    <Stack spacing={1}>
                      <Button
                        variant="contained"
                        fullWidth
                        disabled={generating}
                        onClick={async () => {
                          if (!agentId || !ecosystemId) return;
                          setGenerating(true);
                          setError(null);
                          setSuccess(null);

                          try {
                            const newAvatar = await createAvatar(agentId, ecosystemId, {
                              model_url: '',
                              design_type: 'live2d',
                              avatar_config: {
                                avatar_type: 'live2d',
                                live2d: {
                                  modelId: live2dModelId,
                                  scale: live2dScale,
                                  backgroundColor: live2dBgColor,
                                  lipSyncSensitivity: live2dLipSyncSensitivity,
                                  lipSyncSmoothing: live2dLipSyncSmoothing,
                                  idleMotion: { enabled: true },
                                },
                              },
                            });

                            setAvatar(newAvatar);
                            setAvatarEnabled(true);
                            setLive2dRefreshTrigger(prev => prev + 1);
                            setSuccess('Live2D avatar saved!');
                            onAvatarCreated?.();
                          } catch (err: any) {
                            setError(err.response?.data?.detail || err.message || 'Failed to save Live2D avatar');
                          } finally {
                            setGenerating(false);
                          }
                        }}
                        startIcon={<SaveIcon />}
                        sx={{ height: 40 }}
                      >
                        {generating ? 'Saving...' : avatar?.avatar_config?.avatar_type === 'live2d' ? 'Save Changes' : 'Create Avatar'}
                      </Button>

                      {/* Test Avatar */}
                      {avatar && avatar.avatar_config?.avatar_type === 'live2d' && (
                        <>
                          <Divider />
                          <Box>
                            <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                              Test Avatar
                            </Typography>
                            <Button
                              variant="outlined"
                              fullWidth
                              disabled={live2dTestingAnimation}
                              onClick={async () => {
                                if (!agentId || !ecosystemId) return;
                                setLive2dTestingAnimation(true);
                                setError(null);

                                try {
                                  const audioBlob = await generateTestTTS(agentId, ecosystemId, "Hello! This is what I sound like.");
                                  const mp3Blob = audioBlob.type === 'audio/mpeg' ? audioBlob : new Blob([audioBlob], { type: 'audio/mpeg' });
                                  const audioURL = URL.createObjectURL(mp3Blob);

                                  if (live2dTestAudioElement) {
                                    live2dTestAudioElement.pause();
                                    if (live2dTestAudioElement.src.startsWith('blob:')) {
                                      URL.revokeObjectURL(live2dTestAudioElement.src);
                                    }
                                  }

                                  const audio = new Audio(audioURL);
                                  audio.addEventListener('ended', () => URL.revokeObjectURL(audioURL));
                                  audio.addEventListener('error', () => {
                                    setError('Failed to play audio');
                                    URL.revokeObjectURL(audioURL);
                                  });

                                  // Set audio element FIRST, wait for state update, then play
                                  setLive2dTestAudioElement(audio);
                                  // Small delay to ensure React state update propagates to Live2D component
                                  await new Promise(resolve => setTimeout(resolve, 100));
                                  await audio.play();
                                  setSuccess('Playing test audio...');
                                } catch (err: any) {
                                  console.error('Live2D TTS test failed:', err);
                                  setError(err.response?.data?.detail || err.message || 'TTS failed. Configure voice in agent settings.');
                                } finally {
                                  setLive2dTestingAnimation(false);
                                }
                              }}
                              startIcon={<VolumeUpIcon />}
                              sx={{ height: 40 }}
                            >
                              {live2dTestingAnimation ? 'Generating Audio...' : 'Test with Voice'}
                            </Button>
                          </Box>
                        </>
                      )}
                    </Stack>
                  </Stack>
                </Paper>
              </Grid>

              {/* Right Column: Preview */}
              <Grid item xs={12} md={6} sx={{ alignSelf: 'flex-start' }}>
                <Box sx={{ position: { md: 'sticky' }, top: { md: 88 } }}>
                  <Paper
                    sx={{
                      p: 1.5,
                      bgcolor: 'background.default',
                      borderRadius: 1,
                      border: 1,
                      borderColor: 'divider',
                      display: 'flex',
                      flexDirection: 'column',
                      width: '100%',
                      minHeight: { xs: 420, md: 560 },
                      height: { xs: 520, md: 'calc(100vh - 280px)' },
                      maxHeight: { md: 880 },
                    }}
                  >
                    <Typography variant="caption" color="text.secondary" sx={{ mb: 1 }}>
                      Preview {live2dTestAudioElement ? '(playing)' : '(static)'}
                    </Typography>

                    <Box sx={{ flex: 1, minHeight: 0 }}>
                      <Live2DAvatarCanvas
                        key={`live2d-preview-${live2dModelId}-${live2dRefreshTrigger}`}
                        agentId={agentId}
                        ecosystemId={ecosystemId}
                        audioElement={live2dTestAudioElement || undefined}
                        refreshTrigger={live2dRefreshTrigger}
                        debugMode={debugMode}
                        fitToContainer
                        avatarConfig={{
                          avatar_type: 'live2d',
                          live2d: {
                            modelId: live2dModelId,
                            scale: live2dScale,
                            backgroundColor: live2dBgColor,
                            lipSyncSensitivity: live2dLipSyncSensitivity,
                            lipSyncSmoothing: live2dLipSyncSmoothing,
                            idleMotion: { enabled: true },
                          },
                        }}
                      />
                    </Box>
                  </Paper>
                </Box>
              </Grid>
            </Grid>

            {/* Current Live2D Avatar Status */}
            {avatar && avatar.avatar_config?.avatar_type === 'live2d' && (
              <Alert severity="success" sx={{ mt: 2 }} icon={false}>
                <Typography variant="body2" fontWeight={500}>
                  Live2D Avatar Active
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  Model: {(() => {
                    const model = ModelRegistry.getById(avatar.avatar_config?.live2d?.modelId || '');
                    return model?.name || avatar.avatar_config?.live2d?.modelId || 'Default';
                  })()}
                </Typography>
              </Alert>
            )}
          </>
        )}

        {/* Audio Visualizer Configuration */}
        {avatarType === 'visualizer' && (
          <>
            <Divider sx={{ my: 3 }} />

            <Typography variant="subtitle1" sx={{ mb: 2 }}>
              Audio Visualizer Configuration
            </Typography>

            <Grid container spacing={3} sx={{ mb: 3 }}>
              {/* Left Column: Controls */}
              <Grid item xs={12} md={6}>
                <Paper sx={{ p: 2, bgcolor: 'background.default' }}>
                  <Stack spacing={2}>
                    {/* Visualizer Style Selection */}
                    <Box>
                      <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                        Visualizer Style
                      </Typography>

                      {/* Type chips for quick selection */}
                      <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mb: 2 }}>
                        {[
                          { type: 'bars', label: 'Bars', desc: 'Classic frequency bars' },
                          { type: 'waveform', label: 'Wave', desc: 'Audio waveform' },
                          { type: 'radial', label: 'Radial', desc: 'Circular display' },
                          { type: 'orb', label: 'Orb', desc: 'Energy sphere' },
                          { type: 'neural', label: 'Neural', desc: 'Network nodes' },
                          { type: 'particles', label: 'Particles', desc: 'Floating dots' },
                          { type: 'spectrum', label: 'Spectrum', desc: 'Frequency bands' },
                          { type: 'blocks', label: 'Blocks', desc: 'Grid blocks' },
                        ].map(({ type, label }) => (
                          <GameChip
                            key={type}
                            label={label}
                            size="small"
                            variant={visualizerType === type ? 'filled' : 'outlined'}
                            color={visualizerType === type ? 'primary' : 'default'}
                            onClick={() => {
                              setVisualizerType(type);
                              const defaultPreset = presetsData?.presets?.find(
                                p => p.visualizer_type === type && p.is_default
                              ) || presetsData?.presets?.find(p => p.visualizer_type === type);
                              if (defaultPreset) {
                                setVisualizerPresetId(defaultPreset.id);
                              }
                              setVisualizerRefreshTrigger(prev => prev + 1);
                            }}
                            sx={{ cursor: 'pointer' }}
                          />
                        ))}
                      </Box>

                      {/* Preset selector for selected type */}
                      <FormControl fullWidth size="small">
                        <InputLabel>Preset</InputLabel>
                        <Select
                          value={visualizerPresetId || ''}
                          onChange={(e) => {
                            const id = e.target.value as number;
                            setVisualizerPresetId(id);
                            const preset = presetsData?.presets?.find(p => p.id === id);
                            if (preset) {
                              setVisualizerType(preset.visualizer_type);
                            }
                            setVisualizerRefreshTrigger(prev => prev + 1);
                          }}
                          label="Preset"
                          disabled={presetsLoading}
                        >
                          {presetsData?.presets
                            ?.filter(p => p.visualizer_type === visualizerType)
                            .map((preset) => (
                              <MenuItem key={preset.id} value={preset.id}>
                                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, width: '100%' }}>
                                  <Box sx={{ flex: 1 }}>
                                    <Typography variant="body2">{preset.name}</Typography>
                                    {preset.description && (
                                      <Typography variant="caption" color="text.secondary">
                                        {preset.description}
                                      </Typography>
                                    )}
                                  </Box>
                                  {preset.is_default && (
                                    <GameChip label="Default" size="small" color="primary" variant="outlined" />
                                  )}
                                </Box>
                              </MenuItem>
                            ))}
                          {presetsData?.presets?.filter(p => p.visualizer_type === visualizerType).length === 0 && (
                            <MenuItem disabled>
                              <Typography variant="body2" color="text.secondary">
                                No presets for this type
                              </Typography>
                            </MenuItem>
                          )}
                        </Select>
                      </FormControl>
                    </Box>

                    <Divider />

                    {/* Actions */}
                    <Stack spacing={1}>
                      <Button
                        variant="contained"
                        fullWidth
                        disabled={generating || !visualizerPresetId}
                        onClick={async () => {
                          if (!agentId || !ecosystemId || !visualizerPresetId) return;
                          setGenerating(true);
                          setError(null);
                          setSuccess(null);

                          try {
                            const preset = presetsData?.presets?.find(p => p.id === visualizerPresetId);
                            const newAvatar = await createAvatar(agentId, ecosystemId, {
                              model_url: '',
                              design_type: 'visualizer',
                              avatar_config: {
                                avatar_type: 'visualizer',
                                visualizer: {
                                  presetId: visualizerPresetId,
                                  presetSlug: preset?.slug,
                                  visualizerType: visualizerType,
                                  config: preset?.config || {},
                                },
                              },
                            });

                            setAvatar(newAvatar);
                            setAvatarEnabled(true);
                            setVisualizerRefreshTrigger(prev => prev + 1);
                            setSuccess('Visualizer saved!');
                            onAvatarCreated?.();
                          } catch (err: any) {
                            setError(err.response?.data?.detail || err.message || 'Failed to save visualizer');
                          } finally {
                            setGenerating(false);
                          }
                        }}
                        startIcon={<SaveIcon />}
                        sx={{ height: 40 }}
                      >
                        {generating ? 'Saving...' : avatar?.avatar_config?.avatar_type === 'visualizer' ? 'Save Changes' : 'Create Avatar'}
                      </Button>
                    </Stack>

                    <Divider />

                    {/* Test Avatar */}
                    <Box>
                      <Typography variant="caption" color="text.secondary" sx={{ mb: 1, display: 'block' }}>
                        Test Avatar
                      </Typography>
                      <Stack spacing={1}>
                        {/* Demo mode - uses microphone for live audio */}
                        <Button
                          variant={visualizerUseMicrophone ? 'contained' : 'outlined'}
                          color={visualizerUseMicrophone ? 'secondary' : 'primary'}
                          fullWidth
                          onClick={() => {
                            if (visualizerUseMicrophone) {
                              // Stop microphone mode
                              setVisualizerUseMicrophone(false);
                            setSuccess(null);
                          } else {
                            // Start microphone mode - the AudioVisualizer will handle mic access
                            setVisualizerUseMicrophone(true);
                            setVisualizerTestAudioElement(null); // Clear any TTS audio
                            setSuccess('Microphone mode active - speak or play music!');
                          }
                        }}
                        startIcon={<VolumeUpIcon />}
                        sx={{ height: 40 }}
                      >
                        {visualizerUseMicrophone ? 'Stop Microphone' : 'Demo with Microphone'}
                      </Button>

                      {avatar && avatar.avatar_config?.avatar_type === 'visualizer' && (
                        <Button
                          variant="outlined"
                          fullWidth
                          disabled={visualizerTestingAnimation}
                          onClick={async () => {
                            if (!agentId || !ecosystemId) return;
                            setVisualizerTestingAnimation(true);
                            setError(null);

                            try {
                              const audioBlob = await generateTestTTS(agentId, ecosystemId, "Hello! This is what I sound like.");
                              const mp3Blob = audioBlob.type === 'audio/mpeg' ? audioBlob : new Blob([audioBlob], { type: 'audio/mpeg' });
                              const audioURL = URL.createObjectURL(mp3Blob);

                              if (visualizerTestAudioElement) {
                                visualizerTestAudioElement.pause();
                                if (visualizerTestAudioElement.src.startsWith('blob:')) {
                                  URL.revokeObjectURL(visualizerTestAudioElement.src);
                                }
                              }

                              const audio = new Audio(audioURL);
                              audio.addEventListener('ended', () => URL.revokeObjectURL(audioURL));
                              audio.addEventListener('error', () => {
                                setError('Failed to play audio');
                                URL.revokeObjectURL(audioURL);
                              });

                              // Set audio element FIRST, wait for state update, then play
                              setVisualizerTestAudioElement(audio);
                              // Small delay to ensure React state update propagates
                              await new Promise(resolve => setTimeout(resolve, 100));
                              await audio.play();
                              setSuccess('Playing test audio...');
                            } catch (err: any) {
                              console.error('TTS test failed:', err);
                              setError(err.response?.data?.detail || err.message || 'TTS failed. Configure voice settings or use Demo mode.');
                            } finally {
                              setVisualizerTestingAnimation(false);
                            }
                          }}
                          startIcon={<VolumeUpIcon />}
                          sx={{ height: 40 }}
                        >
                          {visualizerTestingAnimation ? 'Generating Audio...' : 'Test with Voice'}
                        </Button>
                      )}
                      </Stack>
                    </Box>
                  </Stack>
                </Paper>
              </Grid>

              {/* Right Column: Preview */}
              <Grid item xs={12} md={6} sx={{ alignSelf: 'flex-start' }}>
                <Box sx={{ position: { md: 'sticky' }, top: { md: 88 } }}>
                  <Paper
                    sx={{
                      p: 1.5,
                      bgcolor: 'background.default',
                      borderRadius: 1,
                      border: 1,
                      borderColor: 'divider',
                      display: 'flex',
                      flexDirection: 'column',
                      width: '100%',
                      minHeight: { xs: 420, md: 560 },
                      height: { xs: 520, md: 'calc(100vh - 280px)' },
                      maxHeight: { md: 880 },
                    }}
                  >
                    <Typography variant="caption" color="text.secondary" sx={{ mb: 1 }}>
                      Preview {visualizerUseMicrophone ? '(microphone)' : visualizerTestAudioElement ? '(playing)' : '(static)'}
                    </Typography>

                    <Box sx={{ flex: 1, minHeight: 0, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      {visualizerPresetId && presetsData?.presets ? (() => {
                        const preset = presetsData.presets.find(p => p.id === visualizerPresetId);
                        if (!preset?.config) {
                          return (
                            <Typography variant="body2" color="text.secondary">
                              Select a preset to preview
                            </Typography>
                          );
                        }
                        return (
                          <AudioVisualizer
                            key={`visualizer-preview-${visualizerPresetId}-${visualizerRefreshTrigger}-${visualizerUseMicrophone}`}
                            config={preset.config as VisualizerConfig}
                            audioElement={visualizerUseMicrophone ? undefined : visualizerTestAudioElement}
                            useMicrophone={visualizerUseMicrophone}
                            style={{ width: '100%', height: '100%' }}
                          />
                        );
                      })() : (
                        <Box
                          sx={{
                            height: '100%',
                            width: '100%',
                            borderRadius: 2,
                            border: 1,
                            borderColor: 'divider',
                            borderStyle: 'dashed',
                            display: 'flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            p: 3,
                          }}
                        >
                          <Typography variant="body2" color="text.secondary" align="center">
                            {presetsLoading ? 'Loading presets...' : 'Select a visualizer preset to see preview'}
                          </Typography>
                        </Box>
                      )}
                    </Box>
                  </Paper>
                </Box>
              </Grid>
            </Grid>

            {/* Current Visualizer Status */}
            {avatar && avatar.avatar_config?.avatar_type === 'visualizer' && (
              <Alert severity="success" sx={{ mt: 2 }} icon={false}>
                <Typography variant="body2" fontWeight={500}>
                  Audio Visualizer Active
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  Style: {(avatar.avatar_config as any)?.visualizer?.visualizerType || 'bars'} |
                  Preset: {(avatar.avatar_config as any)?.visualizer?.presetSlug || 'custom'}
                </Typography>
              </Alert>
            )}
          </>
        )}

        {/* Error/Success Messages */}
        {error && (
          <Alert severity="error" sx={{ mt: 2 }} onClose={() => setError(null)}>
            {error}
          </Alert>
        )}

        {success && (
          <Alert severity="success" sx={{ mt: 2 }} onClose={() => setSuccess(null)}>
            {success}
          </Alert>
        )}

      </Paper>
    </Box>
  );
}

