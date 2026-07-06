import React, { useCallback, useState } from 'react'
import ThumbDownIcon from '@mui/icons-material/ThumbDown'
import ThumbDownOutlinedIcon from '@mui/icons-material/ThumbDownOutlined'
import ThumbUpIcon from '@mui/icons-material/ThumbUp'
import ThumbUpOutlinedIcon from '@mui/icons-material/ThumbUpOutlined'
import {
  Box,
  Button,
  CircularProgress,
  IconButton,
  Popover,
  TextField,
  Typography,
  styled
} from '@mui/material'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { addFeedback, getMyFeedback, removeFeedback } from '../../api/rlhf'
import {
  RLHFIssueCategory,
  RLHFReactionType,
  RLHF_ISSUE_CATEGORY_INFO,
  isPositiveReaction
} from '../../types/rlhf'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameTooltip } from '../game'

/**
 * GameMessageFeedback Component
 *
 * Game-themed RLHF feedback UI for assistant messages.
 * Shows thumbs up/down with optional issue categorization popover.
 */

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const FeedbackContainer = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '4px',
  marginTop: '8px',
  paddingTop: '8px',
  borderTop: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.08))',
  opacity: 0,
  transition: 'opacity 0.2s ease-in-out',

  // Parent hover shows feedback (set in GameMessageBubble)
  '.game-message-bubble:hover &': {
    opacity: 1,
  },

  // Always show if user has provided feedback
  '&.has-feedback': {
    opacity: 0.8,
  },
  '&.has-feedback:hover': {
    opacity: 1,
  },
});

const FeedbackButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{
  $variant: 'positive' | 'negative' | 'neutral';
  $isActive: boolean;
}>(({ $variant, $isActive }) => ({
  padding: '4px',
  borderRadius: '6px',
  transition: 'all 0.2s ease-in-out',

  // Base styling
  color: $isActive
    ? $variant === 'positive'
      ? 'var(--game-success, #4caf50)'
      : 'var(--game-error, #ff5252)'
    : 'var(--game-text-muted, #64748b)',

  // Hover states
  '&:hover': {
    color:
      $variant === 'positive'
        ? 'var(--game-success, #4caf50)'
        : $variant === 'negative'
        ? 'var(--game-error, #ff5252)'
        : 'var(--game-primary, #00f0ff)',
    backgroundColor:
      $variant === 'positive'
        ? 'rgba(76, 175, 80, 0.1)'
        : $variant === 'negative'
        ? 'rgba(255, 82, 82, 0.1)'
        : 'rgba(0, 240, 255, 0.1)',
    boxShadow:
      $variant === 'positive'
        ? '0 0 8px rgba(76, 175, 80, 0.3)'
        : $variant === 'negative'
        ? '0 0 8px rgba(255, 82, 82, 0.3)'
        : '0 0 8px var(--game-primary-glow, rgba(0, 240, 255, 0.3))',
  },

  // Active (selected) state glow
  ...($isActive && {
    boxShadow:
      $variant === 'positive'
        ? '0 0 12px rgba(76, 175, 80, 0.4)'
        : '0 0 12px rgba(255, 82, 82, 0.4)',
  }),

  // Icon sizing
  '& svg': {
    fontSize: '1rem',
  },
}));

const FeedbackLabel = styled(Typography, { shouldForwardProp: shouldForwardTransientProp })<{ $variant: 'positive' | 'negative' }>(
  ({ $variant }) => ({
    fontSize: '0.7rem',
    fontWeight: 500,
    fontFamily: 'var(--game-font-body)',
    color:
      $variant === 'positive'
        ? 'var(--game-success, #4caf50)'
        : 'var(--game-error, #ff5252)',
    marginLeft: '2px',
    opacity: 0.9,
  })
);

const PopoverContent = styled(Box)({
  padding: '16px',
  minWidth: '280px',
  maxWidth: '340px',
  backgroundColor: 'var(--game-surface-dark, #0a1929)',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
});

