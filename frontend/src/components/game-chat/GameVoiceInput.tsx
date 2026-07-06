import React, {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState
} from 'react'
import ErrorIcon from '@mui/icons-material/Error'
import AudioLevelIcon from '@mui/icons-material/GraphicEq'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import {
  Box,
  CircularProgress,
  IconButton,
  Typography,
  keyframes
} from '@mui/material'
import { styled } from '@mui/material/styles'
import { AnimatePresence, motion } from 'framer-motion'
import type { VoiceConnectionState } from './useGameVoice'
import { shouldForwardTransientProp } from '../../utils/styled'
import { getVoiceErrorDisplay } from '../../utils/voiceErrorDisplay'
import { GameTooltip } from '../game'

/**
 * GameVoiceInput Component
 *
 * Push-to-talk voice input button with audio level visualization.
 * Designed to integrate with GameChatInput as an optional voice slot.
 *
 * Phase 1: Core voice input
 * Phase 5: Enhanced mobile touch support and ARIA accessibility
 */

/** Voice input mode */
export type VoiceInputMode = 'push-to-talk' | 'click-to-send'

/** Props for GameVoiceInput */
export interface GameVoiceInputProps {
  /** Connection state from useGameVoice */
  connectionState: VoiceConnectionState
  /** Whether currently recording */
  isRecording: boolean
  /** Whether processing (STT/waiting for response) */
  isProcessing: boolean
  /** Audio input level (0-1) */
  audioLevel: number
  /** Current error message */
  error: string | null
  /** Voice input mode */
  mode?: VoiceInputMode
  /** Called when user starts recording (mousedown/touchstart) */
  onStartRecording: () => void
  /** Called when user stops recording (mouseup/touchend) */
  onStopRecording: () => void
  /** Called to initialize voice connection */
  onConnect?: () => void
  /** Whether voice input is disabled */
  disabled?: boolean
  /** Size variant */
  size?: 'small' | 'medium' | 'large'
  /** Custom tooltip text */
  tooltip?: string
  /** Enable keyboard shortcut (Space key for push-to-talk) */
  enableKeyboardShortcut?: boolean
  /** Custom keyboard shortcut key (default: ' ' for Space) */
  shortcutKey?: string
  /** Current reconnect attempt (for reconnecting state) */
  reconnectAttempt?: number
  /** Accessible label for screen readers (overrides auto-generated) */
  ariaLabel?: string
}

// Pulsing animation for recording state
const pulseAnimation = keyframes`
  0% {
    box-shadow: 0 0 0 0 rgba(var(--game-error-rgb, 239, 68, 68), 0.7);
  }
  70% {
    box-shadow: 0 0 0 10px rgba(var(--game-error-rgb, 239, 68, 68), 0);
  }
  100% {
    box-shadow: 0 0 0 0 rgba(var(--game-error-rgb, 239, 68, 68), 0);
  }
`

// Glow animation for connected/ready state
const glowAnimation = keyframes`
  0%, 100% {
    box-shadow: 0 0 8px rgba(var(--game-primary-rgb, 59, 130, 246), 0.5);
  }
  50% {
    box-shadow: 0 0 16px rgba(var(--game-primary-rgb, 59, 130, 246), 0.8);
  }
`

interface StyledVoiceButtonProps {
  $isRecording: boolean
  $isConnected: boolean
  $isError: boolean
  $size: 'small' | 'medium' | 'large'
}

