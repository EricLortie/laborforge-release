import React, { useEffect, useState } from 'react'
import ErrorIcon from '@mui/icons-material/Error'
import MusicIcon from '@mui/icons-material/MusicNote'
import MusicOffIcon from '@mui/icons-material/MusicOff'
import ListenersIcon from '@mui/icons-material/People'
import SettingsIcon from '@mui/icons-material/Settings'
import MuteIcon from '@mui/icons-material/VolumeMute'
import VolumeIcon from '@mui/icons-material/VolumeUp'
import {
  Box,
  CircularProgress,
  Collapse,
  IconButton,
  Slider,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { AnimatePresence, motion } from 'framer-motion'
import { api } from '../../api'
import { useAmbientMusic } from '../../contexts/AmbientMusicContext'
import {
  createDefaultVisualizerConfig,
  type VisualizerColorScheme,
  type VisualizerConfig,
  type VisualizerType
} from '../../types/audioVisualizer'
import { GameCard } from '../game/GameCard'
import { AudioVisualizer } from '../visualizer/AudioVisualizer'
import { GameTooltip } from '../game'
/**
 * AmbientMusicWidget - Compact music control with visualizer.
 *
 * Uses existing AudioVisualizer component and shared music context.
 */

interface AmbientMusicWidgetProps {
  scope: 'platform' | 'ecosystem' | 'agent';
  scopeId?: number;
  position?: 'fixed' | 'inline';
  visualizerType?: VisualizerType;
  colorScheme?: VisualizerColorScheme;
  autoStart?: boolean;
  showListenerCount?: boolean;
  compact?: boolean;
}

/**
 * Provider availability for the music feature.
 *
 * The widget is a persistent floating overlay on public ecosystem / status
 * surfaces. Rendering it before knowing whether the music provider can
 * actually stream anything led to a "Not connected" CTA permanently
 * covering content on tenants that don't have a music provider configured.
 *
 * Gating on `/api/music/provider/status` matches the platform's
 * "feature is available when configured" contract: the widget only mounts
 * when the active provider reports `configured=true` (or accepts mock_mode
 * so dev stacks without real credentials still see the widget). Mounts on
 * the server-decided default scope; the scopeId is passed through so the
 * backend can return per-ecosystem config if it differs in the future.
 */
function useMusicProviderAvailable(ecosystemId: number | undefined): {
  available: boolean
  isLoading: boolean
} {
  const { data, isLoading } = useQuery({
    queryKey: ['music-provider-status', ecosystemId ?? null],
    queryFn: async () => {
      try {
        const headers: Record<string, string> = {}
        if (ecosystemId !== undefined) headers['X-Ecosystem-ID'] = String(ecosystemId)
        const res = await api.get('/api/music/provider/status', { headers })
        return res.data as { configured?: boolean; mock_mode?: boolean }
      } catch {
        return { configured: false, mock_mode: false }
      }
    },
    // Music provider config rarely changes mid-session; cache for 5 min.
    staleTime: 5 * 60 * 1000,
    gcTime: 10 * 60 * 1000,
    retry: 1,
  })

  const available = Boolean(data?.configured) || Boolean(data?.mock_mode)
  return { available, isLoading }
}

export const AmbientMusicWidget: React.FC<AmbientMusicWidgetProps> = ({
  scope,
  scopeId,
  position = 'fixed',
  visualizerType = 'bars',
  colorScheme = 'neon_green',
  autoStart = false,
  showListenerCount = true,
  compact = false,
}) => {
  const { available, isLoading: providerLoading } = useMusicProviderAvailable(scopeId)
  const {
    session,
    isPlaying,
    isConnected,
    error,
    analyserNode,
    volume,
    setVolume,
    joinSession,
    leaveSession,
  } = useAmbientMusic();

  const [showSettings, setShowSettings] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [prevVolume, setPrevVolume] = useState(0.5);
  const [isConnecting, setIsConnecting] = useState(false);

  // Auto-start if requested. MUST sit above the gating early-returns below —
  // if the provider-status query flips `providerLoading` from true to false,
  // the early return goes away and any hook placed below it would change the
  // hook count between renders ("Rendered more hooks than during the previous
  // render."). The effect's own body still no-ops when conditions aren't met.
  useEffect(() => {
    if (!available || providerLoading) return;
    if (autoStart && !isPlaying && !isConnecting) {
      setIsConnecting(true);
      joinSession(scope, scopeId)
        .catch(() => {})
        .finally(() => setIsConnecting(false));
    }
  }, [autoStart, isPlaying, isConnecting, joinSession, scope, scopeId, available, providerLoading]);

  // Don't render anything until we know whether the provider is even available.
  // This avoids a brief flash of the widget on tenants where it'll disappear
  // anyway and avoids occluding hero content on public ecosystem pages that
  // don't have a music provider wired up. Once a user has an active session
  // (e.g. they navigated here from a page that started music), we keep the
  // widget visible regardless so they can mute / leave.
  if (providerLoading) return null
  if (!available && !session && !isPlaying) return null

  const togglePlay = async () => {
    if (isPlaying) {
      leaveSession();
    } else {
      setIsConnecting(true);
      try {
        await joinSession(scope, scopeId);
      } catch {
        // Error handled by context
      } finally {
        setIsConnecting(false);
      }
    }
  };

  const toggleMute = () => {
    if (isMuted) {
      setVolume(prevVolume);
      setIsMuted(false);
    } else {
      setPrevVolume(volume);
      setVolume(0);
      setIsMuted(true);
    }
  };

  // Create a proper visualizer config using the helper
  const visualizerConfig: VisualizerConfig = {
    ...createDefaultVisualizerConfig(visualizerType, colorScheme),
    width: compact ? 60 : 80,
    height: compact ? 24 : 32,
  };

  const containerStyle =
    position === 'fixed'
      ? {
          position: 'fixed' as const,
          bottom: 16,
          right: 16,
          zIndex: 1000,
        }
      : {};

  return (
    <GameCard sx={{ ...containerStyle, width: showSettings ? 280 : 'auto' }}>
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, p: 1 }}>
        {/* Play/Stop button */}
        <GameTooltip
          title={
            isPlaying
              ? 'Stop ambient music'
              : error
              ? error
              : 'Start ambient music'
          }
        >
          <span>
            <IconButton
              onClick={togglePlay}
              size="small"
              disabled={isConnecting}
              sx={{
                color: error
                  ? 'error.main'
                  : isPlaying
                  ? 'var(--game-primary)'
                  : 'var(--game-text-secondary)',
              }}
            >
              {isConnecting ? (
                <CircularProgress size={20} />
              ) : error ? (
                <ErrorIcon />
              ) : isPlaying ? (
                <MusicIcon />
              ) : (
                <MusicOffIcon />
              )}
            </IconButton>
          </span>
        </GameTooltip>

        {/* Visualizer - uses existing component */}
        <AnimatePresence>
          {isPlaying && isConnected && analyserNode && (
            <motion.div
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: compact ? 60 : 80, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
            >
              <AudioVisualizer
                config={visualizerConfig}
                audioElement={null}
                audioData={null}
                width={compact ? 60 : 80}
                height={compact ? 24 : 32}
              />
            </motion.div>
          )}
        </AnimatePresence>

        {/* Volume */}
        <AnimatePresence>
          {isPlaying && !compact && (
            <motion.div
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 'auto', opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              style={{ display: 'flex', alignItems: 'center', gap: 4 }}
            >
              <IconButton onClick={toggleMute} size="small">
                {isMuted || volume === 0 ? (
                  <MuteIcon fontSize="small" />
                ) : (
                  <VolumeIcon fontSize="small" />
                )}
              </IconButton>
              <Slider
                value={isMuted ? 0 : volume}
                onChange={(_, v) => {
                  setVolume(v as number);
                  if ((v as number) > 0) setIsMuted(false);
                }}
                min={0}
                max={1}
                step={0.05}
                size="small"
                sx={{ width: 60 }}
              />
            </motion.div>
          )}
        </AnimatePresence>

        {/* Listener count */}
        {showListenerCount && session && session.listener_count > 1 && (
          <GameTooltip title={`${session.listener_count} listeners`}>
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 0.5,
                color: 'var(--game-text-muted)',
              }}
            >
              <ListenersIcon fontSize="small" />
              <Typography variant="caption">{session.listener_count}</Typography>
            </Box>
          </GameTooltip>
        )}

        {/* Settings toggle */}
        {!compact && (
          <IconButton
            onClick={() => setShowSettings(!showSettings)}
            size="small"
          >
            <SettingsIcon fontSize="small" />
          </IconButton>
        )}
      </Box>

      {/* Settings panel */}
      <Collapse in={showSettings && !compact}>
        <Box sx={{ p: 2, borderTop: '1px solid var(--game-border-subtle)' }}>
          <Typography variant="caption" color="var(--game-text-muted)">
            {session ? `${session.scope} session` : 'Not connected'}
          </Typography>
          {session && (
            <Box sx={{ mt: 1, fontSize: 12 }}>
              <div>Mood: {session.params.mood}</div>
              <div>Energy: {Math.round(session.params.energy * 100)}%</div>
              <div>Tempo: {session.params.tempo_bpm} BPM</div>
            </Box>
          )}
          {error && (
            <Typography variant="caption" color="error" sx={{ mt: 1 }}>
              {error}
            </Typography>
          )}
        </Box>
      </Collapse>
    </GameCard>
  );
};

export default AmbientMusicWidget;
