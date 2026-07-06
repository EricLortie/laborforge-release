import { Box, Typography, keyframes, styled } from '@mui/material'
import { motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameElapsedCounter } from '../game/GameElapsedCounter'

/**
 * GameTypingIndicator Component
 *
 * Game-themed typing indicator with multiple animation styles.
 * Shows when an agent is processing/generating a response.
 */



// =============================================================================
// TYPES
// =============================================================================

export type TypingStyle =
  | 'dots'           // Classic bouncing dots
  | 'pulse'          // Pulsing glow effect
  | 'wave'           // Wave animation
  | 'scanner'        // Scanning line effect
  | 'matrix'         // Matrix-style characters
  | 'equalizer'      // Audio equalizer bars

export interface GameTypingIndicatorProps {
  /** Animation style */
  style?: TypingStyle
  /** Agent name to display */
  agentName?: string
  /** Custom message to display */
  message?: string
  /** Size variant */
  size?: 'sm' | 'md' | 'lg'
  /** Whether to show the agent name */
  showName?: boolean
  /** Show the elapsed-time counter (stays hidden until 5s). Default true. */
  showElapsed?: boolean
  /** Epoch ms when the wait/turn started; defaults to mount. */
  elapsedStartedAt?: number
}

// =============================================================================
// KEYFRAMES
// =============================================================================

const dotBounce = keyframes`
  0%, 80%, 100% {
    transform: translateY(0);
    opacity: 0.5;
  }
  40% {
    transform: translateY(-8px);
    opacity: 1;
  }
`

const dotPulse = keyframes`
  0%, 80%, 100% {
    transform: scale(0.6);
    opacity: 0.5;
  }
  40% {
    transform: scale(1);
    opacity: 1;
  }
`

const glowPulse = keyframes`
  0%, 100% {
    box-shadow: 0 0 5px var(--game-primary-glow, rgba(0, 240, 255, 0.3));
    opacity: 0.6;
  }
  50% {
    box-shadow: 0 0 20px var(--game-primary-glow, rgba(0, 240, 255, 0.6));
    opacity: 1;
  }
`

const waveAnimation = keyframes`
  0%, 100% {
    transform: scaleY(0.5);
  }
  50% {
    transform: scaleY(1);
  }
`

const scanLine = keyframes`
  0% {
    transform: translateX(-100%);
  }
  100% {
    transform: translateX(100%);
  }
`

const matrixFade = keyframes`
  0%, 100% {
    opacity: 0.3;
  }
  50% {
    opacity: 1;
  }
`

const equalizerBar = keyframes`
  0%, 100% {
    transform: scaleY(0.3);
  }
  50% {
    transform: scaleY(1);
  }
`

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const IndicatorContainer = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => ({
  display: 'flex',
  alignItems: 'center',
  gap: $size === 'sm' ? '8px' : $size === 'md' ? '10px' : '12px',
  padding: $size === 'sm' ? '6px 10px' : $size === 'md' ? '8px 12px' : '10px 14px',
}))

const DotsContainer = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '4px',
})

const Dot = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $delay: number; $size: 'sm' | 'md' | 'lg' }>(({ $delay, $size }) => ({
  width: $size === 'sm' ? '6px' : $size === 'md' ? '8px' : '10px',
  height: $size === 'sm' ? '6px' : $size === 'md' ? '8px' : '10px',
  borderRadius: '50%',
  backgroundColor: 'var(--game-primary, #00f0ff)',
  animation: `${dotPulse} 1.4s ease-in-out infinite`,
  animationDelay: `${$delay}s`,
}))

const PulseContainer = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
})

const PulseOrb = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => ({
  width: $size === 'sm' ? '12px' : $size === 'md' ? '16px' : '20px',
  height: $size === 'sm' ? '12px' : $size === 'md' ? '16px' : '20px',
  borderRadius: '50%',
  backgroundColor: 'var(--game-primary, #00f0ff)',
  animation: `${glowPulse} 2s ease-in-out infinite`,
}))

const WaveContainer = styled(Box)({
  display: 'flex',
  alignItems: 'flex-end',
  gap: '3px',
  height: '20px',
})

const WaveBar = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $delay: number; $size: 'sm' | 'md' | 'lg' }>(({ $delay, $size }) => ({
  width: $size === 'sm' ? '3px' : $size === 'md' ? '4px' : '5px',
  height: '100%',
  backgroundColor: 'var(--game-primary, #00f0ff)',
  borderRadius: '2px',
  transformOrigin: 'bottom',
  animation: `${waveAnimation} 1s ease-in-out infinite`,
  animationDelay: `${$delay}s`,
}))

