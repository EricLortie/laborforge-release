import React, { useCallback, useEffect, useRef, useState } from 'react'
import FullscreenIcon from '@mui/icons-material/Fullscreen'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import PauseIcon from '@mui/icons-material/Pause'
import PlayIcon from '@mui/icons-material/PlayArrow'
import RefreshIcon from '@mui/icons-material/Refresh'
import VolumeIcon from '@mui/icons-material/VolumeUp'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Slider,
  Switch,
  Typography
} from '@mui/material'
import { useAudioAnalyzer } from '../../hooks/useAudioAnalyzer'
import { useFeaturedVisualizerPresets, useVisualizerPresets } from '../../hooks/useVisualizerPresets'
import { COLOR_SCHEMES, createDefaultVisualizerConfig } from '../../types/audioVisualizer'
import type { VisualizerColorScheme, VisualizerConfig, VisualizerReactivity, VisualizerType } from '../../types/audioVisualizer'
import { AudioVisualizer } from './AudioVisualizer'
import { GameChip, GameTooltip } from '../game'
/**
 * AudioVisualizerDemo - Interactive Demo Component
 *
 * Showcases all visualizer types with controls and audio input options.
 * Useful for testing and selecting visualizer configurations.
 */

// =============================================================================
// Types
// =============================================================================

interface AudioVisualizerDemoProps {
  /** Initial visualizer type */
  initialType?: VisualizerType;
  /** Initial color scheme */
  initialColorScheme?: VisualizerColorScheme;
  /** Show preset selector */
  showPresets?: boolean;
  /** Show controls panel */
  showControls?: boolean;
  /** Fixed dimensions (otherwise responsive) */
  width?: number;
  height?: number;
  /** CSS class name */
  className?: string;
}

// =============================================================================
// Demo Component
// =============================================================================

