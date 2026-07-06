import React from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import ConversationIcon from '@mui/icons-material/Chat'
import PersonIcon from '@mui/icons-material/Person'
import AgentIcon from '@mui/icons-material/SmartToy'
import TagIcon from '@mui/icons-material/Tag'
import TraceIcon from '@mui/icons-material/Timeline'
import { Box } from '@mui/material'
import { GameChip, GameTooltip } from '../game'
import { Link as RouterLink } from 'react-router-dom'
import { buildResourceUrl, getResourceDisplayName } from '../../utils/resourceUrls'
import { useEcosystem } from '../EcosystemProvider'
/**
 * NavigableLink
 * 
 * Reusable component for creating clickable links to related resources from logs.
 * Provides consistent styling and navigation behavior across the logging system.
 */

export type ResourceType = 'user' | 'agent' | 'conversation' | 'workflow' | 'trace' | 'tag';

interface NavigableLinkProps {
  type: ResourceType;
  id: string | number;
  label?: string;
  size?: 'small' | 'medium';
  variant?: 'filled' | 'outlined';
  onClick?: () => void;
  slug?: string;  // For agents, use slug if available
  displayName?: string;  // Pre-computed display name
}

const RESOURCE_CONFIG: Record<ResourceType, {
  icon: React.ReactElement;
  color: 'primary' | 'secondary' | 'success' | 'info' | 'warning' | 'error' | 'default';
  getPath: (id: string | number, ecosystemSlug: string, slug?: string) => string;
  getLabel: (id: string | number, displayName?: string) => string;
}> = {
  user: {
    icon: <PersonIcon />,
    color: 'primary',
    getPath: (id, ecosystemSlug) => `/users/${id}`,
    getLabel: (id, displayName) => displayName || `User #${id}`,
  },
  agent: {
    icon: <AgentIcon />,
    color: 'secondary',
    getPath: (id, ecosystemSlug, slug) => {
      // Use standardized URL builder for agents
      if (slug) {
        return buildResourceUrl('agent', slug, ecosystemSlug, { useSlug: true });
      }
      return buildResourceUrl('agent', id, ecosystemSlug);
    },
    getLabel: (id, displayName) => displayName || `Agent #${id}`,
  },
  conversation: {
    icon: <ConversationIcon />,
    color: 'info',
    getPath: (id, ecosystemSlug) => buildResourceUrl('conversation', id, ecosystemSlug),
    getLabel: (id, displayName) => displayName || `Conversation #${id}`,
  },
  workflow: {
    icon: <WorkflowIcon />,
    color: 'success',
    getPath: (id, ecosystemSlug) => buildResourceUrl('workflow', id, ecosystemSlug),
    getLabel: (id, displayName) => displayName || `Workflow #${id}`,
  },
  trace: {
    icon: <TraceIcon />,
    color: 'warning',
    getPath: (id, ecosystemSlug) => `/logging/trace/${id}`,
    getLabel: (id, displayName) => displayName || `Trace ${String(id).substring(0, 8)}...`,
  },
  tag: {
    icon: <TagIcon />,
    color: 'default',
    getPath: (id, ecosystemSlug) => `/logging?tag=${id}`,
    getLabel: (id, displayName) => displayName || String(id),
  },
};

export const NavigableLink: React.FC<NavigableLinkProps> = ({
  type,
  id,
  label,
  size = 'small',
  variant = 'outlined',
  onClick,
  slug,
  displayName,
}) => {
  const { slug: ecosystemSlug } = useEcosystem();
  const config = RESOURCE_CONFIG[type];
  const displayLabel = label || displayName || config.getLabel(id, displayName);
  const path = config.getPath(id, ecosystemSlug || '', slug);
  
  const handleClick = (e: React.MouseEvent) => {
    if (onClick) {
      e.preventDefault();
      onClick();
    }
  };
  
  return (
    <GameTooltip title={`View ${type}: ${displayLabel}`} arrow>
      <GameChip
        icon={config.icon}
        label={displayLabel}
        size={size}
        color={config.color}
        variant={variant}
        component={RouterLink}
        to={path}
        onClick={handleClick}
        clickable
        sx={{
          cursor: 'pointer',
          '&:hover': {
            opacity: 0.8,
          },
        }}
      />
    </GameTooltip>
  );
};

/**
 * NavigableLinkGroup
 * 
 * Groups multiple navigable links with consistent spacing.
 */
interface NavigableLinkGroupProps {
  children: React.ReactNode;
  label?: string;
}

export const NavigableLinkGroup: React.FC<NavigableLinkGroupProps> = ({ children, label }) => {
  return (
    <Box>
      {label && (
        <Box sx={{ mb: 0.5, fontSize: '0.75rem', color: 'text.secondary', fontWeight: 500 }}>
          {label}
        </Box>
      )}
      <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap' }}>
        {children}
      </Box>
    </Box>
  );
};

export default NavigableLink;