const ScannerContainer = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => ({
  width: $size === 'sm' ? '40px' : $size === 'md' ? '60px' : '80px',
  height: $size === 'sm' ? '4px' : $size === 'md' ? '6px' : '8px',
  borderRadius: '4px',
  backgroundColor: 'rgba(0, 240, 255, 0.15)',
  position: 'relative',
  overflow: 'hidden',
}))

const ScannerLine = styled(Box)({
  position: 'absolute',
  top: 0,
  left: 0,
  width: '50%',
  height: '100%',
  background: 'linear-gradient(90deg, transparent, var(--game-primary, #00f0ff), transparent)',
  animation: `${scanLine} 1.5s ease-in-out infinite`,
})

const MatrixContainer = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '2px',
  fontFamily: 'monospace',
  fontSize: '0.8rem',
})

const MatrixChar = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $delay: number }>(({ $delay }) => ({
  color: 'var(--game-primary, #00f0ff)',
  animation: `${matrixFade} 0.8s ease-in-out infinite`,
  animationDelay: `${$delay}s`,
  textShadow: '0 0 5px var(--game-primary-glow, rgba(0, 240, 255, 0.5))',
}))

const EqualizerContainer = styled(Box)({
  display: 'flex',
  alignItems: 'flex-end',
  gap: '2px',
  height: '16px',
})

const EqualizerBar = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $delay: number; $height: number }>(({ $delay, $height }) => ({
  width: '4px',
  height: `${$height}%`,
  backgroundColor: 'var(--game-primary, #00f0ff)',
  borderRadius: '1px',
  transformOrigin: 'bottom',
  animation: `${equalizerBar} ${0.4 + Math.random() * 0.4}s ease-in-out infinite`,
  animationDelay: `${$delay}s`,
}))

const MessageText = styled(Typography, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => ({
  fontSize: $size === 'sm' ? '0.75rem' : $size === 'md' ? '0.85rem' : '0.95rem',
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
  fontStyle: 'italic',
}))

// =============================================================================
// COMPONENT
// =============================================================================

export function GameTypingIndicator({
  style = 'dots',
  agentName,
  message,
  size = 'md',
  showName = true,
  showElapsed = true,
  elapsedStartedAt,
}: GameTypingIndicatorProps) {
  const displayMessage = message || (agentName && showName ? `${agentName} is typing` : 'Thinking')

  const renderIndicator = () => {
    switch (style) {
      case 'dots':
        return (
          <DotsContainer>
            <Dot $delay={0} $size={size} />
            <Dot $delay={0.16} $size={size} />
            <Dot $delay={0.32} $size={size} />
          </DotsContainer>
        )

      case 'pulse':
        return (
          <PulseContainer>
            <PulseOrb $size={size} />
          </PulseContainer>
        )

      case 'wave':
        return (
          <WaveContainer>
            {[0, 0.1, 0.2, 0.3, 0.4].map((delay, i) => (
              <WaveBar key={i} $delay={delay} $size={size} />
            ))}
          </WaveContainer>
        )

      case 'scanner':
        return (
          <ScannerContainer $size={size}>
            <ScannerLine />
          </ScannerContainer>
        )

      case 'matrix':
        const chars = ['>', '_', '|', '/', '\\', '-']
        return (
          <MatrixContainer>
            {[0, 0.15, 0.3, 0.45].map((delay, i) => (
              <MatrixChar key={i} $delay={delay}>
                {chars[Math.floor(Math.random() * chars.length)]}
              </MatrixChar>
            ))}
          </MatrixContainer>
        )

      case 'equalizer':
        return (
          <EqualizerContainer>
            {[80, 60, 100, 40, 90, 50, 70].map((height, i) => (
              <EqualizerBar
                key={i}
                $delay={i * 0.1}
                $height={height}
              />
            ))}
          </EqualizerContainer>
        )

      default:
        return (
          <DotsContainer>
            <Dot $delay={0} $size={size} />
            <Dot $delay={0.16} $size={size} />
            <Dot $delay={0.32} $size={size} />
          </DotsContainer>
        )
    }
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 5 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -5 }}
      transition={{ duration: 0.2 }}
    >
      <IndicatorContainer $size={size}>
        {renderIndicator()}
        {displayMessage && (
          <MessageText $size={size}>{displayMessage}...</MessageText>
        )}
        {showElapsed && (
          <GameElapsedCounter
            startedAt={elapsedStartedAt}
            size={size === 'lg' ? 'md' : 'sm'}
            sx={{ ml: 0.5 }}
          />
        )}
      </IndicatorContainer>
    </motion.div>
  )
}

export default GameTypingIndicator
