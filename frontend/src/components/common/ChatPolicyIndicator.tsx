import React from 'react'
import OpenIcon from '@mui/icons-material/AllInclusive'
import DisabledIcon from '@mui/icons-material/Block'
import ChatIcon from '@mui/icons-material/ChatBubble'
import AuthenticatedIcon from '@mui/icons-material/Lock'
import MembersOnlyIcon from '@mui/icons-material/People'
import RateLimitedIcon from '@mui/icons-material/Speed'
import {
  Box,
  ChipProps,
  Typography
} from '@mui/material'
import { GameChip, GameTooltip } from '../game'
/**
 * ChatPolicyIndicator Component
 * 
 * Displays chat availability status with rate limit information.
 * Shows whether an agent can be chatted with and any restrictions.
 */

export type ChatPolicy = 
  | 'disabled'
  | 'members_only'
  | 'authenticated'
  | 'rate_limited'
  | 'open';

interface ChatPolicyConfig {
  icon: React.ReactElement;
  label: string;
  color: ChipProps['color'];
  tooltip: string;
}

const CHAT_POLICY_CONFIG: Record<ChatPolicy, ChatPolicyConfig> = {
  disabled: {
    icon: <DisabledIcon fontSize="small" />,
    label: 'Chat Unavailable',
    color: 'default',
    tooltip: 'This agent does not accept chat messages',
  },
  members_only: {
    icon: <MembersOnlyIcon fontSize="small" />,
    label: 'Members Only',
    color: 'secondary',
    tooltip: 'Only ecosystem members can chat with this agent',
  },
  authenticated: {
    icon: <AuthenticatedIcon fontSize="small" />,
    label: 'Login Required',
    color: 'info',
    tooltip: 'Sign in to chat with this agent',
  },
  rate_limited: {
    icon: <RateLimitedIcon fontSize="small" />,
    label: 'Chat Available',
    color: 'success',
    tooltip: 'Chat is available with rate limits',
  },
  open: {
    icon: <OpenIcon fontSize="small" />,
    label: 'Chat Open',
    color: 'success',
    tooltip: 'Chat is available without restrictions',
  },
};

export interface ChatRateLimits {
  per_hour?: number;
  per_day?: number;
}

export interface ChatPolicyIndicatorProps {
  chatPolicy: string;
  chatRateLimits?: ChatRateLimits;
  canChat?: boolean;
  rateLimited?: boolean;
  size?: 'small' | 'medium';
  showLabel?: boolean;
  showRateLimits?: boolean;
}

export function ChatPolicyIndicator({
  chatPolicy,
  chatRateLimits,
  canChat,
  rateLimited,
  size = 'small',
  showLabel = true,
  showRateLimits = true,
}: ChatPolicyIndicatorProps) {
  const config = CHAT_POLICY_CONFIG[chatPolicy as ChatPolicy] || CHAT_POLICY_CONFIG.disabled;
  
  // Build tooltip with rate limit info
  let tooltipContent = config.tooltip;
  if (chatPolicy === 'rate_limited' && chatRateLimits && showRateLimits) {
    const limits = [];
    if (chatRateLimits.per_hour) {
      limits.push(`${chatRateLimits.per_hour}/hour`);
    }
    if (chatRateLimits.per_day) {
      limits.push(`${chatRateLimits.per_day}/day`);
    }
    if (limits.length > 0) {
      tooltipContent = `${config.tooltip} (${limits.join(', ')})`;
    }
  }
  
  // Show rate limit warning if currently limited
  if (rateLimited) {
    tooltipContent = 'Rate limit reached. Please try again later.';
  }

  // Determine actual display color based on canChat status
  let displayColor = config.color;
  if (canChat === false && chatPolicy !== 'disabled') {
    displayColor = 'warning';
  }
  if (rateLimited) {
    displayColor = 'error';
  }

  // Build label with optional rate limit info
  let label = config.label;
  if (chatPolicy === 'rate_limited' && chatRateLimits?.per_hour && showRateLimits && showLabel) {
    label = `Chat (${chatRateLimits.per_hour}/hr)`;
  }
  if (rateLimited) {
    label = 'Rate Limited';
  }

  const chip = (
    <GameChip
      icon={config.icon}
      label={showLabel ? label : undefined}
      color={displayColor}
      size={size}
      sx={{
        '& .MuiChip-icon': {
          marginLeft: showLabel ? undefined : '4px',
          marginRight: showLabel ? undefined : '-4px',
        },
      }}
    />
  );

  return (
    <GameTooltip title={tooltipContent} arrow>
      {chip}
    </GameTooltip>
  );
}

/**
 * Compact chat status for card displays
 */
export interface ChatStatusProps {
  chatPolicy: string;
  canChat?: boolean;
  chatRateLimits?: ChatRateLimits;
}

export function ChatStatus({ chatPolicy, canChat, chatRateLimits }: ChatStatusProps) {
  if (chatPolicy === 'disabled' || canChat === false) {
    return (
      <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, color: 'text.secondary' }}>
        <DisabledIcon fontSize="small" />
        <Typography variant="caption">No chat</Typography>
      </Box>
    );
  }

  const icon = chatPolicy === 'open' ? <OpenIcon fontSize="small" color="success" /> : <ChatIcon fontSize="small" color="success" />;
  const limitText = chatPolicy === 'rate_limited' && chatRateLimits?.per_hour 
    ? `${chatRateLimits.per_hour}/hr`
    : chatPolicy === 'open' ? 'unlimited' : '';

  return (
    <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, color: 'success.main' }}>
      {icon}
      <Typography variant="caption" color="success.main">
        Chat {limitText && `(${limitText})`}
      </Typography>
    </Box>
  );
}

export default ChatPolicyIndicator;

