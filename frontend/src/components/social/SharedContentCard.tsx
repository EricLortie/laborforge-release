import React from 'react'
import WorkflowIcon from '@mui/icons-material/AccountTree'
import PostIcon from '@mui/icons-material/Article'
import ConversationIcon from '@mui/icons-material/Chat'
import DocumentIcon from '@mui/icons-material/Description'
import EcosystemIcon from '@mui/icons-material/Hub'
import LinkIcon from '@mui/icons-material/Link'
import ExternalIcon from '@mui/icons-material/OpenInNew'
import AgentIcon from '@mui/icons-material/SmartToy'
import {
  Box,
  Card,
  CardActionArea,
  CardContent,
  CardMedia,
  Skeleton,
  Typography
} from '@mui/material'
import { SharedContent } from '../../types/social'
import { buildResourceUrl, type ResourceType } from '../../utils/resourceUrls'
import { keyboardClickable } from '../../utils/a11y'
import { useEcosystem } from '../EcosystemProvider'
import { GameChip } from '../game'
/**
 * SharedContentCard Component
 *
 * Displays embedded shared content within a social post.
 * Supports both internal resources (documents, conversations, etc.) and external URLs.
 *
 * Features:
 * - Thumbnail/image preview
 * - Title and description
 * - Resource type indicator
 * - Clickable link to resource
 */

interface SharedContentCardProps {
  sharedContent: SharedContent;
  compact?: boolean;
  onClick?: (e: React.MouseEvent) => void;
}

// Icons for different internal resource types
const RESOURCE_TYPE_ICONS: Record<string, React.ElementType> = {
  document: DocumentIcon,
  conversation: ConversationIcon,
  workflow: WorkflowIcon,
  social_post: PostIcon,
  agent: AgentIcon,
  ecosystem: EcosystemIcon,
};

// Labels for resource types
const RESOURCE_TYPE_LABELS: Record<string, string> = {
  document: 'Document',
  conversation: 'Conversation',
  workflow: 'Workflow',
  social_post: 'Post',
  agent: 'Agent',
  ecosystem: 'Ecosystem',
};