const StyledVoiceButton = styled(IconButton, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledVoiceButtonProps>(({ $isRecording, $isConnected, $isError, $size }) => {
  const sizeMap = {
    small: 36,
    medium: 44,
    large: 56,
  }
  const iconSizeMap = {
    small: 20,
    medium: 24,
    large: 32,
  }

  return {
    width: sizeMap[$size],
    height: sizeMap[$size],
    borderRadius: '50%',
    backgroundColor: $isRecording
      ? 'var(--game-error, #ef4444)'
      : $isError
        ? 'var(--game-surface-medium, #374151)'
        : $isConnected
          ? 'var(--game-primary, #3b82f6)'
          : 'var(--game-surface-dark, #1f2937)',
    border: `2px solid ${
      $isRecording
        ? 'var(--game-error, #ef4444)'
        : $isError
          ? 'var(--game-error, #ef4444)'
          : $isConnected
            ? 'var(--game-primary, #3b82f6)'
            : 'var(--game-border-subtle, #374151)'
    }`,
    color: $isRecording || $isConnected
      ? '#ffffff'
      : $isError
        ? 'var(--game-error, #ef4444)'
        : 'var(--game-text-secondary, #9ca3af)',
    transition: 'all 0.2s ease',
    animation: $isRecording
      ? `${pulseAnimation} 1.5s infinite`
      : $isConnected && !$isError
        ? `${glowAnimation} 2s infinite`
        : 'none',

    '&:hover': {
      backgroundColor: $isRecording
        ? 'var(--game-error, #ef4444)'
        : $isConnected
          ? 'var(--game-primary-dark, #2563eb)'
          : 'var(--game-surface-medium, #374151)',
      transform: 'scale(1.05)',
    },

    '&:active': {
      transform: 'scale(0.95)',
    },

    '&.Mui-disabled': {
      backgroundColor: 'var(--game-surface-dark, #1f2937)',
      borderColor: 'var(--game-border-subtle, #374151)',
      color: 'var(--game-text-muted, #6b7280)',
      animation: 'none',
    },

    '& .MuiSvgIcon-root': {
      fontSize: iconSizeMap[$size],
    },
  }
})

const AudioLevelBar = styled(Box)(({ theme }) => ({
  position: 'absolute',
  bottom: -8,
  left: '50%',
  transform: 'translateX(-50%)',
  display: 'flex',
  gap: 2,
  height: 4,
}))

const AudioLevelSegment = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $active: boolean }>(({ $active }) => ({
  width: 4,
  height: 4,
  borderRadius: 2,
  backgroundColor: $active
    ? 'var(--game-success, #10b981)'
    : 'var(--game-surface-medium, #374151)',
  transition: 'background-color 0.1s ease',
}))

const StatusIndicator = styled(Box)(({ theme }) => ({
  position: 'absolute',
  top: -4,
  right: -4,
  width: 12,
  height: 12,
  borderRadius: '50%',
  border: '2px solid var(--game-surface-dark, #1f2937)',
}))

/** Visually hidden element for screen reader announcements */
const ScreenReaderOnly = styled('span')({
  position: 'absolute',
  width: 1,
  height: 1,
  padding: 0,
  margin: -1,
  overflow: 'hidden',
  clip: 'rect(0, 0, 0, 0)',
  whiteSpace: 'nowrap',
  border: 0,
})

/**
 * GameVoiceInput - Push-to-talk voice input button
 *
 * Features:
 * - Push-to-talk: Hold to record, release to send
 * - Visual feedback for recording/processing states
 * - Audio level visualization
 * - Connection state indicators
 */
