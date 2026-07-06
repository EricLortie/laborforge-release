import { Component, ErrorInfo, ReactNode } from 'react'
import MicOffIcon from '@mui/icons-material/MicOff'
import RefreshIcon from '@mui/icons-material/Refresh'
import WarningIcon from '@mui/icons-material/Warning'
import { Box, Button, Typography, styled } from '@mui/material'
import { motion } from 'framer-motion'
import { logger } from '../../utils/logger'
import { shouldForwardTransientProp } from '../../utils/styled'

const log = logger.scope('GameVoiceErrorBoundary')

/**
 * GameVoiceErrorBoundary Component
 *
 * Error boundary specifically designed for voice-related components.
 * Catches errors in voice recording, playback, and WebSocket connections
 * without crashing the entire chat interface.
 *
 * Phase 5: Polish & Error Handling
 */



/** Props for GameVoiceErrorBoundary */
export interface GameVoiceErrorBoundaryProps {
  /** Child components to wrap */
  children: ReactNode
  /** Fallback component to render on error (optional) */
  fallback?: ReactNode
  /** Called when error occurs */
  onError?: (error: Error, errorInfo: ErrorInfo) => void
  /** Called when user clicks retry */
  onRetry?: () => void
  /** Size variant for the error UI */
  size?: 'compact' | 'standard'
  /** Whether to show voice icon (for voice-specific contexts) */
  showVoiceIcon?: boolean
}

/** State for the error boundary */
interface GameVoiceErrorBoundaryState {
  hasError: boolean
  error: Error | null
  errorInfo: ErrorInfo | null
}

const ErrorContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'compact' | 'standard' }>(({ $size }) => ({
  display: 'flex',
  flexDirection: $size === 'compact' ? 'row' : 'column',
  alignItems: 'center',
  justifyContent: 'center',
  gap: $size === 'compact' ? 8 : 12,
  padding: $size === 'compact' ? '8px 12px' : '16px 20px',
  backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
  border: '1px solid var(--game-error, #ef4444)',
  borderRadius: '8px',
  minHeight: $size === 'compact' ? 40 : 80,
}))

const ErrorIcon = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'compact' | 'standard' }>(({ $size }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: $size === 'compact' ? 28 : 40,
  height: $size === 'compact' ? 28 : 40,
  borderRadius: '50%',
  backgroundColor: 'rgba(239, 68, 68, 0.1)',
  color: 'var(--game-error, #ef4444)',
  '& .MuiSvgIcon-root': {
    fontSize: $size === 'compact' ? 16 : 24,
  },
}))

const ErrorContent = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'compact' | 'standard' }>(({ $size }) => ({
  display: 'flex',
  flexDirection: 'column',
  alignItems: $size === 'compact' ? 'flex-start' : 'center',
  gap: 4,
  flex: 1,
}))

const ErrorTitle = styled(Typography)(({
  fontFamily: 'var(--game-font-heading)',
  fontWeight: 600,
  color: 'var(--game-text-primary, #ffffff)',
}))

const ErrorMessage = styled(Typography)(({
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
}))

const RetryButton = styled(Button)(({
  backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  borderRadius: '6px',
  color: 'var(--game-text-secondary, #a0aec0)',
  fontFamily: 'var(--game-font-body)',
  textTransform: 'none',
  padding: '4px 12px',
  minWidth: 'auto',
  '&:hover': {
    backgroundColor: 'var(--game-surface-light, rgba(50, 61, 79, 0.8))',
    borderColor: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
  },
}))

/**
 * GameVoiceErrorBoundary - Error boundary for voice components
 *
 * Catches errors in voice-related components and displays a
 * game-themed error UI with retry functionality.
 *
 * Common voice errors caught:
 * - MediaStream/getUserMedia failures
 * - AudioContext errors
 * - WebSocket connection failures
 * - Transcription service errors
 */
export class GameVoiceErrorBoundary extends Component<
  GameVoiceErrorBoundaryProps,
  GameVoiceErrorBoundaryState
> {
  constructor(props: GameVoiceErrorBoundaryProps) {
    super(props)
    this.state = {
      hasError: false,
      error: null,
      errorInfo: null,
    }
  }

  static getDerivedStateFromError(error: Error): Partial<GameVoiceErrorBoundaryState> {
    return {
      hasError: true,
      error,
    }
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    // Log the error for debugging
    log.error('Caught error:', error)
    log.error('Error info:', errorInfo)

    this.setState({ errorInfo })

    // Call the onError callback if provided
    this.props.onError?.(error, errorInfo)
  }

  /**
   * Get a user-friendly error message based on the error type
   */
  private getErrorMessage(): string {
    const { error } = this.state
    if (!error) return 'An error occurred with voice input.'

    const errorMessage = error.message.toLowerCase()

    // Media/microphone errors
    if (errorMessage.includes('permission denied') || errorMessage.includes('notallowed')) {
      return 'Microphone access denied. Please enable microphone permissions.'
    }
    if (errorMessage.includes('notfound') || errorMessage.includes('not found')) {
      return 'No microphone found. Please connect a microphone.'
    }
    if (errorMessage.includes('getusermedia') || errorMessage.includes('mediastream')) {
      return 'Could not access microphone. Please check your audio settings.'
    }

    // Audio context errors
    if (errorMessage.includes('audiocontext') || errorMessage.includes('audio context')) {
      return 'Audio playback error. Please refresh the page.'
    }

    // WebSocket errors
    if (errorMessage.includes('websocket') || errorMessage.includes('connection')) {
      return 'Voice connection lost. Click retry to reconnect.'
    }

    // Network errors
    if (errorMessage.includes('network') || errorMessage.includes('fetch')) {
      return 'Network error. Please check your connection.'
    }

    // Default message
    return 'Voice input encountered an error. Click retry to try again.'
  }

  /**
   * Handle retry button click
   */
  private handleRetry = (): void => {
    this.setState({
      hasError: false,
      error: null,
      errorInfo: null,
    })

    this.props.onRetry?.()
  }

  render(): ReactNode {
    const { hasError, error } = this.state
    const { children, fallback, size = 'standard', showVoiceIcon = true } = this.props

    if (hasError) {
      // Render custom fallback if provided
      if (fallback) {
        return fallback
      }

      // Render default error UI
      return (
        <ErrorContainer
          $size={size}
          initial={{ opacity: 0, scale: 0.95 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.2 }}
          role="alert"
          aria-live="assertive"
        >
          <ErrorIcon $size={size}>
            {showVoiceIcon ? <MicOffIcon /> : <WarningIcon />}
          </ErrorIcon>

          <ErrorContent $size={size}>
            <ErrorTitle variant={size === 'compact' ? 'caption' : 'body2'}>
              Voice Error
            </ErrorTitle>
            <ErrorMessage variant="caption">
              {this.getErrorMessage()}
            </ErrorMessage>
          </ErrorContent>

          <RetryButton
            onClick={this.handleRetry}
            startIcon={<RefreshIcon sx={{ fontSize: size === 'compact' ? 14 : 16 }} />}
            size="small"
            aria-label="Retry voice input"
          >
            Retry
          </RetryButton>
        </ErrorContainer>
      )
    }

    return children
  }
}

export default GameVoiceErrorBoundary
