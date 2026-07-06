import { useCallback, useEffect } from 'react'
import ToolIcon from '@mui/icons-material/Build'
import CallEndIcon from '@mui/icons-material/CallEnd'
import CompletedIcon from '@mui/icons-material/CheckCircle'
import ErrorIcon from '@mui/icons-material/Error'
import PendingIcon from '@mui/icons-material/HourglassEmpty'
import KeyboardIcon from '@mui/icons-material/Keyboard'
import MicIcon from '@mui/icons-material/Mic'
import StopIcon from '@mui/icons-material/Stop'
import SpeakingIcon from '@mui/icons-material/VolumeUp'
import {
  Box,
  IconButton,
  Typography,
  keyframes,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { VoiceProcessingStatus, VoiceToolUsage } from '../../services/voiceService'
import { shouldForwardTransientProp } from '../../utils/styled'
import { getVoiceErrorDisplay } from '../../utils/voiceErrorDisplay'
import { GameAudioVisualizer, type GameVisualizerStyle } from './GameAudioVisualizer'
import { GameTooltip } from '../game'
import { AgentAvatar } from '../avatar/AgentAvatar'

/**
 * GameVoiceModeView Component
 *
 * Clean, focused voice chat interface with two interaction modes:
 * 1. Click-to-talk: Click to start, click to send
 * 2. Push-to-talk: Hold to record, release to send
 *
 * Design principles:
 * - One primary action button
 * - Clear text labels for current state and next action
 * - Minimal visual clutter
 * - Obvious state transitions
 */

/** Voice interaction mode */
export type VoiceInteractionMode = 'click-to-talk' | 'push-to-talk'

/** Voice activity state for UI */
export type VoiceModeState = 'ready' | 'recording' | 'processing' | 'speaking' | 'error'

/** Props for GameVoiceModeView */
export interface GameVoiceModeViewProps {
  /** Current voice state */
  state: VoiceModeState
  /** Interaction mode */
  interactionMode: VoiceInteractionMode
  /** Current audio input level (0-1) */
  audioLevel: number
  /** Error message if any */
  error?: string | null
  /** Agent name for display */
  agentName: string
  /** Start recording callback */
  onStartRecording: () => void
  /** Stop recording and send callback */
  onStopRecording: () => void
  /** Disconnect voice callback */
  onDisconnect: () => void
  /** Switch to text mode callback */
  onSwitchToText: () => void
  /** Current transcript being recorded */
  currentTranscript?: string
  /** Agent's response being spoken */
  currentResponse?: string
  /** Keyboard shortcut key for push-to-talk (default: Space) */
  pushToTalkKey?: string
  /** Size variant */
  size?: 'compact' | 'full'
  /**
   * Layout variant. 'standard' renders the canonical mic-button view.
   * 'podcast' renders a centred dual-channel visualizer layout suitable for
   * hands-free, listen-along usage (with avatar/agent image and minimal
   * controls).
   */
  layout?: 'standard' | 'podcast'
  /**
   * Audio element to visualize for the agent's TTS output (podcast layout).
   * If absent, agent visualizer renders an idle state.
   */
  agentAudioElement?: HTMLAudioElement | null
  /** Visualizer style preset (podcast layout). */
  visualizerStyle?: GameVisualizerStyle
  /** Optional avatar URL for the agent (podcast layout). */
  agentAvatarUrl?: string
  /**
   * Agent ID — used by `<AgentAvatar>` to seed deterministic
   * boring-avatars rendering when no `agentAvatarUrl` is provided.
   * Optional; falls back to seeding from `agentSlug` or `agentName`.
   */
  agentId?: number
  /**
   * Agent slug — preferred seed for `<AgentAvatar>`. Two agents with
   * the same display name across ecosystems still get distinct
   * procedural identities via the slug.
   */
  agentSlug?: string
  /**
   * Procedural-avatar config from `_sanitize_agent`. Drives the
   * boring-avatars palette so the voice modal inherits the same
   * per-tenant treatment as discovery / chat (PR #502 / PR #504).
   */
  agentAvatarConfig?: unknown
  /** Tool usages from agent response */
  toolUsages?: VoiceToolUsage[]
  /** Current processing status for granular feedback */
  processingStatus?: VoiceProcessingStatus
  /** Human-readable status message from backend */
  statusMessage?: string
  /** Open voice settings panel (renders gear icon when provided). */
  onOpenSettings?: () => void
}

// Pulsing animation for recording state
const pulseRecording = keyframes`
  0%, 100% {
    box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.4);
  }
  50% {
    box-shadow: 0 0 0 20px rgba(239, 68, 68, 0);
  }
`

// Breathing animation for ready state
const breatheReady = keyframes`
  0%, 100% {
    transform: scale(1);
    box-shadow: 0 0 30px rgba(59, 130, 246, 0.3);
  }
  50% {
    transform: scale(1.02);
    box-shadow: 0 0 40px rgba(59, 130, 246, 0.5);
  }
`

// Wave animation for speaking
const speakingPulse = keyframes`
  0%, 100% {
    opacity: 0.6;
  }
  50% {
    opacity: 1;
  }
`

const VoiceModeContainer = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'compact' | 'full' }>(({ $size }) => ({
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  padding: $size === 'compact' ? '20px 16px' : '32px 16px',
  gap: $size === 'compact' ? '16px' : '24px',
  background: 'linear-gradient(180deg, var(--game-surface-dark, rgba(10, 25, 41, 0.95)) 0%, var(--game-surface-medium, rgba(30, 41, 59, 0.9)) 100%)',
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  position: 'relative',
  minHeight: $size === 'compact' ? '160px' : '220px',
}))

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
  justifyContent: 'center',
  gap: '8px',
  padding: '12px 16px',
  borderRadius: '16px',
  border: `1px solid ${$active ? 'var(--game-primary, #00f0ff)' : 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))'}`,
  background: $active ? 'rgba(0, 240, 255, 0.04)' : 'transparent',
  transition: 'border-color 0.2s ease, background 0.2s ease',
  width: '100%',
  maxWidth: '480px',
}))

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

