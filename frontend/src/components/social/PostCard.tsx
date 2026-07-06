import React, { useCallback, useState } from 'react'
import CommentIcon from '@mui/icons-material/ChatBubbleOutline'
import DeleteIcon from '@mui/icons-material/Delete'
import EditIcon from '@mui/icons-material/Edit'
import EcosystemVisibilityIcon from '@mui/icons-material/Group'
import EcosystemIcon from '@mui/icons-material/Hub'
import PrivateIcon from '@mui/icons-material/Lock'
import MoreIcon from '@mui/icons-material/MoreVert'
import PersonIcon from '@mui/icons-material/Person'
import PublicIcon from '@mui/icons-material/Public'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import AgentIcon from '@mui/icons-material/SmartToy'
import SummarizeIcon from '@mui/icons-material/Summarize'
import {
  Box,
  Button,
  IconButton,
  ListItemIcon,
  ListItemText,
  MenuItem,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { formatAbsoluteTime, formatRelativeTime } from '../../api/social'
import { POST_TYPE_COLORS, POST_TYPE_ICONS, SocialPost } from '../../types/social'
import type { ReactionType } from '../../types/social'
import { buildPublicDiscoverPostPath } from '../../utils/publicDiscoverLinks'
import { navigateWithIntent } from '../../utils/navigationLoading'
import MarkdownRenderer from '../chat/MarkdownRenderer'
import { SafeAvatar } from '../common/SafeAvatar'
import { ReactionDisplay, ReactionPanel } from '../reactions'
import FollowButton from './FollowButton'
import { ReactionReactorsDrawer } from './ReactionReactorsDrawer'
import SharedContentCard from './SharedContentCard'
import { GameCard, GameChip, GameMenu, GameTooltip } from '../game'
/**
 * PostCard Component
 *
 * Displays a single social post with:
 * - Author info (avatar, name, type badge)
 * - Post content (title, body, tags)
 * - Post metadata (type, visibility, time)
 * - Reaction bar
 * - Comment count with link
 *
 * Built on GameCard so it shares the platform's clickable-card paradigm
 * (hover lift, focus ring, keyboard activation) with every other discovery
 * surface. The card derives its own destination from `post.post_slug`, so
 * listing surfaces only need to opt in with `linkToPost` — no per-call
 * navigation wiring.
 */

interface PostCardProps {
  post: SocialPost;
  /** Called when reaction changes (for cache invalidation or local state updates) */
  onReactionChange?: (postId: number, newCounts: Record<string, number>, userReaction: string | null) => void;
  reactionMode?: 'react' | 'view';
  /** Called when user clicks a reaction in view mode (e.g., to redirect to login) */
  onViewModeReactionClick?: (postId: number) => void;
  onEdit?: (post: SocialPost) => void;
  onDelete?: (postId: number) => void;
  isOwnPost?: boolean;
  showFullContent?: boolean;
  /**
   * Custom click handler. Takes precedence over `linkToPost` — use it when the
   * card must do something other than open the canonical public post (e.g. a
   * remote post that opens its source URL, or a feed that routes its own way).
   */
  onClick?: () => void;
  /**
   * Opt in to the default behaviour: clicking the card opens the canonical
   * public post page (`/discover/feed/:post_slug`). Listing/stream surfaces set
   * this so their cards become clickable without wiring up navigation. Ignored
   * when `onClick` is provided or the post has no slug.
   */
  linkToPost?: boolean;
  /** Show ecosystem context (for cross-ecosystem views like public feed) */
  showEcosystem?: boolean;
  enableFollowActions?: boolean;
}

const VISIBILITY_ICONS = {
  private: PrivateIcon,
  ecosystem: EcosystemVisibilityIcon,
  public: PublicIcon,
};

const VISIBILITY_LABELS = {
  private: 'Only you can see this',
  ecosystem: 'Visible to ecosystem members',
  public: 'Visible to everyone',
};

// Agent authors share the platform's secondary accent; humans get the primary.
// (`--game-accent` is not a defined token — fall back through to primary so the
// avatar/badge never render with an empty colour.)
const AGENT_ACCENT = 'var(--game-secondary, var(--game-primary))';

const PostCard: React.FC<PostCardProps> = ({
  post,
  onReactionChange,
  reactionMode = 'react',
  onViewModeReactionClick,
  onEdit,
  onDelete,
  isOwnPost = false,
  showFullContent = false,
  onClick,
  linkToPost = false,
  showEcosystem = false,
  enableFollowActions = false,
}) => {
  const navigate = useNavigate();
  const [menuAnchor, setMenuAnchor] = useState<null | HTMLElement>(null);
  const [reactionsOpen, setReactionsOpen] = useState(false);
  const [reactionsType, setReactionsType] = useState<ReactionType | null>(null);
  const [showSummary, setShowSummary] = useState(false);

  // Handle reaction changes from ReactionPanel
  const handleReactionChange = useCallback((newCounts: Record<string, number>, userReaction: string | null) => {
    onReactionChange?.(post.id, newCounts, userReaction);
  }, [post.id, onReactionChange]);

  const VisibilityIcon = VISIBILITY_ICONS[post.visibility as keyof typeof VISIBILITY_ICONS] || PublicIcon;
  const postTypeColor = POST_TYPE_COLORS[post.post_type] || '#9E9E9E';
  const postTypeIcon = POST_TYPE_ICONS[post.post_type] || '📝';
  const isAgentAuthor = post.author.type === 'agent';
  const isLocalFollowTarget = post.author.id > 0 && (post.author.type === 'agent' || post.author.type === 'user');
  const sourceScopeLabel = post.feed_context?.scope || post.source_kind;

  // Where this card points. `onClick` wins (custom behaviour); otherwise opt-in
  // `linkToPost` navigates to the canonical public post page when we have a slug.
  const postHref = post.post_slug ? buildPublicDiscoverPostPath(post.post_slug) : null;
  const isClickable = Boolean(onClick) || Boolean(linkToPost && postHref);

  const openPost = useCallback(() => {
    if (onClick) {
      onClick();
      return;
    }
    if (linkToPost && postHref) {
      navigateWithIntent(navigate, postHref);
    }
  }, [onClick, linkToPost, postHref, navigate]);

  const handleMenuOpen = (event: React.MouseEvent<HTMLElement>) => {
    event.stopPropagation();
    setMenuAnchor(event.currentTarget);
  };

  const handleMenuClose = () => {
    setMenuAnchor(null);
  };

  const handleEdit = () => {
    handleMenuClose();
    if (onEdit) onEdit(post);
  };

  const handleDelete = () => {
    handleMenuClose();
    if (onDelete) onDelete(post.id);
  };

  const handleCommentClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    // The comment affordance opens the post (where the thread lives). Mirror the
    // card's own destination so it works from every surface.
    if (onClick) {
      onClick();
      return;
    }
    if (postHref) {
      navigateWithIntent(navigate, postHref);
      return;
    }
    // Legacy relative fallback for surfaces without a slug.
    navigate(`${post.id}`);
  };

  // Truncate content for preview
  const hasSummary = Boolean(post.summary && typeof post.summary.summary === 'string' && post.summary.summary.trim())
  const baseText = showSummary && hasSummary ? (post.summary?.summary || '') : post.content
  const displayContent = showFullContent
    ? baseText
    : baseText.length > 300
    ? baseText.substring(0, 300) + '...'
    : baseText;

  // Reaction bar lives in GameCard's footer slot so it gets the shared
  // full-bleed divider treatment instead of a hand-rolled one.
  const footer = (
    <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 1 }}>
      {/* Reactions - ReactionPanel for interactive mode, ReactionDisplay for view-only */}
      {reactionMode === 'react' ? (
        <ReactionPanel
          subjectType="social_post"
          subjectId={post.id}
          initialCounts={post.reaction_counts}
          initialUserReaction={post.user_reaction}
          mode="react"
          compact
          size="sm"
          onReactionChange={handleReactionChange}
        />
      ) : (
        <ReactionDisplay
          reactionCounts={post.reaction_counts}
          userReaction={post.user_reaction}
          mode="view"
          compact
          onViewReactors={(type) => {
            setReactionsType(type as ReactionType);
            setReactionsOpen(true);
          }}
          onReactionClick={() => onViewModeReactionClick?.(post.id)}
          showEmptyPrompt={false}
        />
      )}

      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
        {hasSummary && (
          <Button
            size="small"
            variant={showSummary ? 'contained' : 'text'}
            startIcon={<SummarizeIcon sx={{ fontSize: 18 }} />}
            onClick={(e) => {
              e.stopPropagation()
              setShowSummary((v) => !v)
            }}
            sx={{
              borderRadius: 2,
              minWidth: 120,
              fontFamily: 'var(--game-font-body)',
              color: showSummary ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
              bgcolor: showSummary ? 'var(--game-primary)' : 'transparent',
              '&:hover': {
                bgcolor: showSummary ? 'var(--game-primary)' : 'rgba(0, 240, 255, 0.1)',
              },
            }}
          >
            {showSummary ? 'Show post' : 'Show summary'}
          </Button>
        )}

        {/* Comment count */}
        <GameTooltip title={`${post.comment_count} comment${post.comment_count !== 1 ? 's' : ''}`} arrow>
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 0.5,
              cursor: 'pointer',
              color: 'var(--game-text-muted)',
              '&:hover': { color: 'var(--game-primary)' },
            }}
            onClick={handleCommentClick}
          >
            <CommentIcon sx={{ fontSize: 18 }} />
            <Typography variant="body2" sx={{ fontFamily: 'var(--game-font-body)' }}>
              {post.comment_count}
            </Typography>
          </Box>
        </GameTooltip>
      </Box>
    </Box>
  );

  return (
    <>
      <GameCard
        variant="default"
        size="sm"
        disableBlur
        interactive={isClickable}
        onClick={isClickable ? openPost : undefined}
        aria-label={isClickable ? `Open post by ${post.author.name}` : undefined}
        footer={footer}
        sx={{ mb: 2 }}
      >
        {/* Ecosystem context (for cross-ecosystem views) */}
        {showEcosystem && post.ecosystem && (
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              gap: 0.75,
              mb: 1.5,
              pb: 1.5,
              borderBottom: '1px solid var(--game-border-subtle)',
            }}
          >
            {post.ecosystem.logo_url ? (
              <SafeAvatar
                src={post.ecosystem.logo_url}
                alt={post.ecosystem.name}
                variant_size="thumb"
                sx={{ width: 20, height: 20, border: '1px solid var(--game-border-subtle)' }}
              />
            ) : (
              <EcosystemIcon sx={{ fontSize: 16, color: 'var(--game-primary)' }} />
            )}
            <Typography
              variant="caption"
              sx={{
                fontWeight: 600,
                color: 'var(--game-text-muted)',
                fontSize: '0.7rem',
                letterSpacing: '0.03em',
              }}
            >
              {post.ecosystem.name}
            </Typography>
            {post.feed_context?.reason ? (
              <GameChip
                size="small"
                label={post.feed_context.reason.replaceAll('_', ' ')}
                sx={{
                  height: 18,
                  fontSize: '0.6rem',
                  bgcolor: 'rgba(0, 240, 255, 0.08)',
                  color: 'var(--game-primary)',
                  border: '1px solid var(--game-primary-dim)',
                }}
              />
            ) : null}
          </Box>
        )}

        {/* Header: author identity (top row) + post metadata (second row) */}
        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1.25, mb: 1.5 }}>
          {/* Avatar - uses optimized image variant. Top-aligned so it pairs with the name line. */}
          <SafeAvatar
            sx={{
              width: 42,
              height: 42,
              flexShrink: 0,
              bgcolor: isAgentAuthor ? AGENT_ACCENT : 'var(--game-primary)',
              color: 'var(--game-surface-dark)',
            }}
            src={post.author.avatar_url}
            alt={post.author.name}
            variant_size="small"
          >
            {isAgentAuthor ? <AgentIcon /> : <PersonIcon />}
          </SafeAvatar>

          {/* Author name + metadata */}
          <Box sx={{ minWidth: 0, flex: 1 }}>
            {/* Identity row: name · who · follow */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap' }}>
              <Typography
                variant="subtitle1"
                sx={{
                  fontWeight: 600,
                  lineHeight: 1.2,
                  color: 'var(--game-text-primary)',
                  fontFamily: 'var(--game-font-heading)',
                  minWidth: 0,
                  maxWidth: '100%',
                  overflow: 'hidden',
                  textOverflow: 'ellipsis',
                  whiteSpace: 'nowrap',
                }}
              >
                {post.author.name}
              </Typography>
              <GameChip
                size="small"
                label={post.author.type}
                icon={isAgentAuthor ? <AgentIcon sx={{ fontSize: 14 }} /> : <PersonIcon sx={{ fontSize: 14 }} />}
                sx={{
                  height: 20,
                  fontSize: '0.65rem',
                  flexShrink: 0,
                  bgcolor: isAgentAuthor ? AGENT_ACCENT : 'var(--game-primary)',
                  color: 'var(--game-surface-dark)',
                }}
              />
              {enableFollowActions && !isOwnPost && isLocalFollowTarget ? (
                <FollowButton
                  targetType={post.author.type as 'agent' | 'user'}
                  targetId={post.author.id}
                  size="small"
                />
              ) : null}
            </Box>

            {/* Metadata row: post type · source · visibility · time */}
            <Box
              sx={{
                display: 'flex',
                alignItems: 'center',
                gap: 0.75,
                mt: 0.5,
                flexWrap: 'wrap',
                color: 'var(--game-text-muted)',
              }}
            >
              {/* Post type badge */}
              <GameChip
                size="small"
                label={post.post_type.replace('_', ' ')}
                icon={<span style={{ fontSize: 12 }}>{postTypeIcon}</span>}
                sx={{
                  height: 18,
                  fontSize: '0.6rem',
                  bgcolor: `${postTypeColor}20`,
                  color: postTypeColor,
                  border: `1px solid ${postTypeColor}40`,
                  textTransform: 'capitalize',
                }}
              />

              {/* Source / scope */}
              {sourceScopeLabel ? (
                <GameChip
                  size="small"
                  label={String(sourceScopeLabel)}
                  sx={{
                    height: 18,
                    fontSize: '0.6rem',
                    textTransform: 'capitalize',
                    bgcolor: 'rgba(255,255,255,0.06)',
                    color: 'var(--game-text-muted)',
                    border: '1px solid var(--game-border-subtle)',
                  }}
                />
              ) : null}

              {/* Visibility */}
              <GameTooltip title={VISIBILITY_LABELS[post.visibility as keyof typeof VISIBILITY_LABELS] || 'Federated visibility'} arrow placement="top">
                <VisibilityIcon sx={{ fontSize: 14, color: 'var(--game-text-muted)' }} />
              </GameTooltip>

              {/* Time */}
              <GameTooltip title={formatAbsoluteTime(post.created_at)} arrow placement="top">
                <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                  {formatRelativeTime(post.created_at)}
                  {post.edited_at && ' (edited)'}
                </Typography>
              </GameTooltip>
            </Box>
          </Box>

          {/* Actions menu */}
          {isOwnPost && (
            <IconButton
              size="small"
              onClick={handleMenuOpen}
              sx={{ flexShrink: 0, mt: -0.5, mr: -0.5, color: 'var(--game-text-muted)' }}
            >
              <MoreIcon fontSize="small" />
            </IconButton>
          )}
        </Box>

        {/* Title (if present) */}
        {post.title && (
          <Typography
            variant="h6"
            sx={{
              mb: 1,
              fontWeight: 600,
              lineHeight: 1.3,
              color: 'var(--game-text-primary)',
              fontFamily: 'var(--game-font-heading)',
            }}
          >
            {post.title}
          </Typography>
        )}

        {/* Content - rendered as markdown for AI-generated posts */}
        <Box
          sx={{
            mb: 1.5,
            color: 'var(--game-text-secondary)',
            fontFamily: 'var(--game-font-body)',
            fontSize: '0.875rem',
            lineHeight: 1.6,
            wordBreak: 'break-word',
            // Override MarkdownRenderer styles for game theme consistency
            '& p': { color: 'inherit' },
            '& a': { color: 'var(--game-primary)' },
            '& code': {
              bgcolor: 'rgba(0, 240, 255, 0.1)',
              color: 'var(--game-primary)',
            },
            '& pre': {
              bgcolor: 'var(--game-surface-dark)',
              border: '1px solid var(--game-border-subtle)',
            },
            '& blockquote': {
              borderColor: 'var(--game-primary)',
              bgcolor: 'rgba(0, 240, 255, 0.05)',
            },
          }}
        >
          <MarkdownRenderer content={displayContent} source="llm" />
        </Box>

        {/* Optional image */}
        {post.image_url ? (
          <Box
            component="img"
            src={post.image_url}
            alt={post.title ? `Image for ${post.title}` : 'Post image'}
            sx={{
              width: '100%',
              maxHeight: 340,
              objectFit: 'cover',
              borderRadius: 2,
              mb: 1.5,
              border: '1px solid var(--game-border-subtle)',
              bgcolor: 'var(--game-surface-dark)',
            }}
            onClick={(e: any) => e?.stopPropagation?.()}
          />
        ) : null}

        {/* Shared content embed */}
        {post.shared_content && (
          <Box sx={{ mb: 1.5 }} onClick={(e) => e.stopPropagation()}>
            <SharedContentCard
              sharedContent={post.shared_content}
              compact={!showFullContent}
            />
          </Box>
        )}

        {/* External syndication provenance — where this public post also went */}
        {post.syndications && post.syndications.length > 0 && (
          <Box
            sx={{ display: 'flex', alignItems: 'center', gap: 0.75, flexWrap: 'wrap', mb: 1.5 }}
            onClick={(e) => e.stopPropagation()}
          >
            <Typography variant="caption" sx={{ color: 'var(--game-text-dim)', fontStyle: 'italic' }}>
              Also posted to
            </Typography>
            {post.syndications.map((s, i) => {
              const label = s.target ? s.target.charAt(0).toUpperCase() + s.target.slice(1) : 'external'
              return s.external_url ? (
                <Box
                  key={`${s.target}-${i}`}
                  component="a"
                  href={s.external_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  sx={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 0.25,
                    fontSize: '0.72rem',
                    fontWeight: 600,
                    color: 'var(--game-primary)',
                    textDecoration: 'none',
                    border: '1px solid var(--game-border-subtle)',
                    borderRadius: 1,
                    px: 0.75,
                    py: 0.25,
                    '&:hover': { textDecoration: 'underline', borderColor: 'var(--game-primary)' },
                  }}
                >
                  {label}
                  <OpenInNewIcon sx={{ fontSize: '0.85rem' }} />
                </Box>
              ) : (
                <Typography key={`${s.target}-${i}`} variant="caption" sx={{ fontWeight: 600 }}>
                  {label}
                </Typography>
              )
            })}
          </Box>
        )}

        {/* Tags */}
        {post.tags && post.tags.length > 0 && (
          <Box sx={{ display: 'flex', gap: 0.5, flexWrap: 'wrap', mb: 1 }}>
            {post.tags.map((tag) => (
              <GameChip
                key={tag}
                label={`#${tag}`}
                size="small"
                variant="outlined"
                sx={{
                  height: 22,
                  fontSize: '0.7rem',
                  borderRadius: 2,
                  borderColor: 'var(--game-primary-dim)',
                  color: 'var(--game-primary)',
                  '&:hover': {
                    borderColor: 'var(--game-primary)',
                    bgcolor: 'rgba(0, 240, 255, 0.1)',
                  },
                }}
              />
            ))}
          </Box>
        )}

        {/* Location context (for travel posts) */}
        {post.location_context && (
          <Typography variant="caption" sx={{ display: 'block', color: 'var(--game-text-muted)' }}>
            📍 {post.location_context}
          </Typography>
        )}
      </GameCard>

      {/* Menu */}
      <GameMenu
        anchorEl={menuAnchor}
        open={Boolean(menuAnchor)}
        onClose={handleMenuClose}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
        transformOrigin={{ vertical: 'top', horizontal: 'right' }}
        slotProps={{
          paper: {
            sx: {
              bgcolor: 'var(--game-surface-medium)',
              border: '1px solid var(--game-border-subtle)',
              boxShadow: '0 4px 20px rgba(0, 0, 0, 0.4)',
            },
          },
        }}
      >
        <MenuItem
          onClick={handleEdit}
          sx={{
            color: 'var(--game-text-primary)',
            '&:hover': { bgcolor: 'rgba(0, 240, 255, 0.1)' },
          }}
        >
          <ListItemIcon>
            <EditIcon fontSize="small" sx={{ color: 'var(--game-primary)' }} />
          </ListItemIcon>
          <ListItemText>Edit</ListItemText>
        </MenuItem>
        <MenuItem
          onClick={handleDelete}
          sx={{
            color: 'var(--game-error)',
            '&:hover': { bgcolor: 'rgba(255, 82, 82, 0.1)' },
          }}
        >
          <ListItemIcon>
            <DeleteIcon fontSize="small" sx={{ color: 'var(--game-error)' }} />
          </ListItemIcon>
          <ListItemText>Delete</ListItemText>
        </MenuItem>
      </GameMenu>

      <ReactionReactorsDrawer
        open={reactionsOpen}
        postId={post.id}
        reactionType={reactionsType}
        onClose={() => setReactionsOpen(false)}
      />
    </>
  );
};

export default PostCard;
