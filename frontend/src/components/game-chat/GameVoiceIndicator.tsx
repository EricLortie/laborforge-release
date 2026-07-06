import React from 'react'
import ErrorIcon from '@mui/icons-material/Error'
import ListeningIcon from '@mui/icons-material/GraphicEq'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import ProcessingIcon from '@mui/icons-material/Psychology'
import SignalIcon from '@mui/icons-material/SignalCellularAlt'
import SpeakingIcon from '@mui/icons-material/VolumeUp'
import { Box, Typography, keyframes, styled } from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { VoiceConnectionState } from './useGameVoice'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameVoiceIndicator Component
 *
 * Persistent indicator showing voice state with game-themed styling.
 * Can be placed in header, floating, or inline positions.
 *
 * Phase 2: Visual Feedback
 */



/** Voice activity state */
export type VoiceActivityState =
  | 'idle'
  | 'connecting'
  | 'listening'
  | 'processing'
  | 'speaking'
  | 'warning'
  | 'error'

/** Props for GameVoiceIndicator */
export interface GameVoiceIndicatorProps {
  /** Current voice activity state */
  state: VoiceActivityState
  /** Audio input level (0-1) for visualization */
  audioLevel?: number
  /** Latency in milliseconds (shown in realtime mode) */
  latency?: number | null
  /** Error message if state is 'error' */
  error?: string | null
  /** Whether to show in compact mode */
  compact?: boolean
  /** Whether to show the audio level bar */
  showAudioLevel?: boolean
  /** Whether to show latency */
  showLatency?: boolean
  /** Custom label override */
  label?: string
  /** Size variant */
  size?: 'sm' | 'md' | 'lg'
  /** Position variant affects styling */
  position?: 'header' | 'floating' | 'inline'
}

// Pulsing animation for active states
const pulseAnimation = keyframes`
  0%, 100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.7;
    transform: scale(1.1);
  }
`

// Scanning animation for processing state
const scanAnimation = keyframes`
  0% {
    background-position: -200% center;
  }
  100% {
    background-position: 200% center;
  }
`

// Speaking wave animation
const waveAnimation = keyframes`
  0%, 100% {
    transform: scaleY(0.5);
  }
  50% {
    transform: scaleY(1);
  }
`

interface ContainerProps {
  $position: 'header' | 'floating' | 'inline'
  $size: 'sm' | 'md' | 'lg'
}

// Use motion.div as the base so motion props (initial/animate/exit/transition)
// type-check at the call site without needing the `as={motion.div}` cast.
const Container = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<ContainerProps>(({ $position, $size }) => {
  const padding = {
    sm: '4px 8px',
    md: '6px 12px',
    lg: '8px 16px',
  }

  const baseStyles = {
    display: 'inline-flex',
    alignItems: 'center',
    gap: $size === 'sm' ? '6px' : $size === 'md' ? '8px' : '10px',
    padding: padding[$size],
    borderRadius: '8px',
    fontFamily: 'var(--game-font-body)',
    transition: 'all 0.2s ease',
  }

  if ($position === 'floating') {
    return {
      ...baseStyles,
      position: 'fixed',
      bottom: '80px',
      right: '20px',
      zIndex: 1000,
      backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
      border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
      boxShadow: '0 4px 20px rgba(0, 0, 0, 0.3), 0 0 20px var(--game-primary-glow, rgba(0, 240, 255, 0.1))',
    }
  }

  if ($position === 'header') {
    return {
      ...baseStyles,
      backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
      border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
    }
  }

  // inline
  return {
    ...baseStyles,
    backgroundColor: 'transparent',
  }
})

interface StateIconWrapperProps {
  $state: VoiceActivityState
  $size: 'sm' | 'md' | 'lg'
}

const StateIconWrapper = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<StateIconWrapperProps>(({ $state, $size }) => {
  const iconSize = {
    sm: 16,
    md: 20,
    lg: 24,
  }

  const getStateColor = () => {
    switch ($state) {
      case 'idle':
        return 'var(--game-text-muted, #64748b)'
      case 'connecting':
        return 'var(--game-warning, #f59e0b)'
      case 'listening':
        return 'var(--game-success, #10b981)'
      case 'processing':
        return 'var(--game-primary, #3b82f6)'
      case 'speaking':
        return 'var(--game-secondary, #8b5cf6)'
      case 'warning':
        return 'var(--game-warning, #f59e0b)'
      case 'error':
        return 'var(--game-error, #ef4444)'
      default:
        return 'var(--game-text-muted, #64748b)'
    }
  }

  const shouldPulse = ['listening', 'processing', 'speaking'].includes($state)

  return {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    color: getStateColor(),
    '& .MuiSvgIcon-root': {
      fontSize: iconSize[$size],
      animation: shouldPulse ? `${pulseAnimation} 1.5s ease-in-out infinite` : 'none',
    },
  }
})

