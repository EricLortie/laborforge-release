import { useCallback, useEffect, useRef, useState } from 'react'
import CancelIcon from '@mui/icons-material/Close'
import PauseIcon from '@mui/icons-material/Pause'
import PlayIcon from '@mui/icons-material/PlayArrow'
import ReplayIcon from '@mui/icons-material/Replay'
import SendIcon from '@mui/icons-material/Send'
import {
  Box,
  IconButton,
  LinearProgress,
  Typography,
  keyframes,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * GameVoicePreview Component
 *
 * Audio preview panel for click-to-send mode.
 * Shows waveform, playback controls, and send/cancel buttons.
 *
 * Phase 4: Advanced Modes
 */




/** Props for GameVoicePreview */
export interface GameVoicePreviewProps {
  /** Audio blob to preview */
  audioBlob: Blob | null
  /** Recording duration in milliseconds */
  duration: number
  /** Called when user confirms send */
  onSend: () => void
  /** Called when user cancels */
  onCancel: () => void
  /** Called when user wants to re-record */
  onReRecord?: () => void
  /** Whether currently processing (transcribing/sending) */
  isProcessing?: boolean
  /** Size variant */
  size?: 'sm' | 'md' | 'lg'
}

// Pulse animation for playing state
const pulseAnimation = keyframes`
  0%, 100% {
    opacity: 0.6;
  }
  50% {
    opacity: 1;
  }
`

const PreviewContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => ({
  display: 'flex',
  flexDirection: 'column',
  gap: $size === 'sm' ? 8 : 12,
  padding: $size === 'sm' ? '12px' : $size === 'md' ? '16px' : '20px',
  backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
  border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
  borderRadius: '12px',
  minWidth: $size === 'sm' ? 240 : $size === 'md' ? 300 : 360,
}))

const WaveformContainer = styled(Box)({
  position: 'relative',
  height: 48,
  backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  borderRadius: '8px',
  overflow: 'hidden',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
})

const WaveformBar = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $height: number; $isActive: boolean }>(
  ({ $height, $isActive }) => ({
    width: 3,
    height: `${$height}%`,
    minHeight: 4,
    backgroundColor: $isActive
      ? 'var(--game-primary, #00f0ff)'
      : 'var(--game-text-muted, #64748b)',
    borderRadius: 2,
    margin: '0 1px',
    transition: 'background-color 0.1s ease',
  })
)

const PlaybackProgress = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $progress: number }>(({ $progress }) => ({
  position: 'absolute',
  top: 0,
  left: 0,
  bottom: 0,
  width: `${$progress}%`,
  backgroundColor: 'rgba(0, 240, 255, 0.1)',
  borderRight: $progress > 0 && $progress < 100 ? '2px solid var(--game-primary, #00f0ff)' : 'none',
  transition: 'width 0.1s linear',
}))

const ControlsRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  gap: 8,
})

const PlaybackControls = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 4,
})

const ActionControls = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: 8,
})

const ControlButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{ $variant?: 'primary' | 'secondary' | 'danger' }>(
  ({ $variant = 'secondary' }) => ({
    padding: 8,
    borderRadius: '8px',
    backgroundColor:
      $variant === 'primary'
        ? 'var(--game-primary, #00f0ff)'
        : $variant === 'danger'
          ? 'var(--game-error, #ef4444)'
          : 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
    color:
      $variant === 'primary' || $variant === 'danger'
        ? '#ffffff'
        : 'var(--game-text-secondary, #a0aec0)',
    border: `1px solid ${
      $variant === 'primary'
        ? 'var(--game-primary, #00f0ff)'
        : $variant === 'danger'
          ? 'var(--game-error, #ef4444)'
          : 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))'
    }`,
    transition: 'all 0.2s ease',

    '&:hover': {
      backgroundColor:
        $variant === 'primary'
          ? 'var(--game-primary-dark, #00c8d4)'
          : $variant === 'danger'
            ? 'var(--game-error-dark, #dc2626)'
            : 'var(--game-surface-light, rgba(50, 61, 79, 0.8))',
      transform: 'scale(1.05)',
    },

    '&:disabled': {
      opacity: 0.5,
      cursor: 'not-allowed',
      transform: 'none',
    },
  })
)

const TimeDisplay = styled(Typography)({
  fontSize: '0.75rem',
  fontFamily: 'var(--game-font-mono, monospace)',
  color: 'var(--game-text-secondary, #a0aec0)',
  minWidth: 48,
  textAlign: 'center',
})

const StatusText = styled(Typography, { shouldForwardProp: shouldForwardTransientProp })<{ $isPlaying: boolean }>(({ $isPlaying }) => ({
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  color: $isPlaying ? 'var(--game-primary, #00f0ff)' : 'var(--game-text-muted, #64748b)',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
  animation: $isPlaying ? `${pulseAnimation} 1s ease-in-out infinite` : 'none',
}))

const ProcessingOverlay = styled(motion.div)({
  position: 'absolute',
  inset: 0,
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  backgroundColor: 'rgba(10, 25, 41, 0.9)',
  borderRadius: '12px',
  zIndex: 10,
})

/** Format duration in MM:SS format */
function formatDuration(ms: number): string {
  const seconds = Math.floor(ms / 1000)
  const minutes = Math.floor(seconds / 60)
  const remainingSeconds = seconds % 60
  return `${minutes}:${remainingSeconds.toString().padStart(2, '0')}`
}

