import React, { useCallback, useMemo } from 'react'
import CloseIcon from '@mui/icons-material/Close'
import WaveIcon from '@mui/icons-material/GraphicEq'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import StopIcon from '@mui/icons-material/Stop'
import {
  Box,
  IconButton,
  Typography,
  alpha,
  keyframes
} from '@mui/material'
import type { ConversationContext } from '../../services/chatSessionService'
import { SafeAvatar } from '../common/SafeAvatar'
import AudioRing, { type AudioRingState } from './AudioRing'
import { useVoiceChat } from './useVoiceChat'
import { GameTooltip } from '../game'
/**
 * VoiceChatBubble
 *
 * Reusable voice chat bubble with rich state visualization.
 * Used on landing page orbiting agents and content sidebar.
 *
 * Features:
 * - Audio-reactive ring visualization
 * - Clear state indicators (idle, connecting, listening, speaking, error)
 * - Optional expanded view with agent info and controls
 * - Click to toggle voice recording
 */

export type VoiceChatBubbleVariant = 'compact' | 'expanded' | 'inline'

export interface VoiceChatBubbleProps {
  agentId: number
  ecosystemId: number
  agentName: string
  ecosystemName?: string
  agentAvatar?: string
  ecosystemLogo?: string
  size?: 'sm' | 'md' | 'lg' | 'xl'
  variant?: VoiceChatBubbleVariant
  context?: ConversationContext
  disabled?: boolean
  showLabel?: boolean
  onConversationCreated?: (conversationId: number) => void
  onDisconnect?: () => void
}

const sizeMap = {
  sm: 60,
  md: 80,
  lg: 100,
  xl: 140,
} as const

// Pulse animation for active states
const pulse = keyframes`
  0%, 100% { opacity: 0.6; }
  50% { opacity: 1; }
`

// Waveform animation
const wave = keyframes`
  0%, 100% { transform: scaleY(0.4); }
  50% { transform: scaleY(1); }
`

// State labels for display
const stateLabels: Record<AudioRingState, string> = {
  idle: 'Click to speak',
  connecting: 'Connecting...',
  listening: 'Listening...',
  processing: 'Thinking...',
  speaking: 'Speaking...',
  error: 'Error',
}

// State colors matching AudioRing
const stateColors: Record<AudioRingState, string> = {
  idle: '#6b7280',
  connecting: '#f59e0b',
  listening: '#3b82f6',
  processing: '#06b6d4',
  speaking: '#8b5cf6',
  error: '#ef4444',
}

