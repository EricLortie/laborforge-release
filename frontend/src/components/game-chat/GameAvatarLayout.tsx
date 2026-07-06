import React, { Suspense, lazy, useEffect, useState } from 'react'
import {
  Box,
  CircularProgress,
  Typography,
  keyframes,
  styled,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { getAgentAvatar, resolveAvatarType, type Avatar } from '../../services/avatarApi'
import SpriteAvatarCanvas from '../avatar/SpriteAvatarCanvas'
import { GameAudioVisualizer, type GameVisualizerStyle } from './GameAudioVisualizer'
import type { VisualizerType } from '../../types/audioVisualizer'
import { logger } from '../../utils/logger'
import { shouldForwardTransientProp } from '../../utils/styled'

const log = logger.scope('GameAvatarLayout')

/**
 * GameAvatarLayout Component
 *
 * Game-themed split layout for avatar + chat content.
 * Supports multiple avatar types with game-styled visual effects.
 *
 * Phase 3: Avatar Integration
 */



// Lazy load heavy avatar components
const WireframeAvatarCanvas = lazy(() => import('../avatar/WireframeAvatarCanvas'))
const Live2DAvatarCanvas = lazy(() => import('../avatar/Live2DAvatarCanvas'))

/** Avatar display type */
export type GameAvatarType = 'wireframe' | 'visualizer' | 'live2d' | 'sprite' | 'auto'

/** Layout position for avatar */
export type AvatarPosition = 'left' | 'right' | 'top'

/** Avatar size preset */
export type AvatarSize = 'sm' | 'md' | 'lg' | 'xl'

/** Props for GameAvatarLayout */
export interface GameAvatarLayoutProps {
  /** Agent ID for avatar lookup */
  agentId: number
  /** Ecosystem ID */
  ecosystemId: number
  /** Avatar type (auto = detect from agent config) */
  avatarType?: GameAvatarType
  /** Audio element for lip-sync/reactivity (use this OR audioData) */
  audioElement?: HTMLAudioElement | null
  /** Pre-analyzed audio data for LiveKit integration (use this OR audioElement) */
  audioData?: import('../../types/audioVisualizer').AudioAnalysisData | null
  /** Current expression state */
  expression?: string
  /** Layout position */
  position?: AvatarPosition
  /** Avatar size */
  size?: AvatarSize
  /** Visualizer style (when using visualizer type) */
  visualizerStyle?: GameVisualizerStyle
  /** Visualizer type for the at-rest / fallback stage (per-agent variety). */
  visualizerType?: VisualizerType
  /** Whether to show glow effects */
  glow?: boolean
  /** Whether avatar is active (speaking/listening) */
  isActive?: boolean
  /** Chat content to render */
  children: React.ReactNode
  /** Called when avatar loads successfully */
  onAvatarLoaded?: () => void
  /** Called when avatar fails to load */
  onAvatarError?: (error: Error) => void
}

// Size dimensions map
const SIZE_DIMENSIONS: Record<AvatarSize, { width: number; height: number }> = {
  sm: { width: 200, height: 280 },
  md: { width: 300, height: 420 },
  lg: { width: 400, height: 560 },
  xl: { width: 500, height: 700 },
}

// Pulse animation for active state
const pulseGlow = keyframes`
  0%, 100% {
    box-shadow: 0 0 20px var(--game-primary-glow, rgba(0, 240, 255, 0.3)),
                inset 0 0 30px rgba(0, 240, 255, 0.05);
  }
  50% {
    box-shadow: 0 0 40px var(--game-primary-glow, rgba(0, 240, 255, 0.5)),
                inset 0 0 50px rgba(0, 240, 255, 0.1);
  }
`

// Scan line animation
const scanLine = keyframes`
  0% {
    top: -100%;
  }
  100% {
    top: 100%;
  }
`

interface AvatarContainerProps {
  $position: AvatarPosition
  $size: AvatarSize
  $isActive: boolean
  $glow: boolean
}

const AvatarContainer = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<AvatarContainerProps>(({ $position, $size, $isActive, $glow }) => {
  const dimensions = SIZE_DIMENSIONS[$size]

  return {
    position: 'relative',
    width: $position === 'top' ? '100%' : dimensions.width,
    height: $position === 'top' ? dimensions.height * 0.6 : dimensions.height,
    minWidth: dimensions.width,
    flexShrink: 0,
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
    border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
    borderRadius: '16px',
    overflow: 'hidden',
    transition: 'all 0.3s ease',
    ...($glow && {
      boxShadow: $isActive
        ? '0 0 30px var(--game-primary-glow, rgba(0, 240, 255, 0.4))'
        : '0 0 15px var(--game-primary-glow, rgba(0, 240, 255, 0.2))',
      animation: $isActive ? `${pulseGlow} 2s ease-in-out infinite` : 'none',
    }),

    // Scan line effect when active
    '&::after': $isActive ? {
      content: '""',
      position: 'absolute',
      left: 0,
      right: 0,
      height: '2px',
      background: 'linear-gradient(90deg, transparent, var(--game-primary, #00f0ff), transparent)',
      animation: `${scanLine} 3s linear infinite`,
      opacity: 0.5,
      pointerEvents: 'none',
    } : {},
  }
})

const ChatContainer = styled(Box)({
  flex: 1,
  minHeight: 0,
  minWidth: 0,
  display: 'flex',
  flexDirection: 'column',
  overflow: 'hidden',
})

const LayoutWrapper = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $position: AvatarPosition; $isMobile: boolean }>(
  ({ $position, $isMobile }) => ({
    display: 'flex',
    flexDirection: $isMobile
      ? 'column'
      : $position === 'top'
        ? 'column'
        : $position === 'right'
          ? 'row-reverse'
          : 'row',
    height: '100%',
    width: '100%',
    gap: 16,
    overflow: 'hidden',
  })
)