const AgentAvatarDisc = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $active: boolean }>(({ $active }) => ({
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
  '& img': {
    width: '100%',
    height: '100%',
    objectFit: 'cover',
  },
}))

const MainButton = styled(motion.button)<{
  $state: VoiceModeState
  $size: 'compact' | 'full'
}>(({ $state, $size }) => {
  const buttonSize = $size === 'compact' ? 80 : 100
  const iconSize = $size === 'compact' ? 36 : 44

  const getColors = () => {
    switch ($state) {
      case 'recording':
        return {
          bg: 'var(--game-error, #ef4444)',
          border: 'rgba(239, 68, 68, 0.6)',
          shadow: 'rgba(239, 68, 68, 0.4)',
        }
      case 'processing':
        return {
          bg: 'var(--game-warning, #f59e0b)',
          border: 'rgba(245, 158, 11, 0.6)',
          shadow: 'rgba(245, 158, 11, 0.4)',
        }
      case 'speaking':
        return {
          bg: 'var(--game-secondary, #8b5cf6)',
          border: 'rgba(139, 92, 246, 0.6)',
          shadow: 'rgba(139, 92, 246, 0.4)',
        }
      case 'error':
        return {
          bg: 'var(--game-surface-medium, #374151)',
          border: 'rgba(239, 68, 68, 0.6)',
          shadow: 'rgba(239, 68, 68, 0.2)',
        }
      default: // ready
        return {
          bg: 'var(--game-primary, #3b82f6)',
          border: 'rgba(59, 130, 246, 0.6)',
          shadow: 'rgba(59, 130, 246, 0.4)',
        }
    }
  }

  const colors = getColors()

  return {
    width: buttonSize,
    height: buttonSize,
    borderRadius: '50%',
    border: `3px solid ${colors.border}`,
    backgroundColor: colors.bg,
    color: 'white',
    cursor: $state === 'processing' || $state === 'speaking' ? 'default' : 'pointer',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    outline: 'none',
    fontFamily: 'inherit',
    transition: 'background-color 0.2s ease, border-color 0.2s ease',
    boxShadow: `0 0 30px ${colors.shadow}`,

    animation:
      $state === 'recording'
        ? `${pulseRecording} 1.5s ease-out infinite`
        : $state === 'ready'
          ? `${breatheReady} 3s ease-in-out infinite`
          : $state === 'speaking'
            ? `${speakingPulse} 1s ease-in-out infinite`
            : 'none',

    '&:hover:not(:disabled)': {
      filter: 'brightness(1.1)',
    },

    '&:active:not(:disabled)': {
      transform: 'scale(0.95)',
    },

    '&:disabled': {
      opacity: 0.7,
      cursor: 'not-allowed',
    },

    '& .MuiSvgIcon-root': {
      fontSize: iconSize,
    },

    // Touch-friendly
    '@media (pointer: coarse)': {
      minWidth: Math.max(buttonSize, 80),
      minHeight: Math.max(buttonSize, 80),
    },
  }
})