const PopoverTitle = styled(Typography)({
  fontWeight: 600,
  fontSize: '0.9rem',
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
  marginBottom: '4px',
});

const PopoverSubtitle = styled(Typography)({
  fontSize: '0.75rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
  marginBottom: '12px',
});

const CategoryChip = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{
  $isSelected: boolean;
  $severity: 'low' | 'medium' | 'high' | 'critical';
}>(({ $isSelected, $severity }) => {
  const severityColors = {
    low: '#64748b',
    medium: '#f59e0b',
    high: '#f97316',
    critical: '#ef4444',
  };

  const color = severityColors[$severity];

  return {
    display: 'inline-flex',
    alignItems: 'center',
    padding: '4px 10px',
    borderRadius: '12px',
    fontSize: '0.75rem',
    fontWeight: 500,
    fontFamily: 'var(--game-font-body)',
    cursor: 'pointer',
    transition: 'all 0.15s ease-in-out',
    userSelect: 'none',

    backgroundColor: $isSelected ? `${color}20` : 'transparent',
    color: $isSelected ? color : 'var(--game-text-secondary, #a0aec0)',
    border: `1px solid ${$isSelected ? color : 'var(--game-border-subtle, rgba(0, 240, 255, 0.15))'}`,

    '&:hover': {
      backgroundColor: `${color}15`,
      borderColor: color,
      color: color,
    },
  };
});

const CategoriesGrid = styled(Box)({
  display: 'flex',
  flexWrap: 'wrap',
  gap: '6px',
  marginBottom: '12px',
});

const FeedbackTextField = styled(TextField)({
  '& .MuiOutlinedInput-root': {
    fontFamily: 'var(--game-font-body)',
    fontSize: '0.85rem',
    backgroundColor: 'var(--game-surface-medium, rgba(30, 41, 59, 0.5))',

    '& fieldset': {
      borderColor: 'var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
    },
    '&:hover fieldset': {
      borderColor: 'var(--game-primary, #00f0ff)',
    },
    '&.Mui-focused fieldset': {
      borderColor: 'var(--game-primary, #00f0ff)',
    },
  },
  '& .MuiInputBase-input': {
    color: 'var(--game-text-primary, #ffffff)',
  },
  '& .MuiInputBase-input::placeholder': {
    color: 'var(--game-text-muted, #64748b)',
    opacity: 1,
  },
});

const ActionButtons = styled(Box)({
  display: 'flex',
  justifyContent: 'flex-end',
  gap: '8px',
  marginTop: '12px',
});

const SkipButton = styled(Button)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.8rem',
  fontWeight: 500,
  color: 'var(--game-text-secondary, #a0aec0)',
  textTransform: 'none',
  padding: '4px 12px',

  '&:hover': {
    backgroundColor: 'rgba(0, 240, 255, 0.05)',
    color: 'var(--game-text-primary, #ffffff)',
  },
});

const SubmitButton = styled(Button)({
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.8rem',
  fontWeight: 600,
  textTransform: 'none',
  padding: '4px 16px',
  background: 'linear-gradient(135deg, var(--game-primary, #00f0ff) 0%, var(--game-secondary, #7c4dff) 100%)',
  color: 'var(--game-surface-dark, #0a1929)',

  '&:hover': {
    background: 'linear-gradient(135deg, #33f3ff 0%, #9570ff 100%)',
    boxShadow: '0 0 12px var(--game-primary-glow, rgba(0, 240, 255, 0.4))',
  },

  '&:disabled': {
    background: 'var(--game-surface-medium, rgba(30, 41, 59, 0.8))',
    color: 'var(--game-text-muted, #64748b)',
  },
});

// =============================================================================
// TYPES
// =============================================================================

