import React from 'react'
import InheritIcon from '@mui/icons-material/AccountTree'
import InteractiveIcon from '@mui/icons-material/ChatBubble'
import TemplateIcon from '@mui/icons-material/FileCopy'
import UnlistedIcon from '@mui/icons-material/Link'
import PrivateIcon from '@mui/icons-material/Lock'
import CommunityIcon from '@mui/icons-material/People'
import PublicIcon from '@mui/icons-material/Public'
import ReadOnlyIcon from '@mui/icons-material/Visibility'
import DeprecatedIcon from '@mui/icons-material/Warning'
import { ChipProps } from '@mui/material'
import { GameChip, GameTooltip } from '../game'
/**
 * AccessLevelBadge Component
 * 
 * Displays a visual indicator for the access level of a resource (ecosystem, agent, conversation).
 * Uses consistent colors and icons to communicate visibility and accessibility.
 */



export type AccessLevel = 
  | 'private'
  | 'unlisted'
  | 'read-only'
  | 'interactive'
  | 'public'
  | 'community'
  | 'template'
  | 'deprecated'
  | 'inherit';

interface AccessLevelConfig {
  icon: React.ReactElement;
  label: string;
  color: ChipProps['color'];
  tooltip: string;
}

const ACCESS_LEVEL_CONFIG: Record<AccessLevel, AccessLevelConfig> = {
  private: {
    icon: <PrivateIcon fontSize="small" />,
    label: 'Private',
    color: 'default',
    tooltip: 'Only members can access this resource',
  },
  unlisted: {
    icon: <UnlistedIcon fontSize="small" />,
    label: 'Unlisted',
    color: 'default',
    tooltip: 'Accessible via direct link only',
  },
  'read-only': {
    icon: <ReadOnlyIcon fontSize="small" />,
    label: 'Read-Only',
    color: 'info',
    tooltip: 'Public viewing, no interaction allowed',
  },
  interactive: {
    icon: <InteractiveIcon fontSize="small" />,
    label: 'Interactive',
    color: 'success',
    tooltip: 'Public with rate-limited interaction',
  },
  public: {
    icon: <PublicIcon fontSize="small" />,
    label: 'Public',
    color: 'success',
    tooltip: 'Full public access with rate limits',
  },
  community: {
    icon: <CommunityIcon fontSize="small" />,
    label: 'Community',
    color: 'secondary',
    tooltip: 'Open community with engagement features',
  },
  template: {
    icon: <TemplateIcon fontSize="small" />,
    label: 'Template',
    color: 'primary',
    tooltip: 'Optimized for cloning and forking',
  },
  deprecated: {
    icon: <DeprecatedIcon fontSize="small" />,
    label: 'Deprecated',
    color: 'warning',
    tooltip: 'This resource is deprecated and may be removed',
  },
  inherit: {
    icon: <InheritIcon fontSize="small" />,
    label: 'Inherit',
    color: 'default',
    tooltip: 'Inherits access level from parent ecosystem',
  },
};

export interface AccessLevelBadgeProps {
  accessLevel: string;
  size?: 'small' | 'medium';
  showLabel?: boolean;
  showTooltip?: boolean;
}

export function AccessLevelBadge({
  accessLevel,
  size = 'small',
  showLabel = true,
  showTooltip = true,
}: AccessLevelBadgeProps) {
  const config = ACCESS_LEVEL_CONFIG[accessLevel as AccessLevel] || ACCESS_LEVEL_CONFIG.private;
  
  const chip = (
    <Chip
      icon={config.icon}
      label={showLabel ? config.label : undefined}
      color={config.color}
      size={size}
      sx={{
        '& .MuiChip-icon': {
          marginLeft: showLabel ? undefined : '4px',
          marginRight: showLabel ? undefined : '-4px',
        },
      }}
    />
  );

  if (showTooltip) {
    return (
      <GameTooltip title={config.tooltip} arrow>
        {chip}
      </GameTooltip>
    );
  }

  return chip;
}

export default AccessLevelBadge;