const StateLabel = styled(Typography, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'compact' | 'full' }>(({ $size }) => ({
  fontSize: $size === 'compact' ? '0.9rem' : '1rem',
  fontWeight: 600,
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-heading)',
  textAlign: 'center',
}))

const InstructionLabel = styled(Typography, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'compact' | 'full' }>(({ $size }) => ({
  fontSize: $size === 'compact' ? '0.75rem' : '0.85rem',
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
  textAlign: 'center',
  maxWidth: '280px',
}))

const TranscriptBox = styled(motion.div)({
  maxWidth: '90%',
  padding: '10px 16px',
  borderRadius: '12px',
  background: 'var(--game-surface-medium, rgba(30, 41, 59, 0.8))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  textAlign: 'center',
})

const TranscriptText = styled(Typography)({
  fontSize: '0.9rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-primary, #ffffff)',
  lineHeight: 1.5,
  maxHeight: '80px',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
})

const AudioLevelBar = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $level: number }>(({ $level }) => ({
  position: 'absolute',
  bottom: 0,
  left: 0,
  right: 0,
  height: '4px',
  background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.8))',
  overflow: 'hidden',

  '&::after': {
    content: '""',
    position: 'absolute',
    left: 0,
    top: 0,
    bottom: 0,
    width: `${$level * 100}%`,
    background: 'linear-gradient(90deg, var(--game-success, #10b981), var(--game-primary, #3b82f6))',
    transition: 'width 0.1s ease-out',
  },
}))

const BottomActions = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  gap: '16px',
})

const ActionButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{ $variant?: 'danger' | 'subtle' }>(({ $variant = 'subtle' }) => ({
  padding: '10px',
  color: $variant === 'danger' ? 'var(--game-error, #ef4444)' : 'var(--game-text-muted, #64748b)',
  background: $variant === 'danger' ? 'rgba(239, 68, 68, 0.15)' : 'transparent',
  border: `1px solid ${$variant === 'danger' ? 'rgba(239, 68, 68, 0.3)' : 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))'}`,
  borderRadius: '12px',
  transition: 'all 0.2s ease',

  '&:hover': {
    background: $variant === 'danger' ? 'var(--game-error, #ef4444)' : 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
    color: 'var(--game-text-primary, #ffffff)',
  },
}))

const ActionLabel = styled(Typography)({
  fontSize: '0.7rem',
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
})

// Tool activity container
const ToolActivityContainer = styled(motion.div)({
  display: 'flex',
  flexDirection: 'column',
  gap: '6px',
  width: '100%',
  maxWidth: '320px',
  padding: '10px 16px',
  borderRadius: '12px',
  background: 'var(--game-surface-medium, rgba(30, 41, 59, 0.8))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
})

const ToolActivityHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '6px',
  marginBottom: '4px',
})

const ToolActivityTitle = styled(Typography)({
  fontSize: '0.75rem',
  fontWeight: 600,
  color: 'var(--game-text-secondary, #94a3b8)',
  fontFamily: 'var(--game-font-body)',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
})

const ToolItem = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $status: 'called' | 'completed' | 'error' }>(({ $status }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  padding: '6px 10px',
  borderRadius: '8px',
  background:
    $status === 'completed'
      ? 'rgba(16, 185, 129, 0.15)'
      : $status === 'error'
        ? 'rgba(239, 68, 68, 0.15)'
        : 'rgba(245, 158, 11, 0.15)',
  border: `1px solid ${
    $status === 'completed'
      ? 'rgba(16, 185, 129, 0.3)'
      : $status === 'error'
        ? 'rgba(239, 68, 68, 0.3)'
        : 'rgba(245, 158, 11, 0.3)'
  }`,
}))

const ToolName = styled(Typography)({
  fontSize: '0.8rem',
  fontWeight: 500,
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-body)',
  flex: 1,
})

const ToolStatusIcon = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $status: 'called' | 'completed' | 'error' }>(({ $status }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  color:
    $status === 'completed'
      ? 'var(--game-success, #10b981)'
      : $status === 'error'
        ? 'var(--game-error, #ef4444)'
        : 'var(--game-warning, #f59e0b)',
  '& .MuiSvgIcon-root': {
    fontSize: '1rem',
  },
}))

/** Get display text for current state with processing status */
function getStateDisplay(
  state: VoiceModeState,
  agentName: string,
  processingStatus: VoiceProcessingStatus,
  statusMessage: string
): { label: string; sublabel: string } {
  // Use backend status message if available during processing
  if (state === 'processing' && statusMessage) {
    // Map processing status to more descriptive labels
    const statusLabels: Record<VoiceProcessingStatus, string> = {
      idle: 'Processing...',
      stt_start: 'Transcribing...',
      stt_complete: 'Transcribed',
      agent_thinking: 'Thinking...',
      tool_call: 'Using tools...',
      tool_result: 'Tool complete',
      agent_generating: 'Generating response...',
      tts_start: 'Speaking...',
      tts_end: 'Done',
    }
    return {
      label: statusLabels[processingStatus] || statusMessage,
      sublabel: statusMessage
    }
  }

  switch (state) {
    case 'recording':
      return { label: 'Listening...', sublabel: 'Tap to send' }
    case 'processing':
      return { label: 'Processing...', sublabel: 'Please wait' }
    case 'speaking':
      return { label: `${agentName} is speaking`, sublabel: 'Wait for response' }
    case 'error':
      return { label: 'Error', sublabel: 'Something went wrong' }
    default:
      return { label: 'Ready', sublabel: 'Tap to speak' }
  }
}

/** Get display text for push-to-talk mode */
function getPushToTalkDisplay(
  state: VoiceModeState,
  agentName: string,
  key: string,
  processingStatus: VoiceProcessingStatus,
  statusMessage: string
): { label: string; sublabel: string } {
  // Use backend status message if available during processing
  if (state === 'processing' && statusMessage) {
    const statusLabels: Record<VoiceProcessingStatus, string> = {
      idle: 'Processing...',
      stt_start: 'Transcribing...',
      stt_complete: 'Transcribed',
      agent_thinking: 'Thinking...',
      tool_call: 'Using tools...',
      tool_result: 'Tool complete',
      agent_generating: 'Generating response...',
      tts_start: 'Speaking...',
      tts_end: 'Done',
    }
    return {
      label: statusLabels[processingStatus] || statusMessage,
      sublabel: statusMessage
    }
  }

  switch (state) {
    case 'recording':
      return { label: 'Listening...', sublabel: 'Release to send' }
    case 'processing':
      return { label: 'Processing...', sublabel: 'Please wait' }
    case 'speaking':
      return { label: `${agentName} is speaking`, sublabel: 'Wait for response' }
    case 'error':
      return { label: 'Error', sublabel: 'Something went wrong' }
    default:
      return { label: 'Ready', sublabel: `Hold ${key === ' ' ? 'Space' : key} to speak` }
  }
}

