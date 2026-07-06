import React, { useCallback, useState } from 'react'
import { useLocalParticipant } from '@livekit/components-react'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import PhoneIcon from '@mui/icons-material/Phone'
import PhoneDisabledIcon from '@mui/icons-material/PhoneDisabled'
import VolumeUpIcon from '@mui/icons-material/VolumeUp'
import {
  Box,
  Popover,
  Slider,
  Typography,
  keyframes,
  styled,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { useLiveKitVoiceContext } from './LiveKitVoiceProvider'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * LiveKit Voice Button
 *
 * Button component for connecting/disconnecting from LiveKit voice sessions.
 * Includes microphone mute/unmute controls when connected.
 * Uses game theme CSS variables for consistent styling.
 *
 * @example
 * ```tsx
 * <LiveKitVoiceProvider agentId={1} ecosystemId={1}>
 *   <LiveKitVoiceButton />
 * </LiveKitVoiceProvider>
 * ```
 */




/** Props for LiveKitVoiceButton */
export interface LiveKitVoiceButtonProps {
  /** Size of the button */
  size?: 'small' | 'medium' | 'large'
  /** Custom styling */
  sx?: object
  /** Show volume controls when connected */
  showVolumeControls?: boolean
  /** Position variant affects styling */
  position?: 'inline' | 'floating'
}

// Pulsing animation for connecting state
const pulseAnimation = keyframes`
  0%, 100% {
    opacity: 1;
    box-shadow: 0 0 0 0 var(--game-primary-glow, rgba(0, 240, 255, 0.4));
  }
  50% {
    opacity: 0.8;
    box-shadow: 0 0 0 8px transparent;
  }
`

// Rotate animation for loading
const rotateAnimation = keyframes`
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
`

// Base button styling with game theme
const VoiceButton = styled(motion.button, {
  shouldForwardProp: shouldForwardTransientProp,
})<{
  $size: 'small' | 'medium' | 'large'
  $variant: 'primary' | 'success' | 'error' | 'muted'
  $isConnecting?: boolean
}>(({ $size, $variant, $isConnecting }) => {
  const sizes = {
    small: { button: 32, icon: 16 },
    medium: { button: 40, icon: 20 },
    large: { button: 48, icon: 24 },
  }

  const colors = {
    primary: {
      bg: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
      bgHover: 'var(--game-primary, #3b82f6)',
      color: 'var(--game-primary, #3b82f6)',
      colorHover: 'var(--game-text-primary, #ffffff)',
      border: 'var(--game-border-medium, rgba(0, 240, 255, 0.2))',
    },
    success: {
      bg: 'rgba(16, 185, 129, 0.15)',
      bgHover: 'var(--game-success, #10b981)',
      color: 'var(--game-success, #10b981)',
      colorHover: 'var(--game-text-primary, #ffffff)',
      border: 'rgba(16, 185, 129, 0.3)',
    },
    error: {
      bg: 'rgba(239, 68, 68, 0.15)',
      bgHover: 'var(--game-error, #ef4444)',
      color: 'var(--game-error, #ef4444)',
      colorHover: 'var(--game-text-primary, #ffffff)',
      border: 'rgba(239, 68, 68, 0.3)',
    },
    muted: {
      bg: 'var(--game-surface-dark, rgba(10, 25, 41, 0.6))',
      bgHover: 'var(--game-surface-medium, rgba(30, 41, 59, 0.8))',
      color: 'var(--game-text-muted, #64748b)',
      colorHover: 'var(--game-text-secondary, #94a3b8)',
      border: 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
    },
  }

  const theme = colors[$variant]

  return {
    width: sizes[$size].button,
    height: sizes[$size].button,
    minWidth: sizes[$size].button,
    borderRadius: '50%',
    border: `1px solid ${theme.border}`,
    backgroundColor: theme.bg,
    color: theme.color,
    cursor: 'pointer',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    transition: 'all 0.2s ease',
    outline: 'none',
    fontFamily: 'inherit',
    animation: $isConnecting ? `${pulseAnimation} 1.5s ease-in-out infinite` : 'none',

    '&:hover:not(:disabled)': {
      backgroundColor: theme.bgHover,
      color: theme.colorHover,
      transform: 'scale(1.05)',
    },

    '&:active:not(:disabled)': {
      transform: 'scale(0.95)',
    },

    '&:disabled': {
      opacity: 0.5,
      cursor: 'not-allowed',
    },

    '& .MuiSvgIcon-root': {
      fontSize: sizes[$size].icon,
    },

    // Touch-friendly on mobile
    '@media (pointer: coarse)': {
      minWidth: Math.max(sizes[$size].button, 44),
      minHeight: Math.max(sizes[$size].button, 44),
    },
  }
})

// Container for voice controls
const ControlsContainer = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
})