interface GameMessageFeedbackProps {
  /** The message ID to provide feedback on */
  messageId: number;
  /** Whether to show text labels next to icons */
  showLabels?: boolean;
  /** Callback when feedback changes */
  onFeedbackChange?: (type: RLHFReactionType | null) => void;
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameMessageFeedback({
  messageId,
  showLabels = false,
  onFeedbackChange,
}: GameMessageFeedbackProps) {
  const queryClient = useQueryClient();
  const [anchorEl, setAnchorEl] = useState<HTMLButtonElement | null>(null);
  const [selectedCategories, setSelectedCategories] = useState<RLHFIssueCategory[]>([]);
  const [feedbackText, setFeedbackText] = useState('');
  const [pendingReaction, setPendingReaction] = useState<RLHFReactionType | null>(null);

  // Get current user's feedback
  const { data: currentFeedback, isLoading: isLoadingFeedback } = useQuery({
    queryKey: ['rlhf-feedback', messageId],
    queryFn: () => getMyFeedback(messageId),
    staleTime: 30000,
    retry: false, // Don't retry if no feedback exists
  });

  const currentReaction = currentFeedback?.reaction_type || null;
  const isPositive = currentReaction ? isPositiveReaction(currentReaction) : null;
  const hasFeedback = currentReaction !== null;

  // Add feedback mutation with mutation key for useMutationState tracking
  const addFeedbackMutation = useMutation({
    mutationKey: ['rlhf-feedback-add'],
    mutationFn: addFeedback,
    onSuccess: (data) => {
      queryClient.invalidateQueries({ queryKey: ['rlhf-feedback', messageId] });
      onFeedbackChange?.(data.reaction_type || null);
      handleClosePopover();
    },
  });

  // Remove feedback mutation with mutation key for useMutationState tracking
  const removeFeedbackMutation = useMutation({
    mutationKey: ['rlhf-feedback-remove'],
    mutationFn: () => removeFeedback(messageId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['rlhf-feedback', messageId] });
      onFeedbackChange?.(null);
    },
  });

  const isLoading =
    isLoadingFeedback ||
    addFeedbackMutation.isPending ||
    removeFeedbackMutation.isPending;

  const handleThumbsUp = useCallback(() => {
    if (isLoading) return;

    if (currentReaction === 'helpful') {
      // Remove feedback if already helpful
      removeFeedbackMutation.mutate();
    } else {
      // Add helpful feedback
      addFeedbackMutation.mutate({
        message_id: messageId,
        reaction_type: 'helpful',
      });
    }
  }, [currentReaction, messageId, isLoading, addFeedbackMutation, removeFeedbackMutation]);

  const handleThumbsDownClick = useCallback(
    (event: React.MouseEvent<HTMLButtonElement>) => {
      if (isLoading) return;

      if (currentReaction === 'not_helpful') {
        // Remove feedback if already not_helpful
        removeFeedbackMutation.mutate();
      } else {
        // Show popover for issue selection
        setPendingReaction('not_helpful');
        setAnchorEl(event.currentTarget);
      }
    },
    [currentReaction, isLoading, removeFeedbackMutation]
  );

  const handleClosePopover = useCallback(() => {
    setAnchorEl(null);
    setSelectedCategories([]);
    setFeedbackText('');
    setPendingReaction(null);
  }, []);

  const handleCategoryToggle = useCallback((category: RLHFIssueCategory) => {
    setSelectedCategories((prev) =>
      prev.includes(category) ? prev.filter((c) => c !== category) : [...prev, category]
    );
  }, []);

  const handleSubmitNegativeFeedback = useCallback(() => {
    if (!pendingReaction) return;

    addFeedbackMutation.mutate({
      message_id: messageId,
      reaction_type: pendingReaction,
      issue_categories: selectedCategories.length > 0 ? selectedCategories : undefined,
      feedback_text: feedbackText.trim() || undefined,
    });
  }, [messageId, pendingReaction, selectedCategories, feedbackText, addFeedbackMutation]);

  const handleSkipCategories = useCallback(() => {
    if (!pendingReaction) return;

    addFeedbackMutation.mutate({
      message_id: messageId,
      reaction_type: pendingReaction,
    });
  }, [messageId, pendingReaction, addFeedbackMutation]);

  const popoverOpen = Boolean(anchorEl);

  return (
    <FeedbackContainer className={hasFeedback ? 'has-feedback' : ''}>
      {/* Thumbs Up */}
      <GameTooltip title={currentReaction === 'helpful' ? 'Remove feedback' : 'Good response'}>
        <span>
          <FeedbackButton
            $variant={isPositive === true ? 'positive' : 'neutral'}
            $isActive={isPositive === true}
            onClick={handleThumbsUp}
            disabled={isLoading}
            aria-label="Mark as helpful"
          >
            {isLoading && currentReaction !== 'helpful' ? (
              <CircularProgress size={14} color="inherit" />
            ) : isPositive === true ? (
              <ThumbUpIcon />
            ) : (
              <ThumbUpOutlinedIcon />
            )}
          </FeedbackButton>
        </span>
      </GameTooltip>
      {showLabels && isPositive === true && (
        <FeedbackLabel $variant="positive">Helpful</FeedbackLabel>
      )}

      {/* Thumbs Down */}
      <GameTooltip title={currentReaction === 'not_helpful' ? 'Remove feedback' : 'Bad response'}>
        <span>
          <FeedbackButton
            $variant={isPositive === false ? 'negative' : 'neutral'}
            $isActive={isPositive === false}
            onClick={handleThumbsDownClick}
            disabled={isLoading}
            aria-label="Mark as not helpful"
          >
            {isLoading && currentReaction !== 'not_helpful' ? (
              <CircularProgress size={14} color="inherit" />
            ) : isPositive === false ? (
              <ThumbDownIcon />
            ) : (
              <ThumbDownOutlinedIcon />
            )}
          </FeedbackButton>
        </span>
      </GameTooltip>
      {showLabels && isPositive === false && (
        <FeedbackLabel $variant="negative">Not helpful</FeedbackLabel>
      )}

      {/* Issue Selection Popover */}
      <Popover
        open={popoverOpen}
        anchorEl={anchorEl}
        onClose={handleClosePopover}
        anchorOrigin={{
          vertical: 'bottom',
          horizontal: 'center',
        }}
        transformOrigin={{
          vertical: 'top',
          horizontal: 'center',
        }}
        PaperProps={{
          sx: {
            backgroundColor: 'transparent',
            boxShadow: '0 8px 32px rgba(0, 0, 0, 0.5), 0 0 24px var(--game-primary-glow, rgba(0, 240, 255, 0.2))',
            borderRadius: '12px',
            overflow: 'hidden',
          },
        }}
      >
        <PopoverContent>
          <PopoverTitle>What was wrong?</PopoverTitle>
          <PopoverSubtitle>Select all that apply (optional)</PopoverSubtitle>

          {/* Issue Category Chips */}
          <CategoriesGrid>
            {Object.values(RLHF_ISSUE_CATEGORY_INFO).map((category) => (
              <CategoryChip
                key={category.slug}
                $isSelected={selectedCategories.includes(category.slug)}
                $severity={category.severity}
                onClick={() => handleCategoryToggle(category.slug)}
              >
                {category.label}
              </CategoryChip>
            ))}
          </CategoriesGrid>

          {/* Feedback Text */}
          <FeedbackTextField
            multiline
            rows={2}
            fullWidth
            size="small"
            placeholder="Additional feedback (optional)"
            value={feedbackText}
            onChange={(e) => setFeedbackText(e.target.value)}
            inputProps={{ maxLength: 500 }}
          />

          {/* Action Buttons */}
          <ActionButtons>
            <SkipButton onClick={handleSkipCategories} disabled={isLoading}>
              Skip
            </SkipButton>
            <SubmitButton onClick={handleSubmitNegativeFeedback} disabled={isLoading}>
              {isLoading ? <CircularProgress size={16} sx={{ color: 'inherit' }} /> : 'Submit'}
            </SubmitButton>
          </ActionButtons>
        </PopoverContent>
      </Popover>
    </FeedbackContainer>
  );
}

export default GameMessageFeedback;