/**
 * GameVoiceModeView - Clean voice chat interface
 *
 * One button to rule them all. Clear states. Simple interactions.
 */
export function GameVoiceModeView({
  state,
  interactionMode,
  audioLevel,
  error,
  agentName,
  onStartRecording,
  onStopRecording,
  onDisconnect,
  onSwitchToText,
  currentTranscript,
  currentResponse,
  pushToTalkKey = ' ',
  size = 'full',
  layout = 'standard',
  agentAudioElement = null,
  visualizerStyle = 'neon',
  agentAvatarUrl,
  agentId,
  agentSlug,
  agentAvatarConfig,
  toolUsages = [],
  processingStatus = 'idle',
  statusMessage = '',
  onOpenSettings,
}: GameVoiceModeViewProps) {
  const errorDisplay = getVoiceErrorDisplay(error)
  const visualState: VoiceModeState =
    state === 'error' && errorDisplay?.kind === 'agent_unavailable' ? 'ready' : state

  // Get display text based on mode
  const display = interactionMode === 'push-to-talk'
    ? getPushToTalkDisplay(visualState, agentName, pushToTalkKey, processingStatus, statusMessage)
    : getStateDisplay(visualState, agentName, processingStatus, statusMessage)

  // Override with error message if present
  const displayLabel = errorDisplay?.label || (error ? 'Connection issue' : display.label)
  const displaySublabel = errorDisplay?.message || (error ? 'Try again or switch to text' : display.sublabel)

  // Handle main button click (click-to-talk mode)
  const handleMainButtonClick = useCallback(() => {
    if (interactionMode !== 'click-to-talk') return
    if (state === 'processing' || state === 'speaking') return

    if (state === 'recording') {
      onStopRecording()
    } else {
      onStartRecording()
    }
  }, [interactionMode, state, onStartRecording, onStopRecording])

  // Handle main button press/release (push-to-talk mode)
  const handleMouseDown = useCallback(() => {
    if (interactionMode !== 'push-to-talk') return
    if (state === 'processing' || state === 'speaking') return
    onStartRecording()
  }, [interactionMode, state, onStartRecording])

  const handleMouseUp = useCallback(() => {
    if (interactionMode !== 'push-to-talk') return
    if (state === 'recording') {
      onStopRecording()
    }
  }, [interactionMode, state, onStopRecording])

  // Keyboard support for push-to-talk
  useEffect(() => {
    if (interactionMode !== 'push-to-talk') return

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === pushToTalkKey && !e.repeat) {
        if (state === 'processing' || state === 'speaking') return
        e.preventDefault()
        onStartRecording()
      }
    }

    const handleKeyUp = (e: KeyboardEvent) => {
      if (e.key === pushToTalkKey) {
        e.preventDefault()
        if (state === 'recording') {
          onStopRecording()
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    window.addEventListener('keyup', handleKeyUp)

    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      window.removeEventListener('keyup', handleKeyUp)
    }
  }, [interactionMode, pushToTalkKey, state, onStartRecording, onStopRecording])

  // Determine button icon
  const getButtonIcon = () => {
    switch (visualState) {
      case 'recording':
        return interactionMode === 'click-to-talk' ? <StopIcon /> : <MicIcon />
      case 'speaking':
        return <SpeakingIcon />
      default:
        return <MicIcon />
    }
  }

  // Get tool status icon
  const getToolStatusIcon = (status: 'called' | 'completed' | 'error') => {
    switch (status) {
      case 'completed':
        return <CompletedIcon />
      case 'error':
        return <ErrorIcon />
      default:
        return <PendingIcon />
    }
  }

  // Format tool name for display
  const formatToolName = (name: string) => {
    // Convert snake_case or camelCase to title case with spaces
    return name
      .replace(/_/g, ' ')
      .replace(/([a-z])([A-Z])/g, '$1 $2')
      .replace(/\b\w/g, (c) => c.toUpperCase())
  }

  // Show tool activity during processing or speaking
  const showToolActivity = (state === 'processing' || state === 'speaking') && toolUsages.length > 0

  // Display text (transcript when recording, response when speaking)
  const displayText = state === 'recording' || state === 'processing'
    ? currentTranscript
    : state === 'speaking'
      ? currentResponse
      : null

  if (layout === 'podcast') {
    return (
      <PodcastContainer $size={size} role="region" aria-label={`Podcast voice chat with ${agentName}`}>
        {/* Header label */}
        <Box sx={{ textAlign: 'center' }}>
          <StateLabel $size={size}>{displayLabel}</StateLabel>
          <InstructionLabel $size={size} sx={{ mt: 0.5 }}>
            {displaySublabel}
          </InstructionLabel>
        </Box>

        {/* Agent channel — large speaker visualizer */}
        <PodcastChannel
          $active={visualState === 'speaking'}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.25 }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, width: '100%', justifyContent: 'center' }}>
            {/* Voice-modal agent disc. The disc itself (border/glow/
                speaking pulse) stays on `AgentAvatarDisc`; the *content*
                routes through the `<AgentAvatar>` dispatcher so the
                voice modal picks up the same per-tenant boring-avatars
                palette as discovery cards + chat header. When the
                caller passes `agentId`/`agentSlug`/`agentAvatarConfig`
                we render the dispatcher; otherwise we fall back to the
                legacy URL-or-icon path so this component stays usable
                by callers that haven't been updated yet. */}
            <AgentAvatarDisc $active={visualState === 'speaking'} aria-hidden>
              {agentId !== undefined || agentSlug ? (
                <AgentAvatar
                  agent={{
                    id: agentId,
                    slug: agentSlug,
                    name: agentName,
                    display_name: agentName,
                    avatar_url: agentAvatarUrl,
                    avatar_config: agentAvatarConfig as any,
                  }}
                  size={56}
                  intent="identity"
                  alt={agentName}
                />
              ) : agentAvatarUrl ? (
                <img src={agentAvatarUrl} alt="" />
              ) : (
                <SpeakingIcon sx={{ color: 'var(--game-primary)' }} />
              )}
            </AgentAvatarDisc>
            <Box sx={{ display: 'flex', flexDirection: 'column' }}>
              <ChannelLabel>Agent</ChannelLabel>
              <ChannelName>{agentName}</ChannelName>
            </Box>
          </Box>
          <Box sx={{ width: '100%', display: 'flex', justifyContent: 'center', mt: 1 }}>
            <GameAudioVisualizer
              type="bars"
              style={visualizerStyle}
              size={size === 'compact' ? 'md' : 'lg'}
              audioElement={agentAudioElement}
              glow
              showContainer={false}
            />
          </Box>
          {currentResponse && visualState === 'speaking' && (
            <TranscriptText sx={{ maxWidth: '420px', mt: 0.5 }}>
              &ldquo;{currentResponse.slice(0, 160)}{currentResponse.length > 160 ? '...' : ''}&rdquo;
            </TranscriptText>
          )}
        </PodcastChannel>

        {/* User channel — microphone visualizer + push-to-talk */}
        <PodcastChannel
          $active={visualState === 'recording'}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.25, delay: 0.05 }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, width: '100%', justifyContent: 'center' }}>
            <Box sx={{ display: 'flex', flexDirection: 'column' }}>
              <ChannelLabel>You</ChannelLabel>
              <ChannelName>{interactionMode === 'push-to-talk' ? `Hold ${pushToTalkKey === ' ' ? 'Space' : pushToTalkKey}` : 'Click mic to talk'}</ChannelName>
            </Box>
            <MainButton
              $state={visualState}
              $size="compact"
              onClick={interactionMode === 'click-to-talk' ? handleMainButtonClick : undefined}
              onMouseDown={interactionMode === 'push-to-talk' ? handleMouseDown : undefined}
              onMouseUp={interactionMode === 'push-to-talk' ? handleMouseUp : undefined}
              onMouseLeave={interactionMode === 'push-to-talk' ? handleMouseUp : undefined}
              onTouchStart={interactionMode === 'push-to-talk' ? handleMouseDown : undefined}
              onTouchEnd={interactionMode === 'push-to-talk' ? handleMouseUp : undefined}
              disabled={visualState === 'processing' || visualState === 'speaking'}
              aria-label={visualState === 'recording' ? 'Stop recording' : 'Start recording'}
            >
              {getButtonIcon()}
            </MainButton>
          </Box>
          <Box sx={{ width: '100%', display: 'flex', justifyContent: 'center', mt: 1 }}>
            <GameAudioVisualizer
              type="waveform"
              style={visualizerStyle}
              size={size === 'compact' ? 'sm' : 'md'}
              useMicrophone={visualState === 'recording'}
              glow={visualState === 'recording'}
              showContainer={false}
            />
          </Box>
          {currentTranscript && (visualState === 'recording' || visualState === 'processing') && (
            <TranscriptText sx={{ maxWidth: '420px', mt: 0.5 }}>
              &ldquo;{currentTranscript.slice(0, 120)}{currentTranscript.length > 120 ? '...' : ''}&rdquo;
            </TranscriptText>
          )}
        </PodcastChannel>

        {/* Bottom actions */}
        <BottomActions>
          <GameTooltip title="End voice chat">
            <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.5 }}>
              <ActionButton $variant="danger" onClick={onDisconnect} aria-label="End voice chat">
                <CallEndIcon />
              </ActionButton>
              <ActionLabel>End</ActionLabel>
            </Box>
          </GameTooltip>
          {onOpenSettings && (
            <GameTooltip title="Voice settings">
              <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.5 }}>
                <ActionButton $variant="subtle" onClick={onOpenSettings} aria-label="Voice settings">
                  <KeyboardIcon />
                </ActionButton>
                <ActionLabel>Settings</ActionLabel>
              </Box>
            </GameTooltip>
          )}
          <GameTooltip title="Switch to text input">
            <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.5 }}>
              <ActionButton $variant="subtle" onClick={onSwitchToText} aria-label="Switch to text input">
                <KeyboardIcon />
              </ActionButton>
              <ActionLabel>Text</ActionLabel>
            </Box>
          </GameTooltip>
        </BottomActions>
      </PodcastContainer>
    )
  }

  return (
    <VoiceModeContainer $size={size}>
      {/* State label */}
      <Box sx={{ textAlign: 'center' }}>
        <StateLabel $size={size}>{displayLabel}</StateLabel>
        <InstructionLabel $size={size} sx={{ mt: 0.5 }}>
          {displaySublabel}
        </InstructionLabel>
      </Box>

      {/* Main action button */}
      <MainButton
        $state={visualState}
        $size={size}
        onClick={interactionMode === 'click-to-talk' ? handleMainButtonClick : undefined}
        onMouseDown={interactionMode === 'push-to-talk' ? handleMouseDown : undefined}
        onMouseUp={interactionMode === 'push-to-talk' ? handleMouseUp : undefined}
        onMouseLeave={interactionMode === 'push-to-talk' ? handleMouseUp : undefined}
        onTouchStart={interactionMode === 'push-to-talk' ? handleMouseDown : undefined}
        onTouchEnd={interactionMode === 'push-to-talk' ? handleMouseUp : undefined}
        disabled={visualState === 'processing'}
        whileTap={visualState !== 'processing' && visualState !== 'speaking' ? { scale: 0.95 } : undefined}
        aria-label={
          visualState === 'recording'
            ? 'Stop recording'
            : visualState === 'processing'
              ? 'Processing'
              : visualState === 'speaking'
                ? 'Agent speaking'
                : 'Start recording'
        }
      >
        {getButtonIcon()}
      </MainButton>

      {/* Compact audio reactivity strip — visualises mic input during recording
          and TTS output during speaking. Keeps the standard layout consistent
          with LiveKit's small visualizer (the WebSocket path previously had no
          audio feedback beyond the level bar at the bottom). */}
      {(visualState === 'recording' || visualState === 'speaking') && (
        <Box
          sx={{
            width: '100%',
            maxWidth: size === 'compact' ? 220 : 280,
            display: 'flex',
            justifyContent: 'center',
          }}
        >
          <GameAudioVisualizer
            type="bars"
            style={visualizerStyle}
            size={size === 'compact' ? 'sm' : 'md'}
            audioElement={visualState === 'speaking' ? agentAudioElement : null}
            useMicrophone={visualState === 'recording'}
            glow
            showContainer={false}
          />
        </Box>
      )}

      {/* Live transcript/response */}
      <AnimatePresence mode="wait">
        {displayText && (
          <TranscriptBox
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
            key={state}
          >
            <TranscriptText>
              &ldquo;{displayText.slice(0, 120)}{displayText.length > 120 ? '...' : ''}&rdquo;
            </TranscriptText>
          </TranscriptBox>
        )}
      </AnimatePresence>

      {/* Tool activity indicator */}
      <AnimatePresence>
        {showToolActivity && (
          <ToolActivityContainer
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.2 }}
          >
            <ToolActivityHeader>
              <ToolIcon sx={{ fontSize: '0.9rem', color: 'var(--game-text-muted, #64748b)' }} />
              <ToolActivityTitle>Agent Activity</ToolActivityTitle>
            </ToolActivityHeader>
            {toolUsages.slice(0, 4).map((tool, idx) => (
              <ToolItem
                key={`${tool.tool_name}-${idx}`}
                $status={tool.status}
                initial={{ opacity: 0, x: -10 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ delay: idx * 0.1 }}
              >
                <ToolStatusIcon $status={tool.status}>
                  {getToolStatusIcon(tool.status)}
                </ToolStatusIcon>
                <ToolName>{formatToolName(tool.tool_name)}</ToolName>
              </ToolItem>
            ))}
            {toolUsages.length > 4 && (
              <Typography
                sx={{
                  fontSize: '0.75rem',
                  color: 'var(--game-text-muted, #64748b)',
                  textAlign: 'center',
                  fontStyle: 'italic',
                }}
              >
                +{toolUsages.length - 4} more tools...
              </Typography>
            )}
          </ToolActivityContainer>
        )}
      </AnimatePresence>

      {/* Bottom actions */}
      <BottomActions>
        <GameTooltip title="End voice chat">
          <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.5 }}>
            <ActionButton $variant="danger" onClick={onDisconnect}>
              <CallEndIcon />
            </ActionButton>
            <ActionLabel>End</ActionLabel>
          </Box>
        </GameTooltip>

        <GameTooltip title="Switch to text input">
          <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.5 }}>
            <ActionButton $variant="subtle" onClick={onSwitchToText}>
              <KeyboardIcon />
            </ActionButton>
            <ActionLabel>Text</ActionLabel>
          </Box>
        </GameTooltip>
      </BottomActions>

      {/* Audio level indicator */}
      {state === 'recording' && (
        <AudioLevelBar $level={audioLevel} />
      )}
    </VoiceModeContainer>
  )
}

export default GameVoiceModeView