// Status text
const StatusText = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $variant?: 'default' | 'error' }>(({ $variant = 'default' }) => ({
  fontSize: '0.75rem',
  fontFamily: 'var(--game-font-body)',
  color: $variant === 'error'
    ? 'var(--game-error, #ef4444)'
    : 'var(--game-text-secondary, #94a3b8)',
  whiteSpace: 'nowrap',
}))

// Loading spinner
const LoadingSpinner = styled(Box)({
  width: 20,
  height: 20,
  border: '2px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  borderTop: '2px solid var(--game-primary, #3b82f6)',
  borderRadius: '50%',
  animation: `${rotateAnimation} 1s linear infinite`,
})

// Volume popover styling
const VolumePopover = styled(Popover)({
  '& .MuiPopover-paper': {
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.98))',
    border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
    borderRadius: '8px',
    boxShadow: '0 4px 20px rgba(0, 0, 0, 0.3)',
  },
})

const VolumeContainer = styled(Box)({
  padding: '12px 16px',
  width: 140,
})

const VolumeLabel = styled(Typography)({
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  marginBottom: '8px',
  textTransform: 'uppercase',
  letterSpacing: '0.05em',
})

const VolumeSlider = styled(Slider)({
  color: 'var(--game-primary, #3b82f6)',
  '& .MuiSlider-track': {
    border: 'none',
  },
  '& .MuiSlider-thumb': {
    width: 14,
    height: 14,
    backgroundColor: 'var(--game-text-primary, #ffffff)',
    '&:hover, &.Mui-focusVisible': {
      boxShadow: '0 0 0 8px var(--game-primary-glow, rgba(0, 240, 255, 0.16))',
    },
  },
  '& .MuiSlider-rail': {
    backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  },
})

/**
 * Voice Controls - displayed when connected
 */
