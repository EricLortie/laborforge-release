import React, { useEffect, useMemo, useRef, useState } from 'react'
import { useLocalParticipant, useParticipants, useRoomContext } from '@livekit/components-react'
import {
  Box,
  keyframes,
  styled,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { motion } from 'framer-motion'
import { RoomEvent } from 'livekit-client'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * LiveKit Audio Visualizer
 *
 * Visualizes audio levels from LiveKit room participants.
 * Shows real-time audio waveform or level bars for active speakers.
 * Uses game theme CSS variables for consistent styling.
 *
 * @example
 * ```tsx
 * <LiveKitVoiceProvider agentId={1} ecosystemId={1}>
 *   <LiveKitAudioVisualizer variant="bars" />
 * </LiveKitVoiceProvider>
 * ```
 */



/** Visualizer variant */
export type VisualizerVariant = 'bars' | 'waveform' | 'circle' | 'minimal'

/** Size variant for responsive sizing */
export type VisualizerSize = 'sm' | 'md' | 'lg'

/** Props for LiveKitAudioVisualizer */
export interface LiveKitAudioVisualizerProps {
  /** Visualization variant */
  variant?: VisualizerVariant
  /** Size variant (responsive) */
  size?: VisualizerSize
  /** Width of the visualizer (overrides size) */
  width?: number | string
  /** Height of the visualizer (overrides size) */
  height?: number
  /** Primary color (CSS variable or value) */
  color?: string
  /** Secondary color for gradients */
  secondaryColor?: string
  /** Number of bars (for 'bars' variant) */
  barCount?: number
  /** Whether to show local participant audio */
  showLocal?: boolean
  /** Whether to show remote participant audio */
  showRemote?: boolean
  /** Whether to show glow effect */
  glow?: boolean
}

// Animation keyframes
const waveAnimation = keyframes`
  0%, 100% {
    transform: scaleY(0.3);
  }
  50% {
    transform: scaleY(1);
  }
`

const pulseAnimation = keyframes`
  0%, 100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.6;
    transform: scale(1.15);
  }
`

// Size configurations
const SIZE_CONFIG = {
  sm: { width: 80, height: 24, barCount: 8, barWidth: 2, gap: 2 },
  md: { width: 120, height: 32, barCount: 12, barWidth: 3, gap: 2 },
  lg: { width: 160, height: 48, barCount: 16, barWidth: 4, gap: 3 },
}

// Container with game theme
const VisualizerContainer = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $glow?: boolean }>(({ $glow }) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  borderRadius: '8px',
  overflow: 'hidden',
  padding: '4px',
  background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.6))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
  ...($glow && {
    boxShadow: '0 0 16px var(--game-primary-glow, rgba(0, 240, 255, 0.15))',
  }),
}))

// Individual bar for bars visualizer
interface BarProps {
  $height: number
  $color: string
  $active: boolean
  $index: number
  $barWidth: number
  $glow: boolean
}

const Bar = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<BarProps>(({ $height, $color, $active, $index, $barWidth, $glow }) => ({
  width: $barWidth,
  height: $height,
  borderRadius: $barWidth / 2,
  backgroundColor: $active ? $color : 'var(--game-surface-medium, #374151)',
  transition: 'height 50ms ease-out, background-color 100ms ease',
  animation: $active ? `${waveAnimation} 0.6s ease-in-out infinite` : 'none',
  animationDelay: `${$index * 0.05}s`,
  ...($glow && $active && {
    boxShadow: `0 0 8px ${$color}`,
  }),
}))

// Circle visualizer container
const CircleContainer = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  position: 'relative',
})

interface CircleProps {
  $size: number
  $color: string
  $active: boolean
  $glow: boolean
}

const PulsingCircle = styled(motion.div, {
  shouldForwardProp: shouldForwardTransientProp,
})<CircleProps>(({ $size, $color, $active, $glow }) => ({
  width: $size,
  height: $size,
  borderRadius: '50%',
  backgroundColor: $active ? $color : 'var(--game-surface-medium, #374151)',
  opacity: $active ? 0.8 : 0.3,
  animation: $active ? `${pulseAnimation} 1s ease-in-out infinite` : 'none',
  ...($glow && $active && {
    boxShadow: `0 0 20px ${$color}, 0 0 40px ${$color}50`,
  }),
}))