export const AudioVisualizerDemo: React.FC<AudioVisualizerDemoProps> = ({
  initialType = 'bars',
  initialColorScheme = 'neon_green',
  showPresets = true,
  showControls = true,
  width,
  height,
  className,
}) => {
  // State
  const [config, setConfig] = useState<VisualizerConfig>(() =>
    createDefaultVisualizerConfig(initialType, initialColorScheme)
  );
  const [useMicrophone, setUseMicrophone] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [volume, setVolume] = useState(0.7);
  const [beatCount, setBeatCount] = useState(0);

  // Refs
  const audioRef = useRef<HTMLAudioElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // Queries
  const { data: presetsData, isLoading: presetsLoading } = useVisualizerPresets({
    featured_only: false,
    limit: 100,
  });

  // Audio analyzer for microphone
  const {
    audioData: micAudioData,
    connectMicrophone,
    disconnect: disconnectMic,
    isAnalyzing: isMicAnalyzing,
    error: micError,
  } = useAudioAnalyzer({
    fftSize: config.fft_size,
    smoothingTimeConstant: config.smoothing_time,
    enableBeatDetection: true,
  });

  // Handle microphone toggle
  const handleMicToggle = useCallback(() => {
    if (useMicrophone) {
      disconnectMic();
      setUseMicrophone(false);
    } else {
      connectMicrophone();
      setUseMicrophone(true);
      // Stop any playing audio
      if (audioRef.current) {
        audioRef.current.pause();
        setIsPlaying(false);
      }
    }
  }, [useMicrophone, connectMicrophone, disconnectMic]);

  // Handle audio playback
  const handlePlayPause = useCallback(() => {
    if (!audioRef.current) return;

    if (isPlaying) {
      audioRef.current.pause();
    } else {
      // Stop microphone if active
      if (useMicrophone) {
        disconnectMic();
        setUseMicrophone(false);
      }
      audioRef.current.play();
    }
    setIsPlaying(!isPlaying);
  }, [isPlaying, useMicrophone, disconnectMic]);

  // Handle volume change
  const handleVolumeChange = useCallback((_: Event, value: number | number[]) => {
    const vol = value as number;
    setVolume(vol);
    if (audioRef.current) {
      audioRef.current.volume = vol;
    }
  }, []);

  // Handle type change
  const handleTypeChange = useCallback((type: VisualizerType) => {
    setConfig((prev) => ({
      ...createDefaultVisualizerConfig(type, prev.colors.scheme),
      colors: prev.colors,
      reactivity: prev.reactivity,
      width: prev.width,
      height: prev.height,
      fps: prev.fps,
    }));
  }, []);

  // Handle color scheme change
  const handleColorSchemeChange = useCallback((scheme: VisualizerColorScheme) => {
    setConfig((prev) => ({
      ...prev,
      colors: { ...COLOR_SCHEMES[scheme] },
    }));
  }, []);

  // Handle reactivity change
  const handleReactivityChange = useCallback((reactivity: VisualizerReactivity) => {
    setConfig((prev) => ({ ...prev, reactivity }));
  }, []);

  // Handle preset selection
  const handlePresetSelect = useCallback((presetConfig: VisualizerConfig) => {
    setConfig(presetConfig);
  }, []);

  // Handle beat detection
  const handleBeat = useCallback(() => {
    setBeatCount((c) => c + 1);
  }, []);

  // Handle fullscreen
  const handleFullscreen = useCallback(() => {
    if (containerRef.current) {
      if (document.fullscreenElement) {
        document.exitFullscreen();
      } else {
        containerRef.current.requestFullscreen();
      }
    }
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      disconnectMic();
    };
  }, [disconnectMic]);

  // Visualizer dimensions
  const vizWidth = width || 400;
  const vizHeight = height || 250;

  return (
    <Paper
      ref={containerRef}
      elevation={3}
      className={className}
      sx={{
        p: 2,
        bgcolor: 'background.paper',
        borderRadius: 2,
        overflow: 'hidden',
      }}
    >
      {/* Header */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', mb: 2 }}>
        <Typography variant="h6" component="h2">
          Audio Visualizer Demo
        </Typography>
        <Box sx={{ display: 'flex', gap: 1, alignItems: 'center' }}>
          <GameChip label={`Beats: ${beatCount}`} size="small" color="secondary" />
          <GameTooltip title="Fullscreen">
            <IconButton size="small" onClick={handleFullscreen}>
              <FullscreenIcon />
            </IconButton>
          </GameTooltip>
        </Box>
      </Box>

      {/* Visualizer Display */}
      <Box
        sx={{
          display: 'flex',
          justifyContent: 'center',
          alignItems: 'center',
          mb: 2,
          borderRadius: 1,
          overflow: 'hidden',
          bgcolor: 'black',
        }}
      >
        <AudioVisualizer
          config={{ ...config, width: vizWidth, height: vizHeight }}
          audioElement={!useMicrophone ? audioRef.current : undefined}
          audioData={useMicrophone ? micAudioData : undefined}
          onBeat={handleBeat}
        />
      </Box>

      {/* Audio Source Controls */}
      <Box sx={{ display: 'flex', gap: 2, mb: 2, alignItems: 'center', flexWrap: 'wrap' }}>
        {/* Hidden audio element for demo audio */}
        <audio
          ref={audioRef}
          src="/audio/demo-track.mp3"
          loop
          onPlay={() => setIsPlaying(true)}
          onPause={() => setIsPlaying(false)}
          onError={() => {
            // No demo track available - that's fine
          }}
        />

        {/* Microphone toggle */}
        <GameTooltip title={useMicrophone ? 'Disable Microphone' : 'Enable Microphone'}>
          <Button
            variant={useMicrophone ? 'contained' : 'outlined'}
            color={useMicrophone ? 'primary' : 'inherit'}
            startIcon={useMicrophone ? <MicIcon /> : <MicOffIcon />}
            onClick={handleMicToggle}
            size="small"
          >
            {useMicrophone ? 'Mic On' : 'Mic Off'}
          </Button>
        </GameTooltip>

        {/* Play/Pause for demo audio */}
        <GameTooltip title={isPlaying ? 'Pause Demo Audio' : 'Play Demo Audio'}>
          <span>
            <IconButton
              onClick={handlePlayPause}
              disabled={useMicrophone}
              color="primary"
              size="small"
            >
              {isPlaying ? <PauseIcon /> : <PlayIcon />}
            </IconButton>
          </span>
        </GameTooltip>

        {/* Volume slider */}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 150 }}>
          <VolumeIcon fontSize="small" color="action" />
          <Slider
            value={volume}
            onChange={handleVolumeChange}
            min={0}
            max={1}
            step={0.05}
            size="small"
            disabled={useMicrophone}
          />
        </Box>

        {micError && (
          <Alert severity="error" sx={{ py: 0, px: 1 }}>
            {micError}
          </Alert>
        )}
      </Box>

      {/* Controls Panel */}
      {showControls && (
        <Grid container spacing={2} sx={{ mb: 2 }}>
          {/* Visualizer Type */}
          <Grid item xs={12} sm={6} md={3}>
            <FormControl fullWidth size="small">
              <InputLabel>Type</InputLabel>
              <Select
                value={config.type}
                label="Type"
                onChange={(e) => handleTypeChange(e.target.value as VisualizerType)}
              >
                <MenuItem value="bars">Bars</MenuItem>
                <MenuItem value="waveform">Waveform</MenuItem>
                <MenuItem value="radial">Radial</MenuItem>
                <MenuItem value="orb">Orb</MenuItem>
                <MenuItem value="neural">Neural</MenuItem>
                <MenuItem value="particles">Particles</MenuItem>
                <MenuItem value="spectrum">Spectrum</MenuItem>
                <MenuItem value="blocks">Blocks</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          {/* Color Scheme */}
          <Grid item xs={12} sm={6} md={3}>
            <FormControl fullWidth size="small">
              <InputLabel>Color Scheme</InputLabel>
              <Select
                value={config.colors.scheme}
                label="Color Scheme"
                onChange={(e) => handleColorSchemeChange(e.target.value as VisualizerColorScheme)}
              >
                <MenuItem value="neon_green">Neon Green</MenuItem>
                <MenuItem value="cyberpunk">Cyberpunk</MenuItem>
                <MenuItem value="sunset">Sunset</MenuItem>
                <MenuItem value="ocean">Ocean</MenuItem>
                <MenuItem value="monochrome">Monochrome</MenuItem>
                <MenuItem value="rainbow">Rainbow</MenuItem>
                <MenuItem value="fire">Fire</MenuItem>
                <MenuItem value="ice">Ice</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          {/* Reactivity */}
          <Grid item xs={12} sm={6} md={3}>
            <FormControl fullWidth size="small">
              <InputLabel>Reactivity</InputLabel>
              <Select
                value={config.reactivity}
                label="Reactivity"
                onChange={(e) => handleReactivityChange(e.target.value as VisualizerReactivity)}
              >
                <MenuItem value="subtle">Subtle</MenuItem>
                <MenuItem value="normal">Normal</MenuItem>
                <MenuItem value="intense">Intense</MenuItem>
                <MenuItem value="chaotic">Chaotic</MenuItem>
              </Select>
            </FormControl>
          </Grid>

          {/* FPS */}
          <Grid item xs={12} sm={6} md={3}>
            <Box sx={{ px: 1 }}>
              <Typography variant="caption" gutterBottom>
                FPS: {config.fps}
              </Typography>
              <Slider
                value={config.fps}
                onChange={(_, v) => setConfig((prev) => ({ ...prev, fps: v as number }))}
                min={15}
                max={120}
                step={5}
                size="small"
              />
            </Box>
          </Grid>
        </Grid>
      )}

      {/* Preset Gallery */}
      {showPresets && (
        <Box>
          <Typography variant="subtitle2" gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            Presets
            {presetsLoading && <CircularProgress size={14} />}
          </Typography>
          <Box
            sx={{
              display: 'flex',
              gap: 1,
              flexWrap: 'wrap',
              maxHeight: 120,
              overflowY: 'auto',
            }}
          >
            {presetsData?.presets.map((preset) => (
              <GameChip
                key={preset.id}
                label={preset.name}
                size="small"
                variant={
                  config.name === preset.config.name ? 'filled' : 'outlined'
                }
                color={preset.is_featured ? 'primary' : 'default'}
                onClick={() => handlePresetSelect(preset.config)}
                sx={{ cursor: 'pointer' }}
              />
            ))}
          </Box>
        </Box>
      )}
    </Paper>
  );
};

export default AudioVisualizerDemo;