export default function VoiceChatBubble({
  agentId,
  ecosystemId,
  agentName,
  ecosystemName,
  agentAvatar,
  ecosystemLogo,
  size = 'md',
  variant = 'compact',
  context,
  disabled = false,
  showLabel = false,
  onConversationCreated,
  onDisconnect,
}: VoiceChatBubbleProps) {
  const bubbleSize = sizeMap[size]

  // Force public guest conversations for voice chat
  const forcedContext: ConversationContext = useMemo(
    () => ({
      source: context?.source || 'voice_chat',
      source_url: context?.source_url || window.location.pathname,
      source_component: context?.source_component || 'VoiceChatBubble',
      origin: context?.origin || 'user_initiated',
      extra: {
        ...(context?.extra || {}),
        guest_visibility: 'public',
      },
    }),
    [context]
  )

  const {
    ringState,
    audioLevel,
    conversationId,
    error,
    isRecording,
    toggleRecording,
    disconnect,
  } = useVoiceChat({
    agentId,
    ecosystemId,
    agentName,
    isPublicAgent: true,
    context: forcedContext,
    disabled,
    onConversationCreated,
  })

  const handleClick = useCallback(async () => {
    if (!disabled) {
      await toggleRecording()
    }
  }, [toggleRecording, disabled])

  const handleDisconnect = useCallback(() => {
    disconnect()
    onDisconnect?.()
  }, [disconnect, onDisconnect])

  const isActive = ringState !== 'idle' && ringState !== 'error'
  const hasSession = !!conversationId

  // Center content based on state
  const centerContent = useMemo(() => {
    if (error) {
      return (
        <GameTooltip title={error}>
          <MicOffIcon sx={{ fontSize: bubbleSize * 0.4, color: stateColors.error }} />
        </GameTooltip>
      )
    }

    // Show waveform when speaking
    if (ringState === 'speaking') {
      return (
        <Box sx={{ display: 'flex', gap: 0.5, alignItems: 'center', justifyContent: 'center' }}>
          {[0, 1, 2, 3, 4].map((i) => (
            <Box
              key={i}
              sx={{
                width: bubbleSize * 0.04,
                height: bubbleSize * 0.25,
                bgcolor: stateColors.speaking,
                borderRadius: 1,
                animation: `${wave} 0.5s ease-in-out infinite`,
                animationDelay: `${i * 0.1}s`,
              }}
            />
          ))}
        </Box>
      )
    }

    // Show listening indicator
    if (ringState === 'listening') {
      return <MicIcon sx={{ fontSize: bubbleSize * 0.45, color: stateColors.listening }} />
    }

    // Show connecting spinner effect
    if (ringState === 'connecting') {
      return (
        <WaveIcon
          sx={{
            fontSize: bubbleSize * 0.4,
            color: stateColors.connecting,
            animation: `${pulse} 1s ease-in-out infinite`,
          }}
        />
      )
    }

    // Processing/thinking state - show pulsing dots
    if (ringState === 'processing') {
      return (
        <Box sx={{ display: 'flex', gap: 0.5, alignItems: 'center', justifyContent: 'center' }}>
          {[0, 1, 2].map((i) => (
            <Box
              key={i}
              sx={{
                width: bubbleSize * 0.06,
                height: bubbleSize * 0.06,
                borderRadius: '50%',
                bgcolor: stateColors.processing,
                animation: `${pulse} 1s ease-in-out infinite`,
                animationDelay: `${i * 0.2}s`,
              }}
            />
          ))}
        </Box>
      )
    }

    // Idle: show avatar or mic icon
    if (agentAvatar) {
      return <SafeAvatar src={agentAvatar} alt={agentName} variant_size="small" sx={{ width: '100%', height: '100%' }} />
    }
    if (ecosystemLogo) {
      return (
        <SafeAvatar
          src={ecosystemLogo}
          alt={ecosystemName || agentName}
          variant_size="small"
          sx={{ width: '100%', height: '100%' }}
        />
      )
    }
    return <MicIcon sx={{ fontSize: bubbleSize * 0.4, color: stateColors.idle }} />
  }, [
    agentAvatar,
    agentName,
    bubbleSize,
    ecosystemLogo,
    ecosystemName,
    error,
    ringState,
  ])

  // Compact variant - just the bubble
  if (variant === 'compact') {
    return (
      <GameTooltip title={`Voice chat with ${agentName}`} placement="top">
        <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 1 }}>
          <AudioRing
            size={bubbleSize}
            audioLevel={audioLevel}
            state={ringState as AudioRingState}
            onClick={handleClick}
            disabled={disabled}
          >
            {centerContent}
          </AudioRing>
          {showLabel && (
            <Typography
              variant="caption"
              sx={{
                color: alpha('#fff', 0.7),
                fontSize: bubbleSize * 0.12,
                textAlign: 'center',
                maxWidth: bubbleSize * 1.5,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
              }}
            >
              {agentName}
            </Typography>
          )}
        </Box>
      </GameTooltip>
    )
  }

  // Expanded variant - bubble with status and controls
  if (variant === 'expanded') {
    return (
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 2,
          p: 2,
          borderRadius: 3,
          bgcolor: alpha('#000', 0.2),
          backdropFilter: 'blur(8px)',
          border: '1px solid',
          borderColor: alpha(stateColors[ringState], 0.3),
          transition: 'all 0.3s ease',
        }}
      >
        {/* Agent name */}
        <Typography
          variant="subtitle2"
          sx={{
            fontFamily: 'var(--game-font-heading)',
            fontWeight: 700,
            color: 'var(--game-text-primary)',
            textAlign: 'center',
          }}
        >
          {agentName}
        </Typography>

        {/* Voice bubble */}
        <AudioRing
          size={bubbleSize}
          audioLevel={audioLevel}
          state={ringState as AudioRingState}
          onClick={handleClick}
          disabled={disabled}
        >
          {centerContent}
        </AudioRing>

        {/* Status label */}
        <Typography
          variant="caption"
          sx={{
            color: stateColors[ringState],
            fontWeight: 600,
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
            animation: isActive ? `${pulse} 2s ease-in-out infinite` : 'none',
          }}
        >
          {stateLabels[ringState]}
        </Typography>

        {/* Disconnect button when active */}
        {hasSession && (
          <IconButton
            size="small"
            onClick={handleDisconnect}
            sx={{
              color: 'var(--game-text-muted)',
              '&:hover': { color: 'var(--game-danger)' },
            }}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        )}
      </Box>
    )
  }

  // Inline variant - horizontal layout for sidebars
  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        gap: 2,
        p: 2,
        borderRadius: 2,
        bgcolor: alpha('#000', 0.3),
        backdropFilter: 'blur(8px)',
        border: '1px solid',
        borderColor: isActive ? alpha(stateColors[ringState], 0.5) : 'var(--game-border-subtle)',
        transition: 'all 0.3s ease',
      }}
    >
      {/* Voice bubble (smaller for inline) */}
      <AudioRing
        size={size === 'xl' ? 100 : size === 'lg' ? 80 : 64}
        audioLevel={audioLevel}
        state={ringState as AudioRingState}
        onClick={handleClick}
        disabled={disabled}
      >
        {centerContent}
      </AudioRing>

      {/* Info section */}
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography
          variant="subtitle2"
          sx={{
            fontFamily: 'var(--game-font-heading)',
            fontWeight: 700,
            color: 'var(--game-text-primary)',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {agentName}
        </Typography>
        <Typography
          variant="caption"
          sx={{
            color: stateColors[ringState],
            fontWeight: 500,
            display: 'flex',
            alignItems: 'center',
            gap: 0.5,
          }}
        >
          {ringState === 'listening' && <MicIcon sx={{ fontSize: 12 }} />}
          {ringState === 'speaking' && <WaveIcon sx={{ fontSize: 12 }} />}
          {stateLabels[ringState]}
        </Typography>
        {ecosystemName && (
          <Typography
            variant="caption"
            sx={{ color: 'var(--game-text-muted)', fontSize: '0.65rem' }}
          >
            {ecosystemName}
          </Typography>
        )}
      </Box>

      {/* Controls */}
      {hasSession && (
        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 0.5 }}>
          <IconButton
            size="small"
            onClick={handleClick}
            sx={{
              bgcolor: isRecording ? alpha(stateColors.listening, 0.2) : 'transparent',
              color: isRecording ? stateColors.listening : 'var(--game-text-muted)',
              '&:hover': {
                bgcolor: alpha(stateColors.listening, 0.3),
              },
            }}
          >
            {isRecording ? <StopIcon fontSize="small" /> : <MicIcon fontSize="small" />}
          </IconButton>
          <IconButton
            size="small"
            onClick={handleDisconnect}
            sx={{
              color: 'var(--game-text-muted)',
              '&:hover': { color: 'var(--game-danger)' },
            }}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </Box>
      )}
    </Box>
  )
}
