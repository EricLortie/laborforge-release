import CallEndIcon from '@mui/icons-material/CallEnd'
import ChatIcon from '@mui/icons-material/ChatBubble'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import {
  Box,
  IconButton,
  Typography,
  keyframes,
  styled
} from '@mui/material'
import { motion } from 'framer-motion'
import type { AudioAnalysisData } from '../../types/audioVisualizer'
import { shouldForwardTransientProp } from '../../utils/styled'
import { getVoiceErrorDisplay } from '../../utils/voiceErrorDisplay'
import { GameAudioVisualizer, type GameVisualizerStyle } from './GameAudioVisualizer'

/**
 * GameLiveKitVoiceModeView
 *
 * Voice mode view for LiveKit-based voice chat.
 * Unlike the WebSocket mode (push-to-talk/click-to-talk), LiveKit provides
 * always-on voice with server-side VAD and real-time agent responses.
 *
 * Features:
 * - Mute/unmute controls
 * - Audio level visualization
 * - Connection status
 * - Agent speaking indicator
 */




// =============================================================================
// TYPES
// =============================================================================

export interface GameLiveKitVoiceModeViewProps {
  /** Agent name for display */
  agentName: string
  /** Whether microphone is muted */
  isMuted: boolean
  /** Whether agent is speaking */
  isAgentSpeaking?: boolean
  /** Callback to toggle mute */
  onToggleMute: () => void
  /** Callback to disconnect */
  onDisconnect: () => void
  /** Callback to switch to text mode */
  onSwitchToText: () => void
  /** Size variant */
  size?: 'compact' | 'full'
  /** Error message if any */
  error?: string | null
  /**
   * Layout variant. 'standard' renders the canonical mute/disconnect chrome.
   * 'podcast' renders dual-channel visualizer with minimal controls.
   */
  layout?: 'standard' | 'podcast'
  /** Pre-analysed audio data from LiveKit (use useLiveKitAudioAnalysis to feed). */
  audioData?: AudioAnalysisData | null
  /** Visualizer style preset (podcast layout). */
  visualizerStyle?: GameVisualizerStyle
  /** Optional avatar URL for the agent (podcast layout). */
  agentAvatarUrl?: string
  /** Open voice settings panel. */
  onOpenSettings?: () => void
}

// =============================================================================
// ANIMATIONS
// =============================================================================

const pulseAnimation = keyframes`
  0%, 100% {
    box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.4);
  }
  50% {
    box-shadow: 0 0 0 12px transparent;
  }
`

const speakingGlow = keyframes`
  0%, 100% {
    box-shadow: 0 0 20px rgba(59, 130, 246, 0.3);
  }
  50% {
    box-shadow: 0 0 40px rgba(59, 130, 246, 0.6);
  }
`

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const Container = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'compact' | 'full' }>(({ $size }) => ({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  padding: $size === 'compact' ? '16px' : '24px',
  gap: $size === 'compact' ? '12px' : '20px',
  background: 'linear-gradient(180deg, var(--game-surface-dark, rgba(10, 25, 41, 0.9)) 0%, var(--game-surface-medium, rgba(30, 41, 59, 0.8)) 100%)',
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  position: 'relative',
  minHeight: $size === 'compact' ? '120px' : '160px',
}))

const StatusBadge = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $variant: 'listening' | 'speaking' | 'muted' | 'warning' | 'error' }>(({ $variant }) => {
  const colors = {
    listening: { bg: 'rgba(16, 185, 129, 0.15)', text: '#10b981', border: 'rgba(16, 185, 129, 0.3)' },
    speaking: { bg: 'rgba(59, 130, 246, 0.15)', text: '#3b82f6', border: 'rgba(59, 130, 246, 0.3)' },
    muted: { bg: 'rgba(239, 68, 68, 0.15)', text: '#ef4444', border: 'rgba(239, 68, 68, 0.3)' },
    warning: { bg: 'rgba(245, 158, 11, 0.18)', text: '#f59e0b', border: 'rgba(245, 158, 11, 0.35)' },
    error: { bg: 'rgba(239, 68, 68, 0.2)', text: '#ef4444', border: 'rgba(239, 68, 68, 0.4)' },
  }
  const theme = colors[$variant]

  return {
    display: 'flex',
    alignItems: 'center',
    gap: '8px',
    padding: '6px 12px',
    borderRadius: '20px',
    background: theme.bg,
    border: `1px solid ${theme.border}`,
    color: theme.text,
    fontSize: '0.75rem',
    fontFamily: 'var(--game-font-body)',
    fontWeight: 500,
    textTransform: 'uppercase',
    letterSpacing: '0.05em',
  }
})

const MicButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{ $isMuted: boolean; $isListening: boolean }>(({ $isMuted, $isListening }) => ({
  width: 64,
  height: 64,
  backgroundColor: $isMuted
    ? 'rgba(239, 68, 68, 0.2)'
    : 'rgba(16, 185, 129, 0.2)',
  border: `2px solid ${$isMuted ? 'rgba(239, 68, 68, 0.5)' : 'rgba(16, 185, 129, 0.5)'}`,
  color: $isMuted ? '#ef4444' : '#10b981',
  transition: 'all 0.2s ease',
  animation: $isListening && !$isMuted ? `${pulseAnimation} 2s ease-in-out infinite` : 'none',

  '&:hover': {
    backgroundColor: $isMuted
      ? 'rgba(239, 68, 68, 0.3)'
      : 'rgba(16, 185, 129, 0.3)',
    transform: 'scale(1.05)',
  },

  '& .MuiSvgIcon-root': {
    fontSize: 28,
  },
}))

const DisconnectButton = styled(IconButton)({
  width: 48,
  height: 48,
  backgroundColor: 'rgba(239, 68, 68, 0.15)',
  border: '1px solid rgba(239, 68, 68, 0.3)',
  color: '#ef4444',
  transition: 'all 0.2s ease',

  '&:hover': {
    backgroundColor: 'rgba(239, 68, 68, 0.3)',
    transform: 'scale(1.05)',
  },

  '& .MuiSvgIcon-root': {
    fontSize: 22,
  },
})

const TextModeButton = styled(IconButton)({
  width: 48,
  height: 48,
  backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  color: 'var(--game-text-secondary, #94a3b8)',
  transition: 'all 0.2s ease',

  '&:hover': {
    backgroundColor: 'var(--game-surface-light, rgba(51, 65, 85, 0.6))',
    color: 'var(--game-text-primary, #ffffff)',
    transform: 'scale(1.05)',
  },

  '& .MuiSvgIcon-root': {
    fontSize: 20,
  },
})

const ControlsRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  gap: '16px',
})

const AgentIndicator = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $isSpeaking: boolean }>(({ $isSpeaking }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  padding: '8px 16px',
  borderRadius: '24px',
  background: $isSpeaking
    ? 'linear-gradient(135deg, rgba(59, 130, 246, 0.2) 0%, rgba(139, 92, 246, 0.2) 100%)'
    : 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  border: `1px solid ${$isSpeaking ? 'rgba(59, 130, 246, 0.4)' : 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))'}`,
  animation: $isSpeaking ? `${speakingGlow} 1.5s ease-in-out infinite` : 'none',
}))

const AgentName = styled(Typography)({
  fontSize: '0.875rem',
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
  fontWeight: 500,
})

const HelpText = styled(Typography)({
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  textAlign: 'center',
})

const PodcastContainer = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'compact' | 'full' }>(({ $size }) => ({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  padding: $size === 'compact' ? '24px 16px' : '40px 24px',
  gap: $size === 'compact' ? '16px' : '24px',
  background: 'radial-gradient(circle at 50% 35%, rgba(0, 240, 255, 0.06), transparent 60%), linear-gradient(180deg, var(--game-surface-dark, rgba(10, 25, 41, 0.95)) 0%, var(--game-surface-medium, rgba(30, 41, 59, 0.9)) 100%)',
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  position: 'relative',
  minHeight: $size === 'compact' ? '320px' : '420px',
  width: '100%',
}))

