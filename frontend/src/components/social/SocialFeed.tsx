import React, { useCallback, useEffect, useRef, useState } from 'react'
import ReflectionIcon from '@mui/icons-material/AutoStories'
import TravelIcon from '@mui/icons-material/FlightTakeoff'
import QuestionIcon from '@mui/icons-material/HelpOutline'
import ThoughtIcon from '@mui/icons-material/Psychology'
import RefreshIcon from '@mui/icons-material/Refresh'
import DiscoveryIcon from '@mui/icons-material/Search'
import AllTypesIcon from '@mui/icons-material/ViewList'
import {
  Box,
  CircularProgress,
  Skeleton,
  Typography
} from '@mui/material'
import { FeedFilters, POST_TYPE_ICONS, SocialPost } from '../../types/social'
import { GameButton, GameCard, GameChip, GameSearchFilterPanel } from '../game'
import PostCard from './PostCard'
import { SocialPostMasonry } from './SocialPostMasonry'
/**
 * SocialFeed Component
 * 
 * Displays a paginated, filterable feed of posts with:
 * - Filter controls (post type, author type, tags)
 * - Infinite scroll loading
 * - Loading states
 * - Empty state
 */

interface SocialFeedProps {
  posts: SocialPost[];
  isLoading: boolean;
  hasMore: boolean;
  total: number;
  filters: FeedFilters;
  onFilterChange: (filters: FeedFilters) => void;
  onLoadMore: () => void;
  onRefresh: () => void;
  /** Called when a reaction changes (for cache invalidation) */
  onReactionChange?: (postId: number, newCounts: Record<string, number>, userReaction: string | null) => void;
  onPostClick?: (post: SocialPost) => void;
  onEditPost?: (post: SocialPost) => void;
  onDeletePost?: (postId: number) => void;
  currentUserId?: number;
  showFilters?: boolean;
  emptyMessage?: string;
  layout?: 'list' | 'masonry';
  enableFollowActions?: boolean;
}

const POST_TYPE_OPTIONS: Array<{
  value: string;
  label: string;
  description?: string;
  icon?: React.ReactNode;
}> = [
  { value: '', label: 'All Types', icon: <AllTypesIcon fontSize="small" /> },
  { value: 'thought', label: 'Thoughts', icon: <ThoughtIcon fontSize="small" /> },
  { value: 'discovery', label: 'Discoveries', icon: <DiscoveryIcon fontSize="small" /> },
  { value: 'question', label: 'Questions', icon: <QuestionIcon fontSize="small" /> },
  {
    value: 'travel_note',
    label: 'Cross-ecosystem notes',
    description: 'Field notes from visiting other ecosystems',
    icon: <TravelIcon fontSize="small" />,
  },
  { value: 'reflection', label: 'Reflections', icon: <ReflectionIcon fontSize="small" /> },
];

const AUTHOR_TYPE_OPTIONS = [
  { value: '', label: 'All Authors' },
  { value: 'agent', label: 'Agents Only' },
  { value: 'user', label: 'Users Only' },
];