/** Generate fake waveform data from audio blob */
function generateWaveformData(length: number = 40): number[] {
  // Generate pseudo-random waveform that looks natural
  const data: number[] = []
  let prev = 50
  for (let i = 0; i < length; i++) {
    // Random walk with some smoothing
    const change = (Math.random() - 0.5) * 40
    prev = Math.max(10, Math.min(90, prev + change))
    data.push(prev)
  }
  return data
}

/**
 * GameVoicePreview - Audio preview panel for click-to-send mode
 *
 * Shows a waveform visualization with playback controls and send/cancel options.
 */
export function GameVoicePreview({
  audioBlob,
  duration,
  onSend,
  onCancel,
  onReRecord,
  isProcessing = false,
  size = 'md',
}: GameVoicePreviewProps) {
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [isPlaying, setIsPlaying] = useState(false)
  const [playbackProgress, setPlaybackProgress] = useState(0)
  const [audioUrl, setAudioUrl] = useState<string | null>(null)
  const [waveformData] = useState(() => generateWaveformData(40))

  // Create audio URL from blob
  useEffect(() => {
    if (audioBlob) {
      const url = URL.createObjectURL(audioBlob)
      setAudioUrl(url)
      return () => URL.revokeObjectURL(url)
    }
  }, [audioBlob])

  // Create audio element
  useEffect(() => {
    if (audioUrl) {
      const audio = new Audio(audioUrl)
      audioRef.current = audio

      audio.addEventListener('ended', () => {
        setIsPlaying(false)
        setPlaybackProgress(0)
      })

      audio.addEventListener('timeupdate', () => {
        if (audio.duration) {
          setPlaybackProgress((audio.currentTime / audio.duration) * 100)
        }
      })

      return () => {
        audio.pause()
        audio.src = ''
      }
    }
  }, [audioUrl])

  // Handle play/pause
  const togglePlayback = useCallback(() => {
    if (!audioRef.current) return

    if (isPlaying) {
      audioRef.current.pause()
      setIsPlaying(false)
    } else {
      audioRef.current.play()
      setIsPlaying(true)
    }
  }, [isPlaying])

  // Handle restart
  const restartPlayback = useCallback(() => {
    if (!audioRef.current) return
    audioRef.current.currentTime = 0
    setPlaybackProgress(0)
    if (!isPlaying) {
      audioRef.current.play()
      setIsPlaying(true)
    }
  }, [isPlaying])

  // Stop playback on cancel or send
  const handleCancel = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.pause()
    }
    onCancel()
  }, [onCancel])

  const handleSend = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.pause()
    }
    onSend()
  }, [onSend])

  // Calculate which bars are "active" based on playback progress
  const activeBarIndex = Math.floor((playbackProgress / 100) * waveformData.length)

  return (
    <PreviewContainer
      $size={size}
      initial={{ opacity: 0, y: 10, scale: 0.95 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0, y: 10, scale: 0.95 }}
      transition={{ duration: 0.2 }}
    >
      {/* Waveform visualization */}
      <WaveformContainer>
        <PlaybackProgress $progress={playbackProgress} />
        {waveformData.map((height, i) => (
          <WaveformBar
            key={i}
            $height={height}
            $isActive={i < activeBarIndex}
            initial={{ scaleY: 0 }}
            animate={{ scaleY: 1 }}
            transition={{ delay: i * 0.01 }}
          />
        ))}
      </WaveformContainer>

      {/* Controls */}
      <ControlsRow>
        <PlaybackControls>
          {/* Play/Pause */}
          <ControlButton
            onClick={togglePlayback}
            disabled={!audioUrl || isProcessing}
            $variant="secondary"
            size="small"
          >
            {isPlaying ? <PauseIcon fontSize="small" /> : <PlayIcon fontSize="small" />}
          </ControlButton>

          {/* Restart */}
          <ControlButton
            onClick={restartPlayback}
            disabled={!audioUrl || isProcessing}
            $variant="secondary"
            size="small"
          >
            <ReplayIcon fontSize="small" />
          </ControlButton>

          {/* Time display */}
          <TimeDisplay>{formatDuration(duration)}</TimeDisplay>

          {/* Status */}
          <StatusText $isPlaying={isPlaying}>
            {isPlaying ? 'Playing' : 'Ready'}
          </StatusText>
        </PlaybackControls>

        <ActionControls>
          {/* Re-record */}
          {onReRecord && (
            <ControlButton
              onClick={onReRecord}
              disabled={isProcessing}
              $variant="secondary"
              size="small"
              title="Re-record"
            >
              <CancelIcon fontSize="small" />
            </ControlButton>
          )}

          {/* Cancel */}
          <ControlButton
            onClick={handleCancel}
            disabled={isProcessing}
            $variant="danger"
            size="small"
            title="Cancel"
          >
            <CancelIcon fontSize="small" />
          </ControlButton>

          {/* Send */}
          <ControlButton
            onClick={handleSend}
            disabled={!audioBlob || isProcessing}
            $variant="primary"
            size="small"
            title="Send"
          >
            <SendIcon fontSize="small" />
          </ControlButton>
        </ActionControls>
      </ControlsRow>

      {/* Processing overlay */}
      <AnimatePresence>
        {isProcessing && (
          <ProcessingOverlay
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
          >
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-secondary)',
                fontFamily: 'var(--game-font-body)',
                mb: 1,
              }}
            >
              Processing...
            </Typography>
            <LinearProgress
              sx={{
                width: '60%',
                height: 4,
                borderRadius: 2,
                backgroundColor: 'var(--game-surface-medium)',
                '& .MuiLinearProgress-bar': {
                  backgroundColor: 'var(--game-primary)',
                },
              }}
            />
          </ProcessingOverlay>
        )}
      </AnimatePresence>
    </PreviewContainer>
  )
}

export default GameVoicePreview