const PodcastChannel = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $active: boolean }>(({ $active }) => ({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  gap: '8px',
  padding: '12px 16px',
  borderRadius: '16px',
  border: `1px solid ${$active ? 'var(--game-primary, #00f0ff)' : 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))'}`,
  background: $active ? 'rgba(0, 240, 255, 0.04)' : 'transparent',
  transition: 'border-color 0.2s ease, background 0.2s ease',
  width: '100%',
  maxWidth: '480px',
}))

const ChannelHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '12px',
  width: '100%',
  justifyContent: 'center',
})

const ChannelLabel = styled(Typography)({
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  textTransform: 'uppercase',
  letterSpacing: '0.1em',
})

const ChannelName = styled(Typography)({
  fontSize: '0.9rem',
  fontWeight: 600,
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
})

const AvatarDisc = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $active: boolean }>(({ $active }) => ({
  width: 56,
  height: 56,
  borderRadius: '50%',
  overflow: 'hidden',
  border: `2px solid ${$active ? 'var(--game-primary, #00f0ff)' : 'var(--game-border-medium, rgba(0, 240, 255, 0.3))'}`,
  boxShadow: $active ? '0 0 24px rgba(0, 240, 255, 0.5)' : '0 0 0 transparent',
  transition: 'box-shadow 0.3s ease, border-color 0.2s ease',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  '& img': { width: '100%', height: '100%', objectFit: 'cover' },
}))

// =============================================================================
// COMPONENT
// =============================================================================