const AvatarStatusBadge = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $status: 'loading' | 'active' | 'error' | 'idle' }>(
  ({ $status }) => ({
    position: 'absolute',
    bottom: 12,
    left: '50%',
    transform: 'translateX(-50%)',
    padding: '4px 12px',
    borderRadius: '12px',
    fontSize: '0.7rem',
    fontFamily: 'var(--game-font-mono, monospace)',
    textTransform: 'uppercase',
    letterSpacing: '0.05em',
    backgroundColor:
      $status === 'loading'
        ? 'rgba(59, 130, 246, 0.3)'
        : $status === 'active'
          ? 'rgba(16, 185, 129, 0.3)'
          : $status === 'error'
            ? 'rgba(239, 68, 68, 0.3)'
            : 'rgba(100, 116, 139, 0.3)',
    color:
      $status === 'loading'
        ? 'var(--game-primary, #3b82f6)'
        : $status === 'active'
          ? 'var(--game-success, #10b981)'
          : $status === 'error'
            ? 'var(--game-error, #ef4444)'
            : 'var(--game-text-muted, #64748b)',
    border: `1px solid ${
      $status === 'loading'
        ? 'var(--game-primary, #3b82f6)'
        : $status === 'active'
          ? 'var(--game-success, #10b981)'
          : $status === 'error'
            ? 'var(--game-error, #ef4444)'
            : 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))'
    }`,
  })
)

const LoadingOverlay = styled(Box)({
  position: 'absolute',
  inset: 0,
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  backgroundColor: 'rgba(10, 25, 41, 0.8)',
  zIndex: 5,
})

/**
 * GameAvatarLayout - Game-themed avatar + chat split layout
 *
 * Supports multiple avatar types with game-styled visual effects.
 * Automatically detects avatar type from agent config when set to 'auto'.
 *
 * @example
 * ```tsx
 * <GameAvatarLayout
 *   agentId={1}
 *   ecosystemId={1}
 *   avatarType="wireframe"
 *   audioElement={audioRef.current}
 *   isActive={isSpeaking}
 *   position="left"
 *   size="md"
 * >
 *   <GameMessageList ... />
 *   <GameChatInput ... />
 * </GameAvatarLayout>
 * ```
 */
