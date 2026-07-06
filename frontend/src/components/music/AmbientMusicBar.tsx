import React, {
  Component,
  type ErrorInfo,
  type ReactNode,
  useEffect,
  useState
} from 'react'
import ErrorIcon from '@mui/icons-material/Error'
import MusicIcon from '@mui/icons-material/MusicNote'
import ListenersIcon from '@mui/icons-material/People'
import PlayIcon from '@mui/icons-material/PlayArrow'
import StopIcon from '@mui/icons-material/Stop'
import VolumeLowIcon from '@mui/icons-material/VolumeDown'
import MuteIcon from '@mui/icons-material/VolumeMute'
import VolumeIcon from '@mui/icons-material/VolumeUp'
import {
  Alert,
  Box,
  CircularProgress,
  IconButton,
  Slider,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { api } from '../../api'
import { useAmbientMusic } from '../../contexts/AmbientMusicContext'
import {
  createDefaultVisualizerConfig,
  type VisualizerColorScheme,
  type VisualizerConfig,
  type VisualizerType
} from '../../types/audioVisualizer'
import { GamePanel } from '../game/GamePanel'
import { AudioVisualizer } from '../visualizer/AudioVisualizer'
import { GameTooltip } from '../game'
/**
 * AmbientMusicBar - Compact ambient music player with visualizer.
 *
 * Designed for inline display in dashboards and pages.
 * Includes error boundary to prevent crashes.
 */

// =============================================================================
// ERROR BOUNDARY
// =============================================================================

interface ErrorBoundaryState {
  hasError: boolean;
  error: Error | null;
}

class MusicBarErrorBoundary extends Component<{ children: ReactNode }, ErrorBoundaryState> {
  constructor(props: { children: ReactNode }) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('[AmbientMusicBar] Error caught:', error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      // Silently fail - just don't render the music bar
      return null;
    }
    return this.props.children;
  }
}

// =============================================================================
// TYPES
// =============================================================================

interface ProviderStatus {
  configured: boolean;
  mock_mode: boolean;
  message?: string;
}

interface AmbientMusicBarProps {
  scope?: 'platform' | 'ecosystem' | 'agent';
  scopeId?: number;
  visualizerType?: VisualizerType;
  colorScheme?: VisualizerColorScheme;
  showListenerCount?: boolean;
  title?: string;
  subtitle?: string;
}

type ConnectionState = 'idle' | 'connecting' | 'connected' | 'streaming' | 'error';
interface AudioStats {
  buffersReceived: number;
  buffersPlayed: number;
  queueLength: number;
  lastBufferSize: number;
}

// Helper functions for status display
function getStatusColor(connectionState: ConnectionState, error: string | null): string {
  if (error) return '#ff6b6b';
  switch (connectionState) {
    case 'connecting': return '#ffa726';
    case 'connected': return '#4db6ac';
    case 'streaming': return '#00d4ff';
    case 'error': return '#ff6b6b';
    default: return 'rgba(255,255,255,0.4)';
  }
}

function getStatusMessage(
  connectionState: ConnectionState,
  error: string | null,
  isConnecting: boolean,
  audioStats: AudioStats | null,
): string {
  if (error) return error;
  switch (connectionState) {
    case 'idle':
      return 'Press play to start';
    case 'connecting':
      return 'Creating session';
    case 'connected':
      return 'Waiting for audio data';
    case 'streaming':
      if (audioStats) {
        return `Streaming (${audioStats.buffersReceived} buffers, queue: ${audioStats.queueLength})`;
      }
      return 'Streaming audio';
    case 'error':
      return 'Connection error';
    default:
      return isConnecting ? 'Connecting' : 'Press play';
  }
}

// =============================================================================
// INNER COMPONENT (uses context)
// =============================================================================