// Minimal dot indicator
interface DotProps {
  $active: boolean
  $color: string
}

const MinimalDot = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<DotProps>(({ $active, $color }) => ({
  width: 8,
  height: 8,
  borderRadius: '50%',
  backgroundColor: $active ? $color : 'var(--game-text-muted, #64748b)',
  transition: 'background-color 100ms ease-out',
  animation: $active ? `${pulseAnimation} 1s infinite` : 'none',
}))

/**
 * Bars Visualizer - vertical bars that respond to audio levels
 */
function BarsVisualizer({
  height,
  color,
  barCount,
  barWidth,
  gap,
  audioLevel,
  glow,
}: {
  height: number
  color: string
  barCount: number
  barWidth: number
  gap: number
  audioLevel: number
  glow: boolean
}) {
  // Generate bar heights based on audio level with wave pattern
  const bars = useMemo(() => {
    return Array.from({ length: barCount }, (_, i) => {
      // Create a wave-like pattern that responds to audio
      const center = barCount / 2
      const distanceFromCenter = Math.abs(i - center) / center
      const baseHeight = 0.2 + 0.8 * audioLevel
      const waveOffset = Math.sin((Date.now() / 100 + i * 0.5)) * 0.15
      const centerBoost = 1 - distanceFromCenter * 0.4 // Bars in center are taller
      const barHeight = Math.min(1, Math.max(0.15, (baseHeight + waveOffset * audioLevel) * centerBoost))
      return barHeight
    })
  }, [barCount, audioLevel])

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'flex-end',
        justifyContent: 'center',
        gap: `${gap}px`,
        height,
      }}
    >
      {bars.map((barHeight, i) => (
        <Bar
          key={i}
          $height={barHeight * height}
          $color={color}
          $active={audioLevel > 0.05}
          $index={i}
          $barWidth={barWidth}
          $glow={glow}
          initial={{ scaleY: 0.2 }}
          animate={{ scaleY: barHeight }}
          transition={{ duration: 0.05 }}
          style={{ transformOrigin: 'bottom' }}
        />
      ))}
    </Box>
  )
}

/**
 * Circle Visualizer - pulsing circle based on audio level
 */
function CircleVisualizer({
  height,
  color,
  audioLevel,
  glow,
}: {
  height: number
  color: string
  audioLevel: number
  glow: boolean
}) {
  const baseSize = height * 0.6
  const scale = 0.5 + 0.5 * audioLevel

  return (
    <CircleContainer sx={{ width: height, height }}>
      <PulsingCircle
        $size={baseSize}
        $color={color}
        $active={audioLevel > 0.05}
        $glow={glow}
        initial={{ scale: 0.5 }}
        animate={{ scale }}
        transition={{ duration: 0.1 }}
      />
    </CircleContainer>
  )
}

/**
 * Minimal Visualizer - simple dot indicator
 */
function MinimalVisualizer({
  color,
  audioLevel,
}: {
  color: string
  audioLevel: number
}) {
  return (
    <MinimalDot
      $active={audioLevel > 0.1}
      $color={color}
    />
  )
}

/**
 * Waveform Visualizer - canvas-based waveform
 */
function WaveformVisualizer({
  width,
  height,
  color,
  secondaryColor,
  audioLevel,
  glow,
}: {
  width: number
  height: number
  color: string
  secondaryColor?: string
  audioLevel: number
  glow: boolean
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const animationRef = useRef<number>()

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return

    const ctx = canvas.getContext('2d')
    if (!ctx) return

    const draw = () => {
      // Clear canvas
      ctx.clearRect(0, 0, width, height)

      // Draw waveform
      const amplitude = audioLevel * height * 0.4
      const frequency = 3
      const phase = Date.now() / 100

      // Create gradient if secondary color provided
      if (secondaryColor) {
        const gradient = ctx.createLinearGradient(0, 0, width, 0)
        gradient.addColorStop(0, color)
        gradient.addColorStop(0.5, secondaryColor)
        gradient.addColorStop(1, color)
        ctx.strokeStyle = gradient
      } else {
        ctx.strokeStyle = color
      }

      ctx.lineWidth = 2
      ctx.lineCap = 'round'

      // Add glow effect
      if (glow && audioLevel > 0.05) {
        ctx.shadowColor = color
        ctx.shadowBlur = 10
      } else {
        ctx.shadowBlur = 0
      }

      ctx.beginPath()

      for (let x = 0; x < width; x++) {
        const y = height / 2 + Math.sin((x / width) * Math.PI * frequency + phase) * amplitude
        if (x === 0) {
          ctx.moveTo(x, y)
        } else {
          ctx.lineTo(x, y)
        }
      }

      ctx.stroke()

      animationRef.current = requestAnimationFrame(draw)
    }

    draw()

    return () => {
      if (animationRef.current) {
        cancelAnimationFrame(animationRef.current)
      }
    }
  }, [width, height, color, secondaryColor, audioLevel, glow])

  return (
    <canvas
      ref={canvasRef}
      width={width}
      height={height}
      style={{ display: 'block' }}
    />
  )
}

