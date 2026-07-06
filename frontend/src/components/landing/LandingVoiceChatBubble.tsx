import React, { useCallback, useEffect, useMemo, useState } from 'react'
import WaveIcon from '@mui/icons-material/GraphicEq'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import {
  Box,
  Typography,
  alpha,
  keyframes
} from '@mui/material'
import { createPublicConversation } from '../../api'
import type { ConversationContext } from '../../services/chatSessionService'
import AudioRing, { type AudioRingState } from '../chat-bubble/AudioRing'
import { SafeAvatar } from '../common/SafeAvatar'
import { useVoiceSession } from '../../contexts/VoiceSessionContext'
import { GameTooltip } from '../game'
/**
 * LandingVoiceChatBubble
 *
 * Landing-page-only voice bubble:
 * - Creates a public guest conversation (guest_visibility=public) so voice WS can join.
 * - Uses the existing voice chat hook and AudioRing visualization.
 * - Shows rich state feedback: listening waveform, speaking animation, agent avatar.
 */

export interface LandingVoiceChatBubbleProps {
  agentId: number
  ecosystemId: number
  agentName: string
  ecosystemName?: string
  agentAvatar?: string
  ecosystemLogo?: string
  ecosystemSlug?: string
  size?: 'sm' | 'md' | 'lg'
  context?: ConversationContext
  disabled?: boolean
}

const sizeMap = {
  sm: 60,
  md: 80,
  lg: 100,
} as const

// Waveform animation for speaking state
const wave = keyframes`
  0%, 100% { transform: scaleY(0.3); }
  50% { transform: scaleY(1); }
`

// Pulse animation for connecting
const pulse = keyframes`
  0%, 100% { opacity: 0.5; transform: scale(1); }
  50% { opacity: 1; transform: scale(1.1); }
`

// State colors
const stateColors = {
  idle: '#6b7280',
  connecting: '#f59e0b',
  listening: '#3b82f6',
  processing: '#06b6d4',
  speaking: '#8b5cf6',
  error: '#ef4444',
}