const AmbientMusicBarInner: React.FC<AmbientMusicBarProps> = ({
  scope = 'platform',
  scopeId,
  visualizerType = 'spectrum',
  colorScheme = 'neon_green',
  showListenerCount = true,
  title = 'Ambient Music',
  subtitle,
}) => {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'));

  // Context hook - wrapped in error boundary above
  const {
    session,
    isPlaying,
    isConnected,
    error,
    audioData,
    volume,
    setVolume,
    joinSession,
    leaveSession,
    // Debug (dev mode)
    debugLogs,
    connectionState,
    audioStats,
  } = useAmbientMusic();

  // Check if we're in dev mode
  const isDevMode = import.meta.env.DEV;

  const [providerStatus, setProviderStatus] = useState<ProviderStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(true);
  const [isMuted, setIsMuted] = useState(false);
  const [prevVolume, setPrevVolume] = useState(0.5);
  const [isConnecting, setIsConnecting] = useState(false);

  // Check provider status on mount
  useEffect(() => {
    let mounted = true;
    const checkProviderStatus = async () => {
      try {
        const response = await api.get('/api/music/provider/status');
        if (mounted) {
          setProviderStatus(response.data);
        }
      } catch (e) {
        console.warn('[AmbientMusicBar] Provider check failed:', e);
        if (mounted) {
          setProviderStatus({ configured: false, mock_mode: true });
        }
      } finally {
        if (mounted) {
          setStatusLoading(false);
        }
      }
    };
    checkProviderStatus();
    return () => { mounted = false; };
  }, []);

  // Don't render if loading
  if (statusLoading) {
    return (
      <GamePanel title={title} subtitle="Loading..." icon={<MusicIcon />} variant="default" agentId="ambient-music-bar" agentSection="audio">
        <Box sx={{ p: 2, textAlign: 'center' }}>
          <CircularProgress size={24} />
        </Box>
      </GamePanel>
    );
  }

  // Don't render if provider not configured
  if (providerStatus && !providerStatus.configured) {
    return null;
  }

  const handleTogglePlay = async () => {
    if (isPlaying) {
      leaveSession();
    } else {
      setIsConnecting(true);
      try {
        await joinSession(scope, scopeId);
      } catch (e) {
        console.error('[AmbientMusicBar] Join session error:', e);
      } finally {
        setIsConnecting(false);
      }
    }
  };

  const handleToggleMute = () => {
    if (isMuted) {
      setVolume(prevVolume);
      setIsMuted(false);
    } else {
      setPrevVolume(volume);
      setVolume(0);
      setIsMuted(true);
    }
  };

  const handleVolumeChange = (_: Event, v: number | number[]) => {
    const newVolume = v as number;
    setVolume(newVolume);
    if (newVolume > 0) setIsMuted(false);
  };

  const VolumeIconComponent = isMuted || volume === 0 ? MuteIcon : volume < 0.5 ? VolumeLowIcon : VolumeIcon;

  const visualizerConfig: VisualizerConfig = {
    ...createDefaultVisualizerConfig(visualizerType, colorScheme),
    width: 400,
    height: 60,
  };

  const shouldShowVisualizer = isPlaying && isConnected;

  return (
    <GamePanel
      title={title}
      subtitle={subtitle || (isPlaying && session ? `${session.params.mood} • ${session.params.tempo_bpm} BPM` : 'AI-generated ambient soundscapes')}
      icon={<MusicIcon />}
      variant="default"
      glowColor={isPlaying ? '#00d4ff' : undefined}
      agentId="ambient-music-bar"
      agentSection="audio"
      actions={
        showListenerCount && session && session.listener_count > 1 ? (
          <GameTooltip title={`${session.listener_count} listeners`}>
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, color: 'var(--game-text-muted)', fontSize: '0.75rem' }}>
              <ListenersIcon sx={{ fontSize: 16 }} />
              <span>{session.listener_count}</span>
            </Box>
          </GameTooltip>
        ) : undefined
      }
    >
      <Box sx={{ p: 2 }}>
        {/* Main layout */}
        <Box
          sx={{
            display: 'flex',
            flexDirection: isMobile ? 'column' : 'row',
            gap: 2,
            alignItems: isMobile ? 'stretch' : 'center',
          }}
        >
          {/* Controls */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexShrink: 0 }}>
            {/* Play button */}
            <IconButton
              onClick={handleTogglePlay}
              disabled={isConnecting}
              sx={{
                width: 48,
                height: 48,
                bgcolor: isPlaying
                  ? 'rgba(0, 212, 255, 0.2)'
                  : error
                  ? 'rgba(239, 68, 68, 0.2)'
                  : 'rgba(255, 255, 255, 0.05)',
                border: '2px solid',
                borderColor: isPlaying ? '#00d4ff' : error ? '#ef4444' : 'rgba(255,255,255,0.2)',
                color: isPlaying ? '#00d4ff' : error ? '#ef4444' : 'inherit',
                '&:hover': {
                  bgcolor: isPlaying ? 'rgba(0, 212, 255, 0.3)' : 'rgba(255, 255, 255, 0.1)',
                },
              }}
            >
              {isConnecting ? (
                <CircularProgress size={24} color="inherit" />
              ) : error ? (
                <ErrorIcon />
              ) : isPlaying ? (
                <StopIcon />
              ) : (
                <PlayIcon />
              )}
            </IconButton>

            {/* Volume */}
            <IconButton onClick={handleToggleMute} size="small">
              <VolumeIconComponent fontSize="small" />
            </IconButton>
            <Slider
              value={isMuted ? 0 : volume}
              onChange={handleVolumeChange}
              min={0}
              max={1}
              step={0.05}
              size="small"
              sx={{ width: 70, color: '#00d4ff' }}
            />
          </Box>

          {/* Visualizer / Debug Area */}
          <Box
            sx={{
              flex: 1,
              minWidth: isMobile ? 'auto' : 200,
              height: isDevMode && (isPlaying || isConnecting || error) ? 120 : 60,
              bgcolor: 'rgba(0, 0, 0, 0.4)',
              borderRadius: 1,
              overflow: 'hidden',
              display: 'flex',
              flexDirection: 'column',
              border: '1px solid rgba(255,255,255,0.1)',
              transition: 'height 0.2s ease',
            }}
          >
            {/* Visualizer or Status */}
            <Box
              sx={{
                height: 60,
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                flexShrink: 0,
              }}
            >
              {shouldShowVisualizer && audioData && !audioData.isSilent ? (
                <AudioVisualizer
                  config={visualizerConfig}
                  audioData={audioData}
                  width={400}
                  height={60}
                  style={{ width: '100%', height: '100%' }}
                />
              ) : (
                <Box sx={{ textAlign: 'center', px: 2 }}>
                  {/* Status indicator */}
                  <Typography variant="caption" sx={{ color: getStatusColor(connectionState, error) }}>
                    {getStatusMessage(connectionState, error, isConnecting, audioStats)}
                  </Typography>
                  {/* Loading dots animation */}
                  {(connectionState === 'connecting' || connectionState === 'connected') && (
                    <Box
                      component="span"
                      sx={{
                        display: 'inline-block',
                        ml: 0.5,
                        '&::after': {
                          content: '"..."',
                          animation: 'loadingDots 1.5s infinite',
                          '@keyframes loadingDots': {
                            '0%, 20%': { content: '"."' },
                            '40%': { content: '".."' },
                            '60%, 100%': { content: '"..."' },
                          },
                        },
                      }}
                    />
                  )}
                </Box>
              )}
            </Box>

            {/* Debug Log Area (dev mode only) */}
            {isDevMode && (isPlaying || isConnecting || error) && (
              <Box
                sx={{
                  flex: 1,
                  borderTop: '1px solid rgba(255,255,255,0.1)',
                  overflow: 'auto',
                  px: 1,
                  py: 0.5,
                  fontFamily: 'monospace',
                  fontSize: '0.65rem',
                  lineHeight: 1.4,
                  bgcolor: 'rgba(0, 0, 0, 0.3)',
                }}
              >
                {debugLogs.slice(-8).map((log, i) => (
                  <Box
                    key={`${log.timestamp}-${i}`}
                    sx={{
                      color: log.level === 'error' ? '#ff6b6b' :
                             log.level === 'warn' ? '#ffa726' :
                             log.level === 'data' ? '#4db6ac' :
                             'rgba(255,255,255,0.6)',
                      whiteSpace: 'nowrap',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                    }}
                  >
                    <Box component="span" sx={{ opacity: 0.5 }}>
                      {new Date(log.timestamp).toLocaleTimeString().split(' ')[0]}
                    </Box>{' '}
                    {log.message}
                  </Box>
                ))}
                {debugLogs.length === 0 && (
                  <Box sx={{ color: 'rgba(255,255,255,0.3)', fontStyle: 'italic' }}>
                    Waiting for activity...
                  </Box>
                )}
              </Box>
            )}
          </Box>
        </Box>

        {/* Error display */}
        {error && (
          <Alert severity="error" sx={{ mt: 1 }}>
            {error}
          </Alert>
        )}

        {/* Session params / Status Info */}
        {isPlaying && session && (
          <Box sx={{ mt: 1, display: 'flex', gap: 2, flexWrap: 'wrap', color: 'rgba(255,255,255,0.5)', fontSize: '0.75rem' }}>
            <span>Energy: {Math.round((session.params.energy || 0) * 100)}%</span>
            <span>Intensity: {Math.round((session.params.intensity || 0) * 100)}%</span>
            {audioData?.isSilent && (
              <span style={{ color: '#ffa726' }}>⚠ No audio signal</span>
            )}
            {isDevMode && audioStats && (
              <span style={{ color: 'rgba(255,255,255,0.3)' }}>
                [{audioStats.buffersReceived} recv / queue: {audioStats.queueLength}]
              </span>
            )}
          </Box>
        )}
        {/* Idle state info (when not playing) */}
        {!isPlaying && !isConnecting && !error && providerStatus?.mock_mode && (
          <Box sx={{ mt: 1, color: 'rgba(255,255,255,0.4)', fontSize: '0.7rem' }}>
            Mock mode active (no real audio provider configured)
          </Box>
        )}
      </Box>
    </GamePanel>
  );
};

// =============================================================================
// EXPORTED COMPONENT (with error boundary)
// =============================================================================

export const AmbientMusicBar: React.FC<AmbientMusicBarProps> = (props) => {
  return (
    <MusicBarErrorBoundary>
      <AmbientMusicBarInner {...props} />
    </MusicBarErrorBoundary>
  );
};

export default AmbientMusicBar;