const StateLabel = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => ({
  fontSize: $size === 'sm' ? '0.7rem' : $size === 'md' ? '0.8rem' : '0.9rem',
  fontWeight: 500,
  color: 'var(--game-text-primary, #ffffff)',
  whiteSpace: 'nowrap',
}))

const AudioLevelContainer = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '2px',
  height: '16px',
})

const AudioLevelBar = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $active: boolean; $index: number }>(({ $active, $index }) => ({
  width: '3px',
  height: '100%',
  borderRadius: '1.5px',
  backgroundColor: $active
    ? 'var(--game-success, #10b981)'
    : 'var(--game-surface-medium, #374151)',
  transition: 'background-color 0.1s ease',
  animation: $active ? `${waveAnimation} 0.5s ease-in-out infinite` : 'none',
  animationDelay: `${$index * 0.05}s`,
}))

const LatencyBadge = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '4px',
  padding: '2px 6px',
  borderRadius: '4px',
  backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  fontSize: '0.65rem',
  color: 'var(--game-text-secondary, #94a3b8)',
  fontFamily: 'var(--game-font-mono, monospace)',
})

const ProcessingBar = styled(Box)({
  height: '2px',
  width: '60px',
  borderRadius: '1px',
  background: `linear-gradient(
    90deg,
    transparent 0%,
    var(--game-primary, #3b82f6) 50%,
    transparent 100%
  )`,
  backgroundSize: '200% 100%',
  animation: `${scanAnimation} 1.5s linear infinite`,
})

/** State configuration */
const STATE_CONFIG: Record<VoiceActivityState, { icon: React.ReactNode; label: string }> = {
  idle: { icon: <MicOffIcon />, label: 'Voice Ready' },
  connecting: { icon: <SignalIcon />, label: 'Connecting...' },
  listening: { icon: <ListeningIcon />, label: 'Listening' },
  processing: { icon: <ProcessingIcon />, label: 'Processing' },
  speaking: { icon: <SpeakingIcon />, label: 'Speaking' },
  warning: { icon: <ErrorIcon />, label: 'Agent unavailable' },
  error: { icon: <ErrorIcon />, label: 'Error' },
}

/**
 * GameVoiceIndicator - Voice state indicator with game styling
 *
 * Shows current voice activity state with visual feedback.
 * Can be used in header, as a floating indicator, or inline.
 */
export function GameVoiceIndicator({
  state,
  audioLevel = 0,
  latency = null,
  error = null,
  compact = false,
  showAudioLevel = true,
  showLatency = true,
  label,
  size = 'md',
  position = 'inline',
}: GameVoiceIndicatorProps) {
  const config = STATE_CONFIG[state]
  const displayLabel = label || (error && state === 'error' ? error : config.label)

  // Calculate audio level bars (5 bars)
  const levelBars = Array.from({ length: 5 }, (_, i) => {
    const threshold = (i + 1) / 5
    return audioLevel >= threshold
  })

  // Format latency display
  const formatLatency = (ms: number) => {
    if (ms < 1000) return `${Math.round(ms)}ms`
    return `${(ms / 1000).toFixed(1)}s`
  }

  // Get latency color based on value
  const getLatencyColor = (ms: number) => {
    if (ms < 300) return 'var(--game-success, #10b981)'
    if (ms < 800) return 'var(--game-warning, #f59e0b)'
    return 'var(--game-error, #ef4444)'
  }

  return (
    <AnimatePresence mode="wait">
      <Container
        $position={position}
        $size={size}
        initial={{ opacity: 0, scale: 0.9 }}
        animate={{ opacity: 1, scale: 1 }}
        exit={{ opacity: 0, scale: 0.9 }}
        transition={{ duration: 0.2 }}
        key={state}
      >
        {/* State icon */}
        <StateIconWrapper $state={state} $size={size}>
          {config.icon}
        </StateIconWrapper>

        {/* Label (hidden in compact mode) */}
        {!compact && (
          <StateLabel $size={size}>
            {displayLabel}
          </StateLabel>
        )}

        {/* Audio level visualization (only when listening) */}
        {showAudioLevel && state === 'listening' && (
          <AudioLevelContainer>
            {levelBars.map((active, i) => (
              <AudioLevelBar
                key={i}
                $active={active}
                $index={i}
                initial={{ scaleY: 0.3 }}
                animate={{ scaleY: active ? 1 : 0.3 }}
                transition={{ duration: 0.1 }}
              />
            ))}
          </AudioLevelContainer>
        )}

        {/* Processing indicator */}
        {state === 'processing' && !compact && (
          <ProcessingBar />
        )}

        {/* Latency badge (only in realtime mode when speaking/listening) */}
        {showLatency && latency !== null && ['listening', 'speaking'].includes(state) && (
          <LatencyBadge sx={{ color: getLatencyColor(latency) }}>
            <SignalIcon sx={{ fontSize: 10 }} />
            {formatLatency(latency)}
          </LatencyBadge>
        )}
      </Container>
    </AnimatePresence>
  )
}

export default GameVoiceIndicator
