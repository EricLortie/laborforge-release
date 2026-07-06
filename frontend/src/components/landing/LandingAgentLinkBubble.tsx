import React, { useCallback, useMemo } from 'react'
import ChatBubbleOutlineIcon from '@mui/icons-material/ChatBubbleOutline'
import { Box, Typography, alpha } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { keyboardClickable } from '../../utils/a11y'
import AudioRing from '../chat-bubble/AudioRing'
import { SafeAvatar } from '../common/SafeAvatar'
import { GameTooltip } from '../game'
/**
 * LandingAgentLinkBubble
 *
 * Capability fallback for the landing constellation. When voice chat is not
 * available, an agent bubble keeps the exact idle look of
 * {@link LandingVoiceChatBubble} (AudioRing + avatar + name) but navigates to
 * the agent's public text-chat surface (/discover/agents/:slug) instead of
 * starting a voice session. Visual parity keeps the voice/text swap seamless —
 * only the action and tooltip differ — so resolving the mode after data loads
 * causes no layout shift.
 */

export interface LandingAgentLinkBubbleProps {
  agentName: string
  agentSlug?: string
  agentAvatar?: string
  ecosystemLogo?: string
  ecosystemName?: string
  size?: 'sm' | 'md' | 'lg'
}

const sizeMap = {
  sm: 60,
  md: 80,
  lg: 100,
} as const

// Matches AudioRing's idle palette so the fallback bubble is visually identical
// to the voice bubble at rest.
const idleColor = '#6b7280'

export default function LandingAgentLinkBubble({
  agentName,
  agentSlug,
  agentAvatar,
  ecosystemLogo,
  ecosystemName,
  size = 'md',
}: LandingAgentLinkBubbleProps) {
  const bubbleSize = sizeMap[size]
  const navigate = useNavigate()

  const target = agentSlug ? `/discover/agents/${agentSlug}` : '/discover/agents'
  const go = useCallback(() => {
    navigateWithIntent(navigate, target)
  }, [navigate, target])

  const center = useMemo(() => {
    if (agentAvatar) {
      return <SafeAvatar src={agentAvatar} alt={agentName} variant_size="small" sx={{ width: '100%', height: '100%' }} />
    }
    if (ecosystemLogo) {
      return <SafeAvatar src={ecosystemLogo} alt={ecosystemName || agentName} variant_size="small" sx={{ width: '100%', height: '100%' }} />
    }
    return <ChatBubbleOutlineIcon sx={{ fontSize: bubbleSize * 0.4, color: idleColor }} />
  }, [agentAvatar, agentName, bubbleSize, ecosystemLogo, ecosystemName])

  return (
    <GameTooltip title={`Chat with ${agentName}`} placement="top">
      <Box
        onClick={go}
        {...keyboardClickable(go)}
        aria-label={`Chat with ${agentName}`}
        sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 0.75, cursor: 'pointer' }}
      >
        <AudioRing size={bubbleSize} audioLevel={0} state="idle">
          {center}
        </AudioRing>
        {/* Agent name - always visible (matches LandingVoiceChatBubble idle) */}
        <Typography
          sx={{
            color: alpha('#fff', 0.7),
            fontWeight: 500,
            fontSize: bubbleSize * 0.11,
            textAlign: 'center',
            maxWidth: bubbleSize * 1.4,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {agentName}
        </Typography>
      </Box>
    </GameTooltip>
  )
}
