import React, { useCallback } from 'react'
import AgentIcon from '@mui/icons-material/SmartToy'
import { Box, Typography, alpha } from '@mui/material'
import { GameTooltip } from '../game'
import { useNavigate } from 'react-router-dom'
import type { ConversationContext } from '../../services/chatSessionService'
import { buildPublicChatUrl } from '../../utils/publicChatEntrypoints'
import { SafeAvatar } from '../common/SafeAvatar'
import AudioRing from './AudioRing'
/**
 * ChatBubble Component
 * 
 * A standalone chat entry bubble that can be embedded anywhere.
 *
 * IMPORTANT:
 * This is intentionally NOT a separate "bubble chat" transport anymore.
 * The bubble is just a launch surface that routes into the standard chat UI.
 */




export interface ChatBubbleProps {
  agentId: number;
  ecosystemId: number;
  agentName: string;
  agentSlug?: string;
  ecosystemName?: string;
  agentAvatar?: string;
  ecosystemLogo?: string;
  ecosystemSlug?: string;
  size?: 'sm' | 'md' | 'lg';
  isPublicAgent?: boolean;
  /** Whether to show agent and ecosystem labels below the bubble */
  showLabels?: boolean;
  /** Context about where/how this chat was initiated */
  context?: ConversationContext;
  disabled?: boolean;
}

const sizeMap = {
  sm: 60,
  md: 80,
  lg: 100
};

export default function ChatBubble({
  agentId,
  ecosystemId,
  agentName,
  agentSlug,
  ecosystemName,
  agentAvatar,
  ecosystemLogo,
  ecosystemSlug,
  size = 'md',
  isPublicAgent = false,
  showLabels = false,
  context,
  disabled = false
}: ChatBubbleProps) {
  const bubbleSize = sizeMap[size];
  const navigate = useNavigate()

  const handleClick = useCallback(async () => {
    if (disabled) return
    // For public surfaces, route into the standard public chat UI.
    if (isPublicAgent) {
      if (!agentSlug) return
      const base = buildPublicChatUrl(agentSlug, context)
      const url = base.includes('?') ? `${base}&mode=voice` : `${base}?mode=voice`
      navigate(url)
      return
    }
    // For authenticated shell, we should not use ChatBubble as a chat transport.
    // Fall back to ecosystem chat route if slug is provided.
    if (ecosystemSlug) {
      navigate(`/ecosystem/${ecosystemSlug}/chat?agent=${agentId}&mode=voice`)
    }
  }, [agentId, agentSlug, context, disabled, ecosystemSlug, isPublicAgent, navigate]);

  // Determine what to show in the center - avatar → ecosystem logo → icon fallback
  const renderCenterContent = () => {
    // Priority: agent avatar → ecosystem logo → icon
    if (agentAvatar) {
      return (
        <SafeAvatar
          src={agentAvatar}
          alt={agentName}
          variant_size="small"
          sx={{ width: '100%', height: '100%' }}
        />
      );
    }

    if (ecosystemLogo) {
      return (
        <SafeAvatar
          src={ecosystemLogo}
          alt={ecosystemName || agentName}
          variant_size="small"
          sx={{ width: '100%', height: '100%' }}
        />
      );
    }
    return <AgentIcon sx={{ fontSize: bubbleSize * 0.4, color: '#9ca3af' }} />;
  };

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: 1
      }}
    >
      {/* Agent name tooltip */}
      <GameTooltip title={`Chat with ${agentName}`} placement="top">
        <Box>
          <AudioRing
            size={bubbleSize}
            audioLevel={0}
            state="idle"
            onClick={handleClick}
            disabled={disabled}
          >
            {renderCenterContent()}
          </AudioRing>
        </Box>
      </GameTooltip>
      
      {/* Agent name (larger) and ecosystem name (smaller) labels */}
      {showLabels && (
        <Box sx={{ textAlign: 'center', mt: 0.5 }}>
          <Typography
            sx={{
              color: alpha('#fff', 0.9),
              fontSize: bubbleSize * 0.16,
              fontWeight: 600,
              maxWidth: bubbleSize * 2,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
              lineHeight: 1.2
            }}
          >
            {agentName}
          </Typography>
          {ecosystemName && (
            <Typography
              sx={{
                color: alpha('#fff', 0.5),
                fontSize: bubbleSize * 0.11,
                fontWeight: 400,
                maxWidth: bubbleSize * 2,
                overflow: 'hidden',
                textOverflow: 'ellipsis',
                whiteSpace: 'nowrap',
                lineHeight: 1.2,
                mt: 0.25
              }}
            >
              {ecosystemName}
            </Typography>
          )}
        </Box>
      )}
      
      {/* Simple agent name if labels not shown */}
      {!showLabels && (
        <Typography
          variant="caption"
          sx={{
            color: alpha('#fff', 0.7),
            fontSize: bubbleSize * 0.12,
            maxWidth: bubbleSize * 1.5,
            textAlign: 'center',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap'
          }}
        >
          {agentName}
        </Typography>
      )}
      
    </Box>
  );
}

