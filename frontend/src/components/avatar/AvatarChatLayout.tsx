import React, {
  Suspense,
  lazy,
  useEffect,
  useRef,
  useState
} from 'react'
import {
  Alert,
  Box,
  CircularProgress,
  Paper,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { getAgentAvatar, resolveAvatarType, type Avatar, type AvatarConfig } from '../../services/avatarApi'
import { useOptionalEcosystem } from '../EcosystemProvider'
import SpriteAvatarCanvas from './SpriteAvatarCanvas'
/**
 * Avatar Chat Layout Component
 *
 * 2-column layout for avatar voice chat:
 * - Left: Avatar display (30-40% width)
 * - Right: Message list + voice controls (60-70% width)
 *
 * Supports multiple avatar types:
 * - Wireframe: 3D procedural wireframe face
 * - Live2D: Animated 2D character models
 * - Visualizer: Audio-reactive visualizations
 * - Sprite: Static/simple sprite fallback
 *
 * Responsive:
 * - Desktop: Side-by-side
 * - Mobile: Stacked vertically
 */



// Lazy load avatar components to avoid loading unnecessary dependencies
const Live2DAvatarCanvas = lazy(() => import('./Live2DAvatarCanvas').then(m => ({ default: m.default })));
const WireframeAvatarCanvas = lazy(() => import('./WireframeAvatarCanvas').then(m => ({ default: m.default })));
const AudioVisualizer = lazy(() => import('../visualizer/AudioVisualizer').then(m => ({ default: m.AudioVisualizer })));

interface AvatarChatLayoutProps {
  agentId: number;
  /** Optional: ecosystem ID (required for public /discover routes where EcosystemProvider isn't mounted) */
  ecosystemId?: number;
  conversationId?: number;
  audioElement?: HTMLAudioElement;
  currentExpression?: string;
  children?: React.ReactNode; // MessageList + VoiceInline components
  avatarType?: 'sprite' | 'live2d' | 'wireframe' | 'visualizer'; // Optional override
  chatMode?: 'text' | 'voice' | 'avatar' | 'wireframe' | 'visualizer'; // Chat mode to determine avatar type
}

export default function AvatarChatLayout({
  agentId,
  ecosystemId: ecosystemIdProp,
  conversationId,
  audioElement,
  currentExpression = 'neutral',
  children,
  avatarType,
  chatMode
}: AvatarChatLayoutProps) {
  const theme = useTheme();
  const ecoCtx = useOptionalEcosystem();
  const resolvedEcosystemId = ecosystemIdProp ?? ecoCtx?.id;
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const isTablet = useMediaQuery(theme.breakpoints.between('md', 'lg'));
  
  const [avatarLoaded, setAvatarLoaded] = useState(false);
  const [avatarError, setAvatarError] = useState<Error | null>(null);
  const [avatarConfig, setAvatarConfig] = useState<Avatar | null>(null);
  const containerRef = useRef<HTMLDivElement>(null);

  // Load avatar config to determine avatar type (only for avatar/wireframe/visualizer modes)
  useEffect(() => {
    // Only load avatar config if we're in avatar, wireframe, or visualizer mode
    if (chatMode !== 'avatar' && chatMode !== 'wireframe' && chatMode !== 'visualizer') {
      setAvatarConfig(null);
      return;
    }
    
    // Only load if we have valid IDs
    if (!agentId || !resolvedEcosystemId) {
      return;
    }
    
    let mounted = true;
    let cancelled = false;
    
    const loadConfig = async () => {
      try {
        const config = await getAgentAvatar(agentId, resolvedEcosystemId);
        if (mounted && !cancelled && config) {
          setAvatarConfig(config);
        } else if (mounted && !cancelled) {
          // No avatar configured - this is fine, not an error
          setAvatarConfig(null);
        }
      } catch (err: any) {
        // Handle 422 and 404 gracefully - agent might not have an avatar
        if (mounted && !cancelled) {
          if (err?.response?.status === 422 || err?.response?.status === 404) {
            // Agent doesn't have an avatar configured - this is expected
            setAvatarConfig(null);
          } else {
            // Only log unexpected errors
            console.error('Failed to load avatar config:', err);
            setAvatarError(err instanceof Error ? err : new Error('Failed to load avatar'));
          }
        }
      }
    };
    
    loadConfig();
    
    return () => {
      mounted = false;
      cancelled = true;
    };
  }, [agentId, resolvedEcosystemId, chatMode]);

  // Calculate avatar dimensions based on container
  const getAvatarDimensions = () => {
    if (isMobile) {
      return { width: 300, height: 400 };
    }
    if (isTablet) {
      return { width: 350, height: 500 };
    }
    return { width: 400, height: 600 };
  };

  const { width: avatarWidth, height: avatarHeight } = getAvatarDimensions();

  // Calculate column widths
  const avatarColumnWidth = isMobile ? '100%' : (isTablet ? '35%' : '40%');
  const textColumnWidth = isMobile ? '100%' : (isTablet ? '65%' : '60%');

  const handleAvatarLoaded = () => {
    console.log('Avatar loaded successfully');
    setAvatarLoaded(true);
  };

  const handleAvatarError = (error: Error) => {
    console.error('Avatar loading error:', error);
    setAvatarError(error);
  };

  // Determine avatar type: explicit prop > chat mode > avatar config > default
  const effectiveAvatarType = avatarType ||
    (chatMode === 'wireframe' ? 'wireframe' : null) ||
    (chatMode === 'visualizer' ? 'visualizer' : null) ||
    (chatMode === 'avatar' && resolveAvatarType(avatarConfig)) ||
    'sprite';

  // Helper function to render appropriate avatar canvas
  const renderAvatarCanvas = () => {
    const canvasProps = {
      agentId,
      ecosystemId: resolvedEcosystemId,
      audioElement,
      width: avatarWidth,
      height: avatarHeight,
      currentExpression,
      onModelLoaded: handleAvatarLoaded,
      onError: handleAvatarError,
    };

    switch (effectiveAvatarType) {
      case 'wireframe':
        return (
          <Suspense fallback={<CircularProgress />}>
            <WireframeAvatarCanvas {...canvasProps} />
          </Suspense>
        );
      case 'live2d':
        return (
          <Suspense fallback={<CircularProgress />}>
            <Live2DAvatarCanvas
              {...canvasProps}
              avatarConfig={avatarConfig?.avatar_config}
            />
          </Suspense>
        );
      case 'visualizer':
        // Get visualizer config from avatar settings
        const visualizerConfig = avatarConfig?.avatar_config?.visualizer?.config;
        return (
          <Suspense fallback={<CircularProgress />}>
            <AudioVisualizer
              config={visualizerConfig || {
                type: 'bars',
                enabled: true,
                responsive: true,
                colors: { primary: '#00ff00', secondary: '#00ffff', background: 'transparent' },
              }}
              audioElement={audioElement}
              width={avatarWidth}
              height={avatarHeight}
              style={{ width: '100%', height: '100%' }}
            />
          </Suspense>
        );
      default:
        return <SpriteAvatarCanvas {...canvasProps} />;
    }
  };

  return (
    <Box
      ref={containerRef}
      sx={{
        display: 'flex',
        flexDirection: isMobile ? 'column' : 'row',
        height: '100%',
        width: '100%',
        gap: 2,
        overflow: 'hidden',
      }}
    >
      {/* Left Column: Avatar */}
      <Box
        sx={{
          width: avatarColumnWidth,
          height: isMobile ? 'auto' : '100%',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: isMobile ? 'flex-start' : 'center',
          p: 2,
          bgcolor: 'background.paper',
          borderRadius: 2,
          boxShadow: 1,
        }}
      >
        {renderAvatarCanvas()}

        {/* Avatar status */}
        {!isMobile && (
          <Box sx={{ mt: 2, textAlign: 'center' }}>
            {avatarLoaded && (
              <Typography variant="caption" color="success.main">
                Avatar Active
              </Typography>
            )}
            {avatarError && (
              <Typography variant="caption" color="error.main">
                Avatar Unavailable
              </Typography>
            )}
          </Box>
        )}
      </Box>

      {/* Right Column: Messages + Voice Controls */}
      <Box
        sx={{
          width: textColumnWidth,
          height: isMobile ? 'auto' : '100%',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
          // Add padding so chat content doesn't touch edges
          p: { xs: 1, sm: 1.5 },
        }}
      >
        {/* Message list and voice controls rendered here */}
        {children}
      </Box>
    </Box>
  );
}