export function GameAvatarLayout({
  agentId,
  ecosystemId,
  avatarType = 'auto',
  audioElement,
  audioData,
  expression = 'neutral',
  position = 'left',
  size = 'md',
  visualizerStyle = 'neon',
  visualizerType = 'orb',
  glow = true,
  isActive = false,
  children,
  onAvatarLoaded,
  onAvatarError,
}: GameAvatarLayoutProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))

  const [avatarConfig, setAvatarConfig] = useState<Avatar | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState<Error | null>(null)
  const [avatarLoaded, setAvatarLoaded] = useState(false)

  // Load avatar configuration
  useEffect(() => {
    if (!agentId || !ecosystemId) {
      setIsLoading(false)
      return
    }

    let mounted = true

    const loadConfig = async () => {
      setIsLoading(true)
      setError(null)

      try {
        const config = await getAgentAvatar(agentId, ecosystemId)
        if (mounted) {
          setAvatarConfig(config)
        }
      } catch (err: any) {
        if (mounted) {
          // 404/422 means no avatar configured - fallback to visualizer
          if (err?.response?.status === 404 || err?.response?.status === 422) {
            setAvatarConfig(null)
          } else {
            log.error('Failed to load avatar config:', err)
            setError(err instanceof Error ? err : new Error('Failed to load avatar'))
            onAvatarError?.(err instanceof Error ? err : new Error('Failed to load avatar'))
          }
        }
      } finally {
        if (mounted) {
          setIsLoading(false)
        }
      }
    }

    loadConfig()

    return () => {
      mounted = false
    }
  }, [agentId, ecosystemId, onAvatarError])

  // Determine effective avatar type
  const effectiveAvatarType: Exclude<GameAvatarType, 'auto'> = (() => {
    if (avatarType !== 'auto') return avatarType

    // Auto-detect from avatar config
    const configType = resolveAvatarType(avatarConfig)
    if (configType && ['wireframe', 'visualizer', 'live2d', 'sprite'].includes(configType)) {
      return configType as Exclude<GameAvatarType, 'auto'>
    }

    // Default to visualizer if no config
    return 'visualizer'
  })()

  const dimensions = SIZE_DIMENSIONS[size]

  // Handle avatar load success
  const handleAvatarLoaded = () => {
    setAvatarLoaded(true)
    onAvatarLoaded?.()
  }

  // Handle avatar error
  const handleAvatarError = (err: Error) => {
    setError(err)
    onAvatarError?.(err)
  }

  // Determine status for badge
  const getStatus = (): 'loading' | 'active' | 'error' | 'idle' => {
    if (isLoading) return 'loading'
    if (error) return 'error'
    if (isActive) return 'active'
    return 'idle'
  }

  const status = getStatus()

  // Render the appropriate avatar component
  const renderAvatar = () => {
    if (isLoading) {
      return (
        <LoadingOverlay>
          <CircularProgress
            size={40}
            sx={{ color: 'var(--game-primary, #00f0ff)' }}
          />
          <Typography
            variant="caption"
            sx={{
              mt: 2,
              color: 'var(--game-text-secondary)',
              fontFamily: 'var(--game-font-body)',
            }}
          >
            Loading avatar...
          </Typography>
        </LoadingOverlay>
      )
    }

    if (error) {
      // Show visualizer as fallback on error
      return (
        <GameAudioVisualizer
          type={visualizerType}
          style={visualizerStyle}
          audioElement={audioData ? undefined : audioElement}
          audioData={audioData}
          width={dimensions.width - 40}
          height={dimensions.height - 80}
          glow={glow}
          reactivity={isActive ? 'intense' : 'normal'}
        />
      )
    }

    switch (effectiveAvatarType) {
      case 'wireframe':
        return (
          <Suspense
            fallback={
              <LoadingOverlay>
                <CircularProgress size={40} sx={{ color: 'var(--game-primary)' }} />
              </LoadingOverlay>
            }
          >
            <WireframeAvatarCanvas
              agentId={agentId}
              ecosystemId={ecosystemId}
              audioElement={audioElement || undefined}
              width={dimensions.width - 20}
              height={dimensions.height - 60}
              currentExpression={expression}
              onModelLoaded={handleAvatarLoaded}
              onError={handleAvatarError}
            />
          </Suspense>
        )

      case 'live2d':
        return (
          <Suspense
            fallback={
              <LoadingOverlay>
                <CircularProgress size={40} sx={{ color: 'var(--game-primary)' }} />
              </LoadingOverlay>
            }
          >
            <Live2DAvatarCanvas
              agentId={agentId}
              ecosystemId={ecosystemId}
              audioElement={audioElement || undefined}
              width={dimensions.width - 20}
              height={dimensions.height - 60}
              currentExpression={expression}
              avatarConfig={avatarConfig?.avatar_config}
              onModelLoaded={handleAvatarLoaded}
              onError={handleAvatarError}
            />
          </Suspense>
        )

      case 'sprite':
        return (
          <SpriteAvatarCanvas
            agentId={agentId}
            ecosystemId={ecosystemId}
            audioElement={audioElement || undefined}
            width={dimensions.width - 20}
            height={dimensions.height - 60}
            currentExpression={expression}
            onModelLoaded={handleAvatarLoaded}
            onError={handleAvatarError}
          />
        )

      case 'visualizer':
      default:
        // Get visualizer type from config metadata or use default. AvatarConfig
        // doesn't define a typed `visualizer` field today; agents that want to
        // override the default carry it in `metadata.visualizer.type`.
        const effectiveVisualizerType =
          (avatarConfig?.avatar_config?.metadata as any)?.visualizer?.type || visualizerType
        return (
          <GameAudioVisualizer
            type={effectiveVisualizerType}
            style={visualizerStyle}
            audioElement={audioData ? undefined : audioElement}
            audioData={audioData}
            width={dimensions.width - 40}
            height={dimensions.height - 80}
            glow={glow}
            reactivity={isActive ? 'intense' : 'normal'}
            onBeat={handleAvatarLoaded}
          />
        )
    }
  }

  return (
    <LayoutWrapper $position={position} $isMobile={isMobile}>
      {/* Avatar Section */}
      <AvatarContainer
        $position={isMobile ? 'top' : position}
        $size={isMobile ? 'sm' : size}
        $isActive={isActive}
        $glow={glow}
      >
        {renderAvatar()}

        {/* Status badge */}
        <AnimatePresence>
          {(status === 'active' || status === 'loading' || status === 'error') && (
            <AvatarStatusBadge
              $status={status}
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 10 }}
            >
              {status === 'loading' && 'Loading'}
              {status === 'active' && 'Active'}
              {status === 'error' && 'Fallback'}
            </AvatarStatusBadge>
          )}
        </AnimatePresence>
      </AvatarContainer>

      {/* Chat Section */}
      <ChatContainer>{children}</ChatContainer>
    </LayoutWrapper>
  )
}

export default GameAvatarLayout