function VoiceControls({
  size,
  showVolumeControls = true,
  isMobile = false,
}: {
  size: 'small' | 'medium' | 'large'
  showVolumeControls?: boolean
  isMobile?: boolean
}) {
  const { localParticipant } = useLocalParticipant()
  const [volume, setVolume] = useState(100)
  const [volumeAnchor, setVolumeAnchor] = useState<HTMLElement | null>(null)

  const isMuted = !localParticipant.isMicrophoneEnabled

  const handleMuteToggle = useCallback(() => {
    if (localParticipant) {
      localParticipant.setMicrophoneEnabled(isMuted)
    }
  }, [localParticipant, isMuted])

  const handleVolumeChange = useCallback((_: Event, newValue: number | number[]) => {
    const vol = newValue as number
    setVolume(vol)
    // TODO: Implement actual volume control via Web Audio API
  }, [])

  const handleVolumeClick = useCallback((e: React.MouseEvent<HTMLButtonElement>) => {
    setVolumeAnchor(e.currentTarget)
  }, [])

  return (
    <ControlsContainer>
      {/* Mute/Unmute button */}
      <VoiceButton
        $size={size}
        $variant={isMuted ? 'error' : 'success'}
        onClick={handleMuteToggle}
        whileTap={{ scale: 0.9 }}
        aria-label={isMuted ? 'Unmute microphone' : 'Mute microphone'}
      >
        {isMuted ? <MicOffIcon /> : <MicIcon />}
      </VoiceButton>

      {/* Volume control - hide on mobile to save space */}
      {showVolumeControls && !isMobile && (
        <>
          <VoiceButton
            $size={size}
            $variant="muted"
            onClick={handleVolumeClick}
            aria-label="Adjust volume"
          >
            <VolumeUpIcon />
          </VoiceButton>

          <VolumePopover
            open={Boolean(volumeAnchor)}
            anchorEl={volumeAnchor}
            onClose={() => setVolumeAnchor(null)}
            anchorOrigin={{
              vertical: 'top',
              horizontal: 'center',
            }}
            transformOrigin={{
              vertical: 'bottom',
              horizontal: 'center',
            }}
          >
            <VolumeContainer>
              <VolumeLabel>Volume</VolumeLabel>
              <VolumeSlider
                value={volume}
                onChange={handleVolumeChange}
                aria-label="Volume"
                min={0}
                max={100}
                size="small"
              />
            </VolumeContainer>
          </VolumePopover>
        </>
      )}
    </ControlsContainer>
  )
}

/**
 * LiveKit Voice Button Component
 *
 * Main button for voice session control.
 * Shows phone icon when disconnected, controls when connected.
 */
export function LiveKitVoiceButton({
  size = 'medium',
  sx = {},
  showVolumeControls = true,
  position = 'inline',
}: LiveKitVoiceButtonProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  const { isConnected, isConnecting, error, connect, disconnect } = useLiveKitVoiceContext()

  // Loading state
  if (isConnecting) {
    return (
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          ...sx,
        }}
      >
        <VoiceButton
          $size={size}
          $variant="primary"
          $isConnecting
          disabled
          aria-label="Connecting to voice"
        >
          <LoadingSpinner />
        </VoiceButton>
        {!isMobile && (
          <StatusText>Connecting...</StatusText>
        )}
      </Box>
    )
  }

  // Connected state - show voice controls
  if (isConnected) {
    return (
      <AnimatePresence mode="wait">
        <Box
          component={motion.div}
          initial={{ opacity: 0, scale: 0.9 }}
          animate={{ opacity: 1, scale: 1 }}
          exit={{ opacity: 0, scale: 0.9 }}
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1,
            ...sx,
          }}
        >
          <VoiceControls
            size={size}
            showVolumeControls={showVolumeControls}
            isMobile={isMobile}
          />

          {/* Disconnect button */}
          <VoiceButton
            $size={size}
            $variant="error"
            onClick={disconnect}
            whileTap={{ scale: 0.9 }}
            aria-label="End voice chat"
          >
            <PhoneDisabledIcon />
          </VoiceButton>
        </Box>
      </AnimatePresence>
    )
  }

  // Disconnected state - show connect button
  return (
    <AnimatePresence mode="wait">
      <Box
        component={motion.div}
        initial={{ opacity: 0, scale: 0.9 }}
        animate={{ opacity: 1, scale: 1 }}
        exit={{ opacity: 0, scale: 0.9 }}
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          ...sx,
        }}
      >
        <VoiceButton
          $size={size}
          $variant={error ? 'muted' : 'primary'}
          onClick={connect}
          disabled={Boolean(error)}
          whileTap={{ scale: 0.9 }}
          aria-label={error || 'Start voice chat'}
        >
          <PhoneIcon />
        </VoiceButton>

        {error && !isMobile && (
          <StatusText $variant="error">
            {error.length > 30 ? `${error.slice(0, 30)}...` : error}
          </StatusText>
        )}
      </Box>
    </AnimatePresence>
  )
}

export default LiveKitVoiceButton
