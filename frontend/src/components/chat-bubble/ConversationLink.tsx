import React from 'react'
import ForumIcon from '@mui/icons-material/Forum'
import OpenIcon from '@mui/icons-material/OpenInNew'
import {
  Box,
  IconButton,
  alpha,
  keyframes
} from '@mui/material'
import { Link } from 'react-router-dom'
import { GameTooltip } from '../game'
/**
 * ConversationLink Component
 * 
 * Small icon that links to the conversation view.
 * Animates in when a conversation is created.
 */

export interface ConversationLinkProps {
  /** Conversation slug (URL-safe identifier) or ID for legacy compatibility */
  conversationId: string | number | null;
  ecosystemSlug?: string;
  size?: 'sm' | 'md' | 'lg';
}

const fadeSlideIn = keyframes`
  0% {
    opacity: 0;
    transform: translateY(-8px) scale(0.8);
  }
  100% {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
`;

const sizeMap = {
  sm: 24,
  md: 32,
  lg: 40
};

export default function ConversationLink({
  conversationId,
  ecosystemSlug,
  size = 'md'
}: ConversationLinkProps) {
  const iconSize = sizeMap[size];
  
  if (!conversationId) {
    return null;
  }
  
  // Build conversation URL (singular 'conversation' matches the route)
  const conversationUrl = ecosystemSlug 
    ? `/ecosystem/${ecosystemSlug}/conversation/${conversationId}`
    : `/conversation/${conversationId}`;

  return (
    <Box
      sx={{
        animation: `${fadeSlideIn} 0.3s ease-out forwards`,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        gap: 0.5
      }}
    >
      <GameTooltip title="View conversation" placement="bottom">
        <IconButton
          component={Link}
          to={conversationUrl}
          size="small"
          sx={{
            width: iconSize,
            height: iconSize,
            bgcolor: alpha('#6366f1', 0.2),
            border: '1px solid',
            borderColor: alpha('#6366f1', 0.3),
            color: '#a5b4fc',
            transition: 'all 0.2s ease',
            '&:hover': {
              bgcolor: alpha('#6366f1', 0.4),
              borderColor: '#6366f1',
              transform: 'scale(1.1)',
              '& .open-icon': {
                opacity: 1,
                transform: 'translate(2px, -2px)'
              }
            }
          }}
        >
          <Box sx={{ position: 'relative', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
            <ForumIcon sx={{ fontSize: iconSize * 0.6 }} />
            <OpenIcon 
              className="open-icon"
              sx={{ 
                fontSize: iconSize * 0.35, 
                position: 'absolute',
                top: -2,
                right: -4,
                opacity: 0,
                transition: 'all 0.2s ease'
              }} 
            />
          </Box>
        </IconButton>
      </GameTooltip>
    </Box>
  );
}

