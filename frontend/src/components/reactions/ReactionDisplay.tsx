import React, { useMemo } from 'react'
import { Box, Skeleton, Typography, styled } from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { ReactionTypeInfo } from '../../types/social'
import ReactionButton from './ReactionButton'
import type { ReactionDisplayProps } from './types'
import { getReactionIcon, getReactionLabel, useReactionTypes } from './useReactionTypes'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * ReactionDisplay Component
 *
 * Displays reaction counts with interactive buttons.
 * Can operate in react mode (interactive) or view mode (display only).
 */



// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const DisplayContainer = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $compact: boolean }>(({ $compact }) => ({
  display: 'flex',
  flexDirection: $compact ? 'row' : 'row',
  flexWrap: 'wrap',
  gap: $compact ? '6px' : '8px',
  alignItems: 'center',
}));

const EmptyPrompt = styled(Typography)(({}) => ({
  color: 'var(--game-text-muted, #6b7280)',
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.75rem',
  fontStyle: 'italic',
  cursor: 'pointer',
  transition: 'color 0.2s ease',
  '&:hover': {
    color: 'var(--game-text-secondary, #a0aab4)',
  },
}));

const TotalBadge = styled(motion.div)(({}) => ({
  display: 'inline-flex',
  alignItems: 'center',
  gap: '4px',
  padding: '4px 8px',
  borderRadius: '12px',
  backgroundColor: 'rgba(255, 255, 255, 0.05)',
  border: '1px solid var(--game-border-subtle, rgba(255, 255, 255, 0.08))',
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.7rem',
  color: 'var(--game-text-muted, #6b7280)',
}));

// =============================================================================
// COMPONENT
// =============================================================================

const ReactionDisplay: React.FC<ReactionDisplayProps> = ({
  reactionCounts,
  userReaction,
  reactionTypes: propReactionTypes,
  mode = 'react',
  compact = false,
  onReactionClick,
  onReactionRemove,
  onViewReactors,
  loading = false,
  disabled = false,
  showEmptyPrompt = true,
  emptyPromptText = 'Be the first to react',
}) => {
  const { reactionTypes: fetchedTypes, isLoading: typesLoading } = useReactionTypes({
    skipFetch: !!propReactionTypes,
  });

  const reactionTypes = propReactionTypes || fetchedTypes;
  const isLoading = loading || typesLoading;

  // Get reactions that have counts, sorted by display order
  const activeReactions = useMemo(() => {
    const withCounts = Object.entries(reactionCounts)
      .filter(([_, count]) => (count as number) > 0)
      .map(([slug, count]) => {
        const typeInfo = reactionTypes.find((t) => t.slug === slug);
        return {
          slug,
          count,
          typeInfo: typeInfo || {
            slug,
            icon: getReactionIcon(slug, reactionTypes),
            label: getReactionLabel(slug, reactionTypes),
            description: '',
            category: 'custom',
            display_order: 999,
            is_system: false,
            analytics_weight: 1,
          } as ReactionTypeInfo,
        };
      });

    return withCounts.sort((a, b) => a.typeInfo.display_order - b.typeInfo.display_order);
  }, [reactionCounts, reactionTypes]);

  const totalReactions = useMemo(
    () => Object.values(reactionCounts).reduce((sum: number, count) => sum + (count as number), 0),
    [reactionCounts]
  );

  const handleReactionClick = (slug: string) => {
    if (mode === 'view') {
      onViewReactors?.(slug);
      return;
    }

    if (userReaction === slug) {
      onReactionRemove?.();
    } else {
      onReactionClick?.(slug);
    }
  };

  // Loading skeleton
  if (isLoading) {
    return (
      <DisplayContainer $compact={compact}>
        <Skeleton variant="rounded" width={60} height={32} />
        <Skeleton variant="rounded" width={60} height={32} />
        <Skeleton variant="rounded" width={60} height={32} />
      </DisplayContainer>
    );
  }

  // Empty state
  if (activeReactions.length === 0 && showEmptyPrompt) {
    return (
      <DisplayContainer $compact={compact}>
        <EmptyPrompt
          onClick={() => {
            if (mode === 'react' && !disabled) {
              // Could trigger picker open here
            }
          }}
        >
          {disabled ? '' : emptyPromptText}
        </EmptyPrompt>
      </DisplayContainer>
    );
  }

  return (
    <DisplayContainer $compact={compact}>
      <AnimatePresence mode="popLayout">
        {activeReactions.map(({ slug, count, typeInfo }) => (
          <motion.div
            key={slug}
            layout
            initial={{ opacity: 0, scale: 0.8 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.8 }}
            transition={{ type: 'spring', stiffness: 400, damping: 25 }}
          >
            <ReactionButton
              reaction={typeInfo}
              count={count}
              isActive={userReaction === slug}
              onClick={() => handleReactionClick(slug)}
              size={compact ? 'sm' : 'md'}
              disabled={disabled || mode === 'view'}
              showCount={true}
              variant={compact ? 'minimal' : 'default'}
              celebrateOnClick={mode === 'react' && userReaction !== slug}
            />
          </motion.div>
        ))}
      </AnimatePresence>

      {/* Total reactions badge (only in compact mode with multiple types) */}
      {compact && activeReactions.length > 1 && totalReactions > 0 && (
        <TotalBadge
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 0.2 }}
        >
          <span>{totalReactions}</span>
          <span style={{ opacity: 0.6 }}>total</span>
        </TotalBadge>
      )}
    </DisplayContainer>
  );
};

export default ReactionDisplay;