const SharedContentCard: React.FC<SharedContentCardProps> = ({
  sharedContent,
  compact = false,
  onClick,
}) => {
  const { type, resource_type, resource_id, url, metadata } = sharedContent;
  const { slug: ecosystemSlug } = useEcosystem();

  // Determine display values
  const isExternal = type === 'external';
  const displayTitle = metadata.title || metadata.display_name || (isExternal ? url : `${resource_type} #${resource_id}`);
  const displayDescription = metadata.description || metadata.summary;
  const imageUrl = metadata.image_url || metadata.thumbnail_url;
  const siteName = metadata.site_name;

  // Get icon for resource type
  const ResourceIcon = isExternal
    ? LinkIcon
    : RESOURCE_TYPE_ICONS[resource_type || ''] || DocumentIcon;

  // Build URL for internal resources
  const resourceUrl = isExternal
    ? url
    : metadata.url_path
      ? `/${metadata.url_path}`
      : resource_type && resource_id
        // resource_type is a loose string on SharedContent; buildResourceUrl
        // gracefully falls back for types outside ResourceType (e.g. 'document',
        // 'social_post'), so assert rather than drop those share links.
        ? buildResourceUrl(resource_type as ResourceType, resource_id, ecosystemSlug)
        : undefined;

  const handleClick = (e?: React.SyntheticEvent) => {
    e?.stopPropagation();
    if (onClick) {
      onClick(e as React.MouseEvent);
    } else if (resourceUrl) {
      if (isExternal) {
        window.open(resourceUrl, '_blank', 'noopener,noreferrer');
      } else {
        // Internal navigation - could use navigate() from react-router
        window.location.href = resourceUrl;
      }
    }
  };

  if (compact) {
    // Compact inline view
    return (
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          p: 1,
          borderRadius: 1,
          bgcolor: 'var(--game-surface-dark)',
          border: '1px solid var(--game-border-subtle)',
          cursor: 'pointer',
          transition: 'all 0.2s ease',
          '&:hover': {
            borderColor: 'var(--game-primary-dim)',
            bgcolor: 'rgba(0, 240, 255, 0.05)',
          },
        }}
        onClick={handleClick}
        {...keyboardClickable(() => handleClick())}
        aria-label={`Open ${displayTitle}`}
      >
        <ResourceIcon sx={{ fontSize: 18, color: 'var(--game-primary)' }} />
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary)',
            fontFamily: 'var(--game-font-body)',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
            flex: 1,
          }}
        >
          {displayTitle}
        </Typography>
        {isExternal && (
          <ExternalIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
        )}
      </Box>
    );
  }

  // Full card view
  return (
    <Card
      sx={{
        bgcolor: 'var(--game-surface-dark)',
        border: '1px solid var(--game-border-subtle)',
        borderRadius: 2,
        overflow: 'hidden',
        transition: 'all 0.2s ease',
        '&:hover': {
          borderColor: 'var(--game-primary-dim)',
          boxShadow: '0 2px 12px rgba(0, 0, 0, 0.2)',
        },
      }}
    >
      <CardActionArea onClick={handleClick}>
        {/* Image preview */}
        {imageUrl && (
          <CardMedia
            component="img"
            height={compact ? 100 : 140}
            image={imageUrl}
            alt={displayTitle || 'Shared content'}
            sx={{
              objectFit: 'cover',
              borderBottom: '1px solid var(--game-border-subtle)',
            }}
          />
        )}

        <CardContent sx={{ p: 1.5, '&:last-child': { pb: 1.5 } }}>
          {/* Resource type badge */}
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.75 }}>
            <GameChip
              size="small"
              icon={<ResourceIcon sx={{ fontSize: 14 }} />}
              label={isExternal ? (siteName || 'External Link') : RESOURCE_TYPE_LABELS[resource_type || ''] || 'Resource'}
              sx={{
                height: 20,
                fontSize: '0.65rem',
                bgcolor: isExternal ? 'var(--game-surface-medium)' : 'var(--game-primary-dim)',
                color: isExternal ? 'var(--game-text-secondary)' : 'var(--game-primary)',
                border: `1px solid ${isExternal ? 'var(--game-border-subtle)' : 'var(--game-primary-dim)'}`,
                '& .MuiChip-icon': {
                  color: 'inherit',
                },
              }}
            />
            {isExternal && (
              <ExternalIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
            )}
          </Box>

          {/* Title */}
          <Typography
            variant="subtitle2"
            sx={{
              fontWeight: 600,
              color: 'var(--game-text-primary)',
              fontFamily: 'var(--game-font-heading)',
              lineHeight: 1.3,
              mb: 0.5,
              display: '-webkit-box',
              WebkitLineClamp: 2,
              WebkitBoxOrient: 'vertical',
              overflow: 'hidden',
            }}
          >
            {displayTitle}
          </Typography>

          {/* Description */}
          {displayDescription && (
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-muted)',
                fontFamily: 'var(--game-font-body)',
                lineHeight: 1.4,
                display: '-webkit-box',
                WebkitLineClamp: 2,
                WebkitBoxOrient: 'vertical',
                overflow: 'hidden',
              }}
            >
              {displayDescription}
            </Typography>
          )}
        </CardContent>
      </CardActionArea>
    </Card>
  );
};

/**
 * Loading skeleton for SharedContentCard
 */
export const SharedContentCardSkeleton: React.FC<{ compact?: boolean }> = ({ compact = false }) => {
  if (compact) {
    return (
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          gap: 1,
          p: 1,
          borderRadius: 1,
          bgcolor: 'var(--game-surface-dark)',
          border: '1px solid var(--game-border-subtle)',
        }}
      >
        <Skeleton variant="circular" width={18} height={18} />
        <Skeleton variant="text" width="70%" height={20} />
      </Box>
    );
  }

  return (
    <Card
      sx={{
        bgcolor: 'var(--game-surface-dark)',
        border: '1px solid var(--game-border-subtle)',
        borderRadius: 2,
        overflow: 'hidden',
      }}
    >
      <Skeleton variant="rectangular" height={140} />
      <CardContent sx={{ p: 1.5, '&:last-child': { pb: 1.5 } }}>
        <Skeleton variant="text" width="30%" height={20} sx={{ mb: 0.5 }} />
        <Skeleton variant="text" width="80%" height={24} sx={{ mb: 0.5 }} />
        <Skeleton variant="text" width="100%" height={16} />
        <Skeleton variant="text" width="60%" height={16} />
      </CardContent>
    </Card>
  );
};

export default SharedContentCard;