export function GameLiveKitVoiceModeView({
  agentName,
  isMuted,
  isAgentSpeaking = false,
  onToggleMute,
  onDisconnect,
  onSwitchToText,
  size = 'full',
  error,
  layout = 'standard',
  audioData = null,
  visualizerStyle = 'neon',
  agentAvatarUrl,
  onOpenSettings,
}: GameLiveKitVoiceModeViewProps) {
  const errorDisplay = getVoiceErrorDisplay(error)
  // Determine status
  const isListening = !isMuted && !isAgentSpeaking

  // Get status variant
  const getStatusVariant = (): 'listening' | 'speaking' | 'muted' | 'warning' | 'error' => {
    if (errorDisplay?.kind === 'agent_unavailable') return 'warning'
    if (errorDisplay) return 'error'
    if (isMuted) return 'muted'
    if (isAgentSpeaking) return 'speaking'
    return 'listening'
  }

  // Get status text
  const getStatusText = (): string => {
    if (errorDisplay) return errorDisplay.label
    if (isMuted) return 'Muted'
    if (isAgentSpeaking) return `${agentName} speaking`
    return 'Listening'
  }

  if (layout === 'podcast') {
    return (
      <PodcastContainer $size={size} role="region" aria-label={`Podcast voice chat with ${agentName}`}>
        <StatusBadge $variant={getStatusVariant()}>
          {getStatusVariant() === 'listening' && (
            <motion.span animate={{ scale: [1, 1.2, 1] }} transition={{ duration: 1.5, repeat: Infinity }}>
              ●
            </motion.span>
          )}
          {getStatusText()}
        </StatusBadge>

        {/* Agent channel */}
        <PodcastChannel
          $active={isAgentSpeaking}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.25 }}
        >
          <ChannelHeader>
            <AvatarDisc $active={isAgentSpeaking} aria-hidden>
              {agentAvatarUrl ? <img src={agentAvatarUrl} alt="" /> : <MicIcon sx={{ color: 'var(--game-primary)' }} />}
            </AvatarDisc>
            <Box sx={{ display: 'flex', flexDirection: 'column' }}>
              <ChannelLabel>Agent</ChannelLabel>
              <ChannelName>{agentName}</ChannelName>
            </Box>
          </ChannelHeader>
          <Box sx={{ width: '100%', display: 'flex', justifyContent: 'center', mt: 1 }}>
            <GameAudioVisualizer
              type="bars"
              style={visualizerStyle}
              size={size === 'compact' ? 'md' : 'lg'}
              audioData={audioData}
              glow
              showContainer={false}
            />
          </Box>
        </PodcastChannel>

        {/* User channel */}
        <PodcastChannel
          $active={!isMuted}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.25, delay: 0.05 }}
        >
          <ChannelHeader>
            <Box sx={{ display: 'flex', flexDirection: 'column' }}>
              <ChannelLabel>You</ChannelLabel>
              <ChannelName>{isMuted ? 'Muted' : 'Live'}</ChannelName>
            </Box>
            <MicButton
              $isMuted={isMuted}
              $isListening={isListening}
              onClick={onToggleMute}
              aria-label={isMuted ? 'Unmute microphone' : 'Mute microphone'}
            >
              {isMuted ? <MicOffIcon /> : <MicIcon />}
            </MicButton>
          </ChannelHeader>
          {!isMuted && (
            <Box sx={{ width: '100%', display: 'flex', justifyContent: 'center', mt: 1 }}>
              <GameAudioVisualizer
                type="waveform"
                style={visualizerStyle}
                size={size === 'compact' ? 'sm' : 'md'}
                useMicrophone
                glow={!isMuted}
                showContainer={false}
              />
            </Box>
          )}
        </PodcastChannel>

        {/* Bottom controls */}
        <ControlsRow>
          <DisconnectButton onClick={onDisconnect} aria-label="End voice call" title="End call">
            <CallEndIcon />
          </DisconnectButton>
          {onOpenSettings && (
            <TextModeButton onClick={onOpenSettings} aria-label="Voice settings" title="Voice settings">
              <ChatIcon />
            </TextModeButton>
          )}
          <TextModeButton onClick={onSwitchToText} aria-label="Switch to text chat" title="Switch to text">
            <ChatIcon />
          </TextModeButton>
        </ControlsRow>

        <HelpText>
          {errorDisplay?.message ||
            (isMuted
              ? 'Click the mic to unmute and start talking'
              : 'Speak naturally — the agent will respond when you pause')}
        </HelpText>
      </PodcastContainer>
    )
  }

  return (
    <Container $size={size}>
      {/* Status Badge */}
      <StatusBadge $variant={getStatusVariant()}>
        {getStatusVariant() === 'listening' && (
          <motion.span
            animate={{ scale: [1, 1.2, 1] }}
            transition={{ duration: 1.5, repeat: Infinity }}
          >
            ●
          </motion.span>
        )}
        {getStatusText()}
      </StatusBadge>

      {/* Agent Speaking Indicator */}
      <AgentIndicator $isSpeaking={isAgentSpeaking}>
        {isAgentSpeaking && (
          <GameAudioVisualizer
            type="bars"
            style={visualizerStyle}
            size="sm"
            audioData={audioData}
            glow
          />
        )}
        <AgentName>{agentName}</AgentName>
      </AgentIndicator>

      {/* Controls */}
      <ControlsRow>
        <TextModeButton
          onClick={onSwitchToText}
          aria-label="Switch to text chat"
          title="Switch to text"
        >
          <ChatIcon />
        </TextModeButton>

        <MicButton
          onClick={onToggleMute}
          $isMuted={isMuted}
          $isListening={isListening}
          aria-label={isMuted ? 'Unmute microphone' : 'Mute microphone'}
        >
          {isMuted ? <MicOffIcon /> : <MicIcon />}
        </MicButton>

        <DisconnectButton
          onClick={onDisconnect}
          aria-label="End voice call"
          title="End call"
        >
          <CallEndIcon />
        </DisconnectButton>
      </ControlsRow>

      {/* Help Text */}
      <HelpText>
        {errorDisplay?.message || (isMuted
          ? 'Click the mic to unmute and start talking'
          : 'Speak naturally — the agent will respond when you pause')}
      </HelpText>
    </Container>
  )
}

export default GameLiveKitVoiceModeView