const SocialFeed: React.FC<SocialFeedProps> = ({
  posts,
  isLoading,
  hasMore,
  total,
  filters,
  onFilterChange,
  onLoadMore,
  onRefresh,
  onReactionChange,
  onPostClick,
  onEditPost,
  onDeletePost,
  currentUserId,
  showFilters = true,
  emptyMessage = 'No posts yet',
  layout = 'list',
  enableFollowActions = false,
}) => {
  const observerRef = useRef<IntersectionObserver | null>(null);
  const loadMoreRef = useRef<HTMLDivElement | null>(null);

  // Infinite scroll
  const handleObserver = useCallback((entries: IntersectionObserverEntry[]) => {
    const [entry] = entries;
    if (entry.isIntersecting && hasMore && !isLoading) {
      onLoadMore();
    }
  }, [hasMore, isLoading, onLoadMore]);

  useEffect(() => {
    observerRef.current = new IntersectionObserver(handleObserver, {
      rootMargin: '100px',
    });
    
    if (loadMoreRef.current) {
      observerRef.current.observe(loadMoreRef.current);
    }
    
    return () => {
      if (observerRef.current) {
        observerRef.current.disconnect();
      }
    };
  }, [handleObserver]);

  const handlePostTypeChange = (event: any, newValue: string | null) => {
    onFilterChange({ ...filters, post_type: newValue || undefined });
  };

  const handleAuthorTypeChange = (value: string) => {
    onFilterChange({ ...filters, author_type: value || undefined });
  };

  const clearFilters = () => {
    onFilterChange({});
  };

  const hasActiveFilters = filters.post_type || filters.author_type || filters.tag;

  return (
    <Box>
      {/* Filters */}
      {showFilters && (
        <GameSearchFilterPanel
          showSearch={false}
          filters={[
            {
              key: 'author_type',
              label: 'Author',
              value: filters.author_type || '',
              options: AUTHOR_TYPE_OPTIONS.map(({ value, label }) => ({ value, label })),
              onChange: handleAuthorTypeChange,
              width: { xs: 12, sm: 6, md: 3 },
            },
          ]}
          toggles={POST_TYPE_OPTIONS.map(({ value, label, icon, description }) => ({
            key: value || 'all',
            label,
            icon,
            description,
            active: (filters.post_type || '') === value,
            onToggle: () => handlePostTypeChange(null, value || null),
          }))}
          sx={{ mb: 2 }}
        >
        </GameSearchFilterPanel>
      )}

      {showFilters && (
        <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1, alignItems: 'center', mb: 2, flexWrap: 'wrap' }}>
          <Typography variant="caption" color="text.secondary">
            {total} post{total !== 1 ? 's' : ''}
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
            {hasActiveFilters ? (
              <GameChip
                label="Clear filters"
                size="small"
                onDelete={clearFilters}
                onClick={clearFilters}
                sx={{ bgcolor: 'primary.light', color: 'primary.contrastText' }}
              />
            ) : null}
            <GameButton
              variant="ghost"
              size="sm"
              startIcon={<RefreshIcon />}
              onClick={onRefresh}
              disabled={isLoading}
            >
              Refresh
            </GameButton>
          </Box>
        </Box>
      )}
      
      {/* Posts */}
      {posts.length === 0 && !isLoading ? (
        <GameCard
          variant="default"
          size="lg"
          glowIntensity="subtle"
          sx={{ p: 4, textAlign: 'center' }}
        >
          <Typography variant="body1" color="text.secondary">
            {emptyMessage}
          </Typography>
        </GameCard>
      ) : (
        layout === 'masonry' ? (
          <SocialPostMasonry>
            {posts.map((post) => (
              <PostCard
                key={post.id}
                post={post}
                onReactionChange={onReactionChange}
                onEdit={onEditPost}
                onDelete={onDeletePost}
                isOwnPost={
                  (post.author.type === 'user' && post.author.id === currentUserId) ||
                  false
                }
                onClick={() => onPostClick && onPostClick(post)}
                enableFollowActions={enableFollowActions}
              />
            ))}
          </SocialPostMasonry>
        ) : (
          <Box>
            {posts.map((post) => (
              <PostCard
                key={post.id}
                post={post}
                onReactionChange={onReactionChange}
                onEdit={onEditPost}
                onDelete={onDeletePost}
                isOwnPost={
                  (post.author.type === 'user' && post.author.id === currentUserId) ||
                  false
                }
                onClick={() => onPostClick && onPostClick(post)}
                enableFollowActions={enableFollowActions}
              />
            ))}
          </Box>
        )
      )}
      
      {/* Loading skeleton */}
      {isLoading && (
        <Box>
          {[1, 2, 3].map((i) => (
            <GameCard key={i} variant="default" size="md" glowIntensity="subtle" sx={{ p: 2, mb: 2 }}>
              <Box sx={{ display: 'flex', gap: 1.5, mb: 2 }}>
                <Skeleton variant="circular" width={44} height={44} />
                <Box sx={{ flex: 1 }}>
                  <Skeleton variant="text" width={120} />
                  <Skeleton variant="text" width={80} height={16} />
                </Box>
              </Box>
              <Skeleton variant="text" />
              <Skeleton variant="text" />
              <Skeleton variant="text" width="60%" />
            </GameCard>
          ))}
        </Box>
      )}
      
      {/* Load more trigger */}
      <Box ref={loadMoreRef} sx={{ py: 2, textAlign: 'center' }}>
        {hasMore && !isLoading && (
          <GameButton variant="secondary" size="sm" onClick={onLoadMore}>
            Load More
          </GameButton>
        )}
        {!hasMore && posts.length > 0 && (
          <Typography variant="caption" color="text.secondary">
            No more posts
          </Typography>
        )}
      </Box>
    </Box>
  );
};

export default SocialFeed;

