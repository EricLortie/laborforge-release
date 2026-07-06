import React, {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useRef,
  useState
} from 'react'
import ContextIcon from '@mui/icons-material/AutoStories'
import CloseIcon from '@mui/icons-material/Close'
import {
  Badge,
  Box,
  CircularProgress,
  Drawer,
  IconButton,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { getAgentAvatar, resolveAvatarType, type Avatar } from '../../services/avatarApi'
import type { Artifact } from '../../types/artifacts'
import { ContextualArtifactsColumn } from '../contextual-artifacts'
import { GameTooltip } from '../game'
/**
 * Podcast Chat Layout Component
 *
 * 3-column layout for podcast mode voice chat:
 * - Left: Avatar visualization (25-30% width) - supports wireframe, live2d, visualizer
 * - Center: Message list + voice controls (40-50% width)
 * - Right: Contextual artifacts column (25-30% width)
 *
 * Responsive:
 * - Desktop: 3-column layout
 * - Tablet: 2-column (avatar + chat, artifacts hidden or collapsed)
 * - Mobile: Stacked vertically with collapsible panels
 */

// Lazy load avatar components to avoid loading unnecessary dependencies
const WireframeAvatarCanvas = lazy(() => import('../avatar/WireframeAvatarCanvas'))
const Live2DAvatarCanvas = lazy(() => import('../avatar/Live2DAvatarCanvas').then(m => ({ default: m.default })))
const AudioVisualizer = lazy(() => import('../visualizer/AudioVisualizer').then(m => ({ default: m.AudioVisualizer })))

type AvatarType = 'wireframe' | 'live2d' | 'visualizer'

interface PodcastChatLayoutProps {
  /** Agent ID for avatar and context */
  agentId: number
  /** Ecosystem ID */
  ecosystemId?: number
  /** Conversation ID */
  conversationId?: number
  /** Audio element for avatar lip sync */
  audioElement?: HTMLAudioElement
  /** Current expression for avatar */
  currentExpression?: string
  /** Children components (ChatWindow) */
  children?: React.ReactNode
  /** Contextual artifacts to display */
  artifacts?: Artifact[]
  /** Keywords extracted from conversation */
  keywords?: string[]
  /** Whether artifacts are loading */
  artifactsLoading?: boolean
  /** Error from the last artifacts fetch (null/undefined when healthy) */
  artifactsError?: string | null
  /** Callback to refresh artifacts */
  onRefreshArtifacts?: () => void
  /** Callback to clear artifacts */
  onClearArtifacts?: () => void
  /** Ids of pinned artifacts (survive clear + retention cap) */
  pinnedArtifactIds?: ReadonlySet<string>
  /** Toggle a pin by artifact id */
  onTogglePin?: (artifactId: string) => void
  /** Optional: Override avatar type (defaults to agent's configured type or wireframe) */
  avatarType?: AvatarType
}

export default function PodcastChatLayout({
  agentId,
  ecosystemId,
  conversationId,
  audioElement,
  currentExpression = 'neutral',
  children,
  artifacts = [],
  keywords = [],
  artifactsLoading = false,
  artifactsError = null,
  onRefreshArtifacts,
  onClearArtifacts,
  pinnedArtifactIds,
  onTogglePin,
  avatarType: avatarTypeProp
}: PodcastChatLayoutProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const isTablet = useMediaQuery(theme.breakpoints.between('md', 'lg'))
  const isDesktop = useMediaQuery(theme.breakpoints.up('lg'))

  const [avatarLoaded, setAvatarLoaded] = useState(false)
  const [avatarError, setAvatarError] = useState<Error | null>(null)
  const [avatarConfig, setAvatarConfig] = useState<Avatar | null>(null)
  const [contextDrawerOpen, setContextDrawerOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)

  // Load avatar config to determine avatar type
  useEffect(() => {
    if (!agentId || !ecosystemId) return

    let mounted = true

    const loadConfig = async () => {
      try {
        const config = await getAgentAvatar(agentId, ecosystemId)
        if (mounted && config) {
          setAvatarConfig(config)
        }
      } catch (err: any) {
        // 404/422 means no avatar configured - not an error
        if (err?.response?.status !== 404 && err?.response?.status !== 422) {
          console.error('Failed to load avatar config:', err)
        }
      }
    }

    loadConfig()
    return () => { mounted = false }
  }, [agentId, ecosystemId])

  // Determine effective avatar type: prop override > agent config > visualizer
  // default. The visualizer needs no per-agent model assets, so it's the safe
  // fallback while the avatar config is loading (or missing) — defaulting to
  // wireframe mounted a canvas that errored for every agent without one.
  const effectiveAvatarType: AvatarType = avatarTypeProp ||
    (resolveAvatarType(avatarConfig) as AvatarType) ||
    'visualizer'

  // Calculate column widths based on screen size
  const getColumnWidths = useCallback(() => {
    if (isMobile) {
      return {
        avatar: '100%',
        chat: '100%',
        context: 320
      }
    }
    if (isTablet) {
      return {
        avatar: '35%',
        chat: '65%',
        context: 280
      }
    }
    // Desktop: 3-column layout
    return {
      avatar: '25%',
      chat: '45%',
      context: '30%'
    }
  }, [isMobile, isTablet])

  const { avatar: avatarWidth, chat: chatWidth, context: contextWidth } = getColumnWidths()

  // Calculate avatar dimensions
  const getAvatarDimensions = useCallback(() => {
    if (isMobile) {
      return { width: 250, height: 350 }
    }
    if (isTablet) {
      return { width: 280, height: 400 }
    }
    return { width: 320, height: 480 }
  }, [isMobile, isTablet])

  const { width: avatarPixelWidth, height: avatarHeight } = getAvatarDimensions()

  const handleAvatarLoaded = useCallback(() => {
    setAvatarLoaded(true)
  }, [])

  const handleAvatarError = useCallback((error: Error) => {
    console.error('Avatar loading error:', error)
    setAvatarError(error)
  }, [])

  // Render the appropriate avatar component based on type
  const renderAvatarCanvas = useCallback((width: number, height: number) => {
    const commonProps = {
      agentId,
      ecosystemId,
      audioElement,
      width,
      height,
      currentExpression,
      onModelLoaded: handleAvatarLoaded,
      onError: handleAvatarError
    }

    switch (effectiveAvatarType) {
      case 'live2d':
        return (
          <Suspense fallback={<CircularProgress />}>
            <Live2DAvatarCanvas
              {...commonProps}
              avatarConfig={avatarConfig?.avatar_config}
            />
          </Suspense>
        )
      case 'visualizer':
        const visualizerConfig = avatarConfig?.avatar_config?.visualizer?.config
        return (
          <Suspense fallback={<CircularProgress />}>
            <AudioVisualizer
              config={visualizerConfig || {
                type: 'bars',
                enabled: true,
                responsive: true,
                colors: { primary: '#00ff00', secondary: '#00ffff', background: 'transparent' }
              }}
              audioElement={audioElement}
              width={width}
              height={height}
              style={{ width: '100%', height: '100%' }}
            />
          </Suspense>
        )
      case 'wireframe':
      default:
        return (
          <Suspense fallback={<CircularProgress />}>
            <WireframeAvatarCanvas {...commonProps} />
          </Suspense>
        )
    }
  }, [agentId, ecosystemId, audioElement, currentExpression, effectiveAvatarType, avatarConfig, handleAvatarLoaded, handleAvatarError])

  const toggleContextDrawer = useCallback(() => {
    setContextDrawerOpen(prev => !prev)
  }, [])

  // For mobile: show context as a drawer
  if (isMobile) {
    return (
      <Box
        ref={containerRef}
        sx={{
          display: 'flex',
          flexDirection: 'column',
          height: '100%',
          width: '100%',
          overflow: 'hidden'
        }}
      >
        {/* Avatar at top (smaller on mobile) */}
        <Box
          sx={{
            display: 'flex',
            justifyContent: 'center',
            alignItems: 'center',
            p: 1,
            bgcolor: 'background.paper',
            borderRadius: 2,
            mb: 1,
            position: 'relative'
          }}
        >
          {renderAvatarCanvas(200, 280)}

          {/* Context toggle button (floating) */}
          <GameTooltip title="Show context">
            <IconButton
              onClick={toggleContextDrawer}
              sx={{
                position: 'absolute',
                right: 8,
                top: 8,
                bgcolor: 'background.paper',
                boxShadow: 1,
                '&:hover': { bgcolor: 'grey.100' }
              }}
            >
              <Badge badgeContent={artifacts.length} color="primary" max={9}>
                <ContextIcon />
              </Badge>
            </IconButton>
          </GameTooltip>
        </Box>

        {/* Chat area */}
        <Box sx={{ flex: 1, minHeight: 0, overflow: 'hidden' }}>
          {children}
        </Box>

        {/* Context drawer for mobile */}
        <Drawer
          anchor="right"
          open={contextDrawerOpen}
          onClose={() => setContextDrawerOpen(false)}
          PaperProps={{
            sx: { width: contextWidth, maxWidth: '85vw' }
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', p: 2, borderBottom: 1, borderColor: 'divider' }}>
            <Typography variant="subtitle1" sx={{ flex: 1, fontWeight: 600 }}>
              Context
            </Typography>
            <IconButton onClick={() => setContextDrawerOpen(false)}>
              <CloseIcon />
            </IconButton>
          </Box>
          <ContextualArtifactsColumn
            artifacts={artifacts}
            keywords={keywords}
            isLoading={artifactsLoading}
            error={artifactsError}
            pinnedArtifactIds={pinnedArtifactIds}
            onTogglePin={onTogglePin}
            onRefresh={onRefreshArtifacts}
            onClear={onClearArtifacts}
            showHeader={false}
            width="100%"
          />
        </Drawer>
      </Box>
    )
  }

  // For tablet: 2-column with context drawer
  if (isTablet) {
    return (
      <Box
        ref={containerRef}
        sx={{
          display: 'flex',
          flexDirection: 'row',
          height: '100%',
          width: '100%',
          gap: 2,
          overflow: 'hidden'
        }}
      >
        {/* Left: Avatar */}
        <Box
          sx={{
            width: avatarWidth,
            height: '100%',
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            justifyContent: 'center',
            p: 2,
            bgcolor: 'background.paper',
            borderRadius: 2,
            boxShadow: 1,
            position: 'relative'
          }}
        >
          {renderAvatarCanvas(avatarPixelWidth, avatarHeight)}

          {/* Context toggle button */}
          <GameTooltip title="Show context">
            <IconButton
              onClick={toggleContextDrawer}
              sx={{
                position: 'absolute',
                right: 8,
                top: 8,
                bgcolor: 'background.paper',
                boxShadow: 1
              }}
            >
              <Badge badgeContent={artifacts.length} color="primary" max={9}>
                <ContextIcon />
              </Badge>
            </IconButton>
          </GameTooltip>
        </Box>

        {/* Center: Chat */}
        <Box
          sx={{
            width: chatWidth,
            height: '100%',
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden'
          }}
        >
          {children}
        </Box>

        {/* Context drawer for tablet */}
        <Drawer
          anchor="right"
          open={contextDrawerOpen}
          onClose={() => setContextDrawerOpen(false)}
          PaperProps={{
            sx: { width: contextWidth }
          }}
        >
          <ContextualArtifactsColumn
            artifacts={artifacts}
            keywords={keywords}
            isLoading={artifactsLoading}
            error={artifactsError}
            pinnedArtifactIds={pinnedArtifactIds}
            onTogglePin={onTogglePin}
            onRefresh={onRefreshArtifacts}
            onClear={onClearArtifacts}
            width="100%"
          />
        </Drawer>
      </Box>
    )
  }

  // Desktop: Full 3-column layout
  return (
    <Box
      ref={containerRef}
      sx={{
        display: 'flex',
        flexDirection: 'row',
        height: '100%',
        width: '100%',
        gap: 2,
        overflow: 'hidden'
      }}
    >
      {/* Left Column: Avatar */}
      <Box
        sx={{
          width: avatarWidth,
          height: '100%',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          p: 2,
          bgcolor: 'background.paper',
          borderRadius: 2,
          boxShadow: 1
        }}
      >
        {renderAvatarCanvas(avatarPixelWidth, avatarHeight)}

        {/* Avatar status indicator */}
        {avatarLoaded && (
          <Typography variant="caption" color="success.main" sx={{ mt: 2 }}>
            Avatar Active
          </Typography>
        )}
        {avatarError && (
          <Typography variant="caption" color="error.main" sx={{ mt: 2 }}>
            Avatar Unavailable
          </Typography>
        )}
      </Box>

      {/* Center Column: Chat */}
      <Box
        sx={{
          width: chatWidth,
          height: '100%',
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden'
        }}
      >
        {children}
      </Box>

      {/* Right Column: Contextual Artifacts */}
      <Box
        sx={{
          width: contextWidth,
          height: '100%',
          minWidth: 280,
          maxWidth: 400
        }}
      >
        <ContextualArtifactsColumn
          artifacts={artifacts}
          keywords={keywords}
          isLoading={artifactsLoading}
          error={artifactsError}
          pinnedArtifactIds={pinnedArtifactIds}
          onTogglePin={onTogglePin}
          onRefresh={onRefreshArtifacts}
          onClear={onClearArtifacts}
        />
      </Box>
    </Box>
  )
}