export function GameVoiceInput({
  connectionState,
  isRecording,
  isProcessing,
  audioLevel,
  error,
  mode = 'push-to-talk',
  onStartRecording,
  onStopRecording,
  onConnect,
  disabled = false,
  size = 'medium',
  tooltip,
  enableKeyboardShortcut = false,
  shortcutKey = ' ',
  reconnectAttempt = 0,
  ariaLabel,
}: GameVoiceInputProps) {
  const [showError, setShowError] = useState(false)
  const [statusAnnouncement, setStatusAnnouncement] = useState('')
  const buttonRef = useRef<HTMLButtonElement>(null)
  const errorDisplay = getVoiceErrorDisplay(error)
  const isTransportError = connectionState === 'error' || errorDisplay?.kind === 'transport_error'

  // Generate unique IDs for ARIA relationships
  const instanceId = useId()
  const statusId = `voice-status-${instanceId}`
  const descriptionId = `voice-desc-${instanceId}`
  const announcementId = `voice-announce-${instanceId}`

  // Track touch/mouse state for push-to-talk
  const isHoldingRef = useRef(false)

  // Track touch identifier for multi-touch handling
  const activeTouchIdRef = useRef<number | null>(null)

  // Show error tooltip briefly
  useEffect(() => {
    if (errorDisplay) {
      setShowError(true)
      const timer = setTimeout(() => setShowError(false), 3000)
      return () => clearTimeout(timer)
    }
  }, [errorDisplay])

  // Announce status changes for screen readers
  useEffect(() => {
    let announcement = ''
    if (isRecording) {
      announcement = 'Recording started. Release to send.'
    } else if (isProcessing) {
      announcement = 'Processing voice input.'
    } else if (connectionState === 'reconnecting') {
      announcement = `Reconnecting, attempt ${reconnectAttempt}.`
    } else if (connectionState === 'connected' && !isRecording) {
      announcement = 'Voice ready.'
    } else if (errorDisplay) {
      announcement = `${errorDisplay.label}: ${errorDisplay.message}`
    }
    if (announcement) {
      setStatusAnnouncement(announcement)
    }
  }, [isRecording, isProcessing, connectionState, reconnectAttempt, errorDisplay])

  // Handle start of recording (mousedown/touchstart)
  const handleStart = useCallback(
    (e: React.MouseEvent | React.TouchEvent) => {
      e.preventDefault()
      if (disabled || isProcessing) return

      // If not connected, try to connect first
      if (connectionState === 'disconnected' || connectionState === 'error') {
        onConnect?.()
        return
      }

      if (connectionState !== 'connected') return

      // Track the touch identifier for multi-touch handling
      if ('touches' in e && e.touches.length > 0) {
        activeTouchIdRef.current = e.touches[0].identifier
      }

      isHoldingRef.current = true
      onStartRecording()

      // Trigger haptic feedback if available (mobile)
      if ('vibrate' in navigator) {
        try {
          navigator.vibrate(10)
        } catch {
          // Haptic feedback not supported or not permitted
        }
      }
    },
    [connectionState, disabled, isProcessing, onConnect, onStartRecording]
  )

  // Handle end of recording (mouseup/touchend/mouseleave)
  const handleEnd = useCallback(
    (e: React.MouseEvent | React.TouchEvent) => {
      e.preventDefault()

      // For touch events, verify it's the correct touch
      if ('changedTouches' in e) {
        const touch = Array.from(e.changedTouches).find(
          (t) => t.identifier === activeTouchIdRef.current
        )
        if (!touch && activeTouchIdRef.current !== null) return
        activeTouchIdRef.current = null
      }

      if (!isHoldingRef.current) return

      isHoldingRef.current = false
      if (isRecording) {
        onStopRecording()
        // Haptic feedback on send
        if ('vibrate' in navigator) {
          try {
            navigator.vibrate([10, 50, 10])
          } catch {
            // Haptic feedback not supported or not permitted
          }
        }
      }
    },
    [isRecording, onStopRecording]
  )

  // Handle touch move - stop recording if finger moves off button
  const handleTouchMove = useCallback(
    (e: React.TouchEvent) => {
      if (!isHoldingRef.current || !buttonRef.current) return

      // Find the tracked touch
      const touch = Array.from(e.touches).find(
        (t) => t.identifier === activeTouchIdRef.current
      )
      if (!touch) return

      // Check if touch is still over the button
      const rect = buttonRef.current.getBoundingClientRect()
      const isOverButton =
        touch.clientX >= rect.left &&
        touch.clientX <= rect.right &&
        touch.clientY >= rect.top &&
        touch.clientY <= rect.bottom

      if (!isOverButton) {
        // Finger moved off button - stop recording
        isHoldingRef.current = false
        activeTouchIdRef.current = null
        if (isRecording) {
          onStopRecording()
        }
      }
    },
    [isRecording, onStopRecording]
  )

  // Handle touch cancel
  const handleTouchCancel = useCallback(() => {
    activeTouchIdRef.current = null
    if (isHoldingRef.current) {
      isHoldingRef.current = false
      if (isRecording) {
        onStopRecording()
      }
    }
  }, [isRecording, onStopRecording])

  // Prevent context menu on long press (mobile)
  const handleContextMenu = useCallback((e: React.MouseEvent) => {
    e.preventDefault()
    return false
  }, [])

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      isHoldingRef.current = false
      activeTouchIdRef.current = null
    }
  }, [])

  // Keyboard shortcut handling (Space key for push-to-talk)
  const isKeyHoldingRef = useRef(false)

  useEffect(() => {
    if (!enableKeyboardShortcut || disabled || mode !== 'push-to-talk') return

    const handleKeyDown = (e: KeyboardEvent) => {
      // Ignore if typing in an input field
      const target = e.target as HTMLElement
      if (
        target.tagName === 'INPUT' ||
        target.tagName === 'TEXTAREA' ||
        target.isContentEditable
      ) {
        return
      }

      // Check for the shortcut key
      if (e.key === shortcutKey && !e.repeat) {
        e.preventDefault()

        if (isKeyHoldingRef.current) return
        if (isProcessing) return

        // If not connected, try to connect first
        if (connectionState === 'disconnected' || connectionState === 'error') {
          onConnect?.()
          return
        }

        if (connectionState !== 'connected') return

        isKeyHoldingRef.current = true
        onStartRecording()
      }
    }

    const handleKeyUp = (e: KeyboardEvent) => {
      if (e.key === shortcutKey) {
        e.preventDefault()

        if (!isKeyHoldingRef.current) return

        isKeyHoldingRef.current = false
        if (isRecording) {
          onStopRecording()
        }
      }
    }

    // Handle window blur (user switches tabs while holding key)
    const handleBlur = () => {
      if (isKeyHoldingRef.current) {
        isKeyHoldingRef.current = false
        if (isRecording) {
          onStopRecording()
        }
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    window.addEventListener('keyup', handleKeyUp)
    window.addEventListener('blur', handleBlur)

    return () => {
      window.removeEventListener('keydown', handleKeyDown)
      window.removeEventListener('keyup', handleKeyUp)
      window.removeEventListener('blur', handleBlur)
    }
  }, [
    enableKeyboardShortcut,
    shortcutKey,
    disabled,
    mode,
    connectionState,
    isProcessing,
    isRecording,
    onConnect,
    onStartRecording,
    onStopRecording,
  ])

  // Calculate audio level segments (5 segments)
  const levelSegments = Array.from({ length: 5 }, (_, i) => {
    const threshold = (i + 1) / 5
    return audioLevel >= threshold
  })

  // Determine icon
  const renderIcon = () => {
    if (isProcessing) {
      return <CircularProgress size={size === 'small' ? 16 : size === 'medium' ? 20 : 24} color="inherit" />
    }
    if (isTransportError) {
      return <ErrorIcon />
    }
    if (isRecording) {
      return <AudioLevelIcon />
    }
    if (connectionState === 'disconnected') {
      return <MicOffIcon />
    }
    return <MicIcon />
  }

  // Determine tooltip text
  const getTooltip = () => {
    if (tooltip) return tooltip
    if (errorDisplay) return errorDisplay.message
    if (isProcessing) return 'Processing...'
    if (isRecording) {
      const releaseHint = enableKeyboardShortcut && shortcutKey === ' ' ? 'Release Space' : 'Release'
      return `${releaseHint} to send`
    }
    if (connectionState === 'connecting') return 'Connecting...'
    if (connectionState === 'reconnecting') {
      return `Reconnecting... (attempt ${reconnectAttempt})`
    }
    if (connectionState === 'disconnected') return 'Click to enable voice'
    if (connectionState === 'error') return 'Connection issue - click to retry'
    if (mode === 'push-to-talk') {
      const holdHint = enableKeyboardShortcut && shortcutKey === ' ' ? 'Hold Space or button' : 'Hold'
      return `${holdHint} to talk`
    }
    return 'Click to record'
  }

  // Get accessible description for screen readers
  const getAccessibleDescription = () => {
    const parts: string[] = []
    if (mode === 'push-to-talk') {
      parts.push('Push-to-talk voice input.')
      if (enableKeyboardShortcut) {
        const keyName = shortcutKey === ' ' ? 'Space' : shortcutKey.toUpperCase()
        parts.push(`Press and hold ${keyName} key or button to record.`)
      } else {
        parts.push('Press and hold to record, release to send.')
      }
    } else {
      parts.push('Click-to-send voice input. Click to start recording.')
    }
    return parts.join(' ')
  }

  // Determine status indicator color
  const getStatusColor = () => {
    if (isRecording) return 'var(--game-error, #ef4444)'
    if (isProcessing) return 'var(--game-warning, #f59e0b)'
    if (connectionState === 'connected') return 'var(--game-success, #10b981)'
    if (connectionState === 'connecting' || connectionState === 'reconnecting') {
      return 'var(--game-warning, #f59e0b)'
    }
    if (errorDisplay?.tone === 'warning') return 'var(--game-warning, #f59e0b)'
    if (connectionState === 'error') return 'var(--game-error, #ef4444)'
    return 'var(--game-text-muted, #6b7280)'
  }

  // Get current state for aria-pressed (for toggle-like behavior in click-to-send mode)
  const getAriaPressed = () => {
    if (mode === 'click-to-send') {
      return isRecording
    }
    return undefined // push-to-talk doesn't use aria-pressed
  }

  return (
    <GameTooltip title={getTooltip()} arrow placement="top">
      <Box sx={{ position: 'relative', display: 'inline-flex' }}>
        {/* Screen reader only description */}
        <ScreenReaderOnly id={descriptionId}>
          {getAccessibleDescription()}
        </ScreenReaderOnly>

        {/* Live region for status announcements */}
        <ScreenReaderOnly
          id={announcementId}
          role="status"
          aria-live="polite"
          aria-atomic="true"
        >
          {statusAnnouncement}
        </ScreenReaderOnly>

        <StyledVoiceButton
          ref={buttonRef}
          $isRecording={isRecording}
          $isConnected={connectionState === 'connected'}
          $isError={isTransportError}
          $size={size}
          disabled={disabled || connectionState === 'connecting' || connectionState === 'reconnecting'}
          onMouseDown={handleStart}
          onMouseUp={handleEnd}
          onMouseLeave={handleEnd}
          onTouchStart={handleStart}
          onTouchEnd={handleEnd}
          onTouchMove={handleTouchMove}
          onTouchCancel={handleTouchCancel}
          onContextMenu={handleContextMenu}
          // ARIA attributes for accessibility
          role="button"
          aria-label={ariaLabel || getTooltip()}
          aria-describedby={descriptionId}
          aria-pressed={getAriaPressed()}
          aria-busy={isProcessing || connectionState === 'connecting' || connectionState === 'reconnecting'}
          aria-disabled={disabled}
          // Touch action to prevent scrolling during push-to-talk
          sx={{ touchAction: 'none' }}
        >
          {renderIcon()}
        </StyledVoiceButton>

        {/* Status indicator dot */}
        <StatusIndicator
          sx={{ backgroundColor: getStatusColor() }}
        />

        {/* Audio level visualization */}
        <AnimatePresence>
          {isRecording && (
            <AudioLevelBar>
              {levelSegments.map((active, i) => (
                <AudioLevelSegment
                  key={i}
                  $active={active}
                  initial={{ scale: 0 }}
                  animate={{ scale: 1 }}
                  exit={{ scale: 0 }}
                  transition={{ delay: i * 0.05 }}
                />
              ))}
            </AudioLevelBar>
          )}
        </AnimatePresence>

        {/* Error popup */}
        <AnimatePresence>
          {showError && errorDisplay && (
            <motion.div
              initial={{ opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 10 }}
              style={{
                position: 'absolute',
                bottom: '100%',
                left: '50%',
                transform: 'translateX(-50%)',
                marginBottom: 8,
                whiteSpace: 'nowrap',
              }}
            >
              <Typography
                variant="caption"
                sx={{
                  backgroundColor:
                    errorDisplay.tone === 'warning'
                      ? 'var(--game-warning, #f59e0b)'
                      : 'var(--game-error, #ef4444)',
                  color: '#ffffff',
                  padding: '4px 8px',
                  borderRadius: 1,
                  fontSize: '0.75rem',
                }}
              >
                {errorDisplay.message}
              </Typography>
            </motion.div>
          )}
        </AnimatePresence>
      </Box>
    </GameTooltip>
  )
}

export default GameVoiceInput