/**
 * LiveKit Audio Visualizer Component
 *
 * Main visualizer component that tracks audio levels from participants.
 */
export function LiveKitAudioVisualizer({
  variant = 'bars',
  size = 'md',
  width,
  height,
  color = 'var(--game-success, #10b981)',
  secondaryColor = 'var(--game-primary, #3b82f6)',
  barCount,
  showLocal = true,
  showRemote = true,
  glow = true,
}: LiveKitAudioVisualizerProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  const room = useRoomContext()
  const { localParticipant } = useLocalParticipant()
  const participants = useParticipants()
  const [audioLevel, setAudioLevel] = useState(0)

  // Get size configuration
  const sizeConfig = SIZE_CONFIG[isMobile ? 'sm' : size]

  // Use provided dimensions or fall back to size config
  const numericWidth = typeof width === 'number' ? width : (typeof width === 'string' ? parseInt(width) || sizeConfig.width : sizeConfig.width)
  const numericHeight = height ?? sizeConfig.height
  const effectiveBarCount = barCount ?? sizeConfig.barCount

  // Track audio levels from participants
  useEffect(() => {
    if (!room) return

    const updateAudioLevel = () => {
      let maxLevel = 0

      // Check local participant
      if (showLocal && localParticipant) {
        const localLevel = localParticipant.audioLevel || 0
        maxLevel = Math.max(maxLevel, localLevel)
      }

      // Check remote participants
      if (showRemote) {
        participants.forEach((p) => {
          if (p.identity !== localParticipant?.identity) {
            const level = p.audioLevel || 0
            maxLevel = Math.max(maxLevel, level)
          }
        })
      }

      setAudioLevel(maxLevel)
    }

    // Update on speaking changes
    room.on(RoomEvent.ActiveSpeakersChanged, updateAudioLevel)

    // Poll for smoother updates
    const interval = setInterval(updateAudioLevel, 50)

    return () => {
      room.off(RoomEvent.ActiveSpeakersChanged, updateAudioLevel)
      clearInterval(interval)
    }
  }, [room, localParticipant, participants, showLocal, showRemote])

  // Render appropriate visualizer variant
  const renderVisualizer = () => {
    switch (variant) {
      case 'bars':
        return (
          <BarsVisualizer
            height={numericHeight}
            color={color}
            barCount={effectiveBarCount}
            barWidth={sizeConfig.barWidth}
            gap={sizeConfig.gap}
            audioLevel={audioLevel}
            glow={glow}
          />
        )
      case 'waveform':
        return (
          <WaveformVisualizer
            width={numericWidth}
            height={numericHeight}
            color={color}
            secondaryColor={secondaryColor}
            audioLevel={audioLevel}
            glow={glow}
          />
        )
      case 'circle':
        return (
          <CircleVisualizer
            height={numericHeight}
            color={color}
            audioLevel={audioLevel}
            glow={glow}
          />
        )
      case 'minimal':
        return (
          <MinimalVisualizer
            color={color}
            audioLevel={audioLevel}
          />
        )
      default:
        return null
    }
  }

  // Minimal variant doesn't need container
  if (variant === 'minimal') {
    return renderVisualizer()
  }

  return (
    <VisualizerContainer
      $glow={glow && audioLevel > 0.1}
      sx={{
        width: typeof width === 'string' ? width : numericWidth + 8,
        height: numericHeight + 8,
      }}
    >
      {renderVisualizer()}
    </VisualizerContainer>
  )
}

export default LiveKitAudioVisualizer