export default function LandingVoiceChatBubble({
  agentId,
  ecosystemId,
  agentName,
  ecosystemName,
  agentAvatar,
  ecosystemLogo,
  ecosystemSlug,
  size = 'md',
  context,
  disabled = false,
}: LandingVoiceChatBubbleProps) {
  const bubbleSize = sizeMap[size]
  const voiceSession = useVoiceSession()
  const [conversationId, setConversationId] = useState<number | null>(null)
  const [localError, setLocalError] = useState<string | null>(null)
  const [creatingConversation, setCreatingConversation] = useState(false)

  const forcedContext: ConversationContext | undefined = useMemo(() => {
    const base = context || {
      source: 'landing_page',
      source_url: '/',
      source_component: 'LandingVoiceChatBubble',
      origin: 'user_initiated',
    }
    return {
      ...base,
      extra: {
        ...(base.extra || {}),
        // Force public guest conversations for the landing voice bubble so the WS can join in public_mode.
        guest_visibility: 'public',
      },
    }
  }, [context])

  useEffect(() => {
    const active = voiceSession.activeSession
    if (!active || !active.isPublic) return
    if (active.agentId !== agentId || active.ecosystemId !== ecosystemId) return
    if (active.surface !== 'landing') return
    setConversationId(active.conversationId)
  }, [agentId, ecosystemId, voiceSession.activeSession])

  const sessionMatch = conversationId
    ? voiceSession.matchesSession({
        backend: 'websocket',
        agentId,
        conversationId,
        ecosystemId,
        isPublic: true,
      })
    : false

  const ringState: AudioRingState = useMemo(() => {
    if (sessionMatch && voiceSession.error) return 'error'
    if (localError) return 'error'
    if (sessionMatch && voiceSession.isSpeaking) return 'speaking'
    if (sessionMatch && voiceSession.isRecording) return 'listening'
    if (creatingConversation || (sessionMatch && voiceSession.isConnecting)) return 'connecting'
    if (sessionMatch && voiceSession.isProcessing) return 'processing'
    return 'idle'
  }, [
    creatingConversation,
    localError,
    sessionMatch,
    voiceSession.error,
    voiceSession.isConnecting,
    voiceSession.isProcessing,
    voiceSession.isRecording,
    voiceSession.isSpeaking,
  ])

  const audioLevel = sessionMatch ? voiceSession.audioLevel : 0
  const error = (sessionMatch ? voiceSession.error : null) || localError
  const isRecording = sessionMatch ? voiceSession.isRecording : false

  const handleClick = useCallback(async () => {
    if (disabled || creatingConversation) return
    setLocalError(null)

    if (sessionMatch && voiceSession.isConnected) {
      await voiceSession.toggleRecording()
      return
    }

    let resolvedConversationId = conversationId
    if (!resolvedConversationId) {
      try {
        setCreatingConversation(true)
        const response = await createPublicConversation(agentId, {
          source: forcedContext?.source || 'landing_page',
          source_url: forcedContext?.source_url || window.location.pathname,
          source_component: forcedContext?.source_component || 'LandingVoiceChatBubble',
          source_description: forcedContext?.source_description,
          origin: forcedContext?.origin || 'user_initiated',
          modality: 'voice',
          surface: 'landing_page',
          audience: 'public',
          transport: 'voice+websocket',
          guest_visibility: 'public',
          extra: {
            ...(forcedContext?.extra || {}),
            ui_surface: 'landing',
            voice_entry: 'landing_bubble',
            chat_entry_url: window.location.pathname + window.location.search,
          },
        })
        resolvedConversationId = response.data.conversation_id || response.data.id
        setConversationId(resolvedConversationId)
      } catch (err: any) {
        setLocalError(err?.response?.data?.detail || err?.message || 'Failed to start voice chat')
        return
      } finally {
        setCreatingConversation(false)
      }
    }

    if (!resolvedConversationId) {
      setLocalError('Failed to start voice chat')
      return
    }

    await voiceSession.startSession({
      backend: 'websocket',
      agentId,
      agentName,
      conversationId: resolvedConversationId,
      ecosystemId,
      ecosystemSlug,
      isPublic: true,
      chatPath: `${window.location.pathname}${window.location.search}`,
      surface: 'landing',
    })
  }, [
    agentId,
    agentName,
    conversationId,
    creatingConversation,
    disabled,
    ecosystemId,
    ecosystemSlug,
    forcedContext,
    sessionMatch,
    voiceSession,
  ])

  const center = useMemo(() => {
    if (error) {
      return (
        <GameTooltip title={error}>
          <MicOffIcon sx={{ fontSize: bubbleSize * 0.4, color: stateColors.error }} />
        </GameTooltip>
      )
    }

    // Speaking state: show animated waveform
    if (ringState === 'speaking') {
      return (
        <Box sx={{ display: 'flex', gap: 0.4, alignItems: 'center', justifyContent: 'center' }}>
          {[0, 1, 2, 3, 4].map((i) => (
            <Box
              key={i}
              sx={{
                width: bubbleSize * 0.035,
                height: bubbleSize * 0.22,
                bgcolor: stateColors.speaking,
                borderRadius: 1,
                animation: `${wave} 0.5s ease-in-out infinite`,
                animationDelay: `${i * 0.08}s`,
              }}
            />
          ))}
        </Box>
      )
    }

    // Listening state: show pulsing mic
    if (ringState === 'listening') {
      return (
        <MicIcon
          sx={{
            fontSize: bubbleSize * 0.45,
            color: stateColors.listening,
          }}
        />
      )
    }

    // Connecting state: show animated wave icon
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

    // Processing/thinking state: show pulsing dots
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
      return <SafeAvatar src={ecosystemLogo} alt={ecosystemName || agentName} variant_size="small" sx={{ width: '100%', height: '100%' }} />
    }
    return <MicIcon sx={{ fontSize: bubbleSize * 0.4, color: stateColors.idle }} />
  }, [agentAvatar, agentName, bubbleSize, ecosystemLogo, ecosystemName, error, ringState])

  // State label for active states
  const stateLabel = useMemo(() => {
    if (ringState === 'listening') return 'Listening...'
    if (ringState === 'processing') return voiceSession.statusMessage || 'Thinking...'
    if (ringState === 'speaking') return 'Speaking...'
    if (ringState === 'connecting') return 'Connecting...'
    return null
  }, [ringState, voiceSession.statusMessage])

  const isActive = ringState !== 'idle' && ringState !== 'error'

  return (
    <GameTooltip title={isActive ? stateLabel : `Voice chat with ${agentName}`} placement="top">
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.75 }}>
        <AudioRing
          size={bubbleSize}
          audioLevel={audioLevel}
          state={ringState as AudioRingState}
          onClick={handleClick}
          disabled={disabled}
        >
          {center}
        </AudioRing>
        {/* Agent name - always visible */}
        <Typography
          sx={{
            color: isActive ? stateColors[ringState] : alpha('#fff', 0.7),
            fontWeight: isActive ? 700 : 500,
            fontSize: bubbleSize * 0.11,
            textAlign: 'center',
            maxWidth: bubbleSize * 1.4,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            transition: 'all 0.3s ease',
          }}
        >
          {isActive ? stateLabel : agentName}
        </Typography>
      </Box>
    </GameTooltip>
  )
}

