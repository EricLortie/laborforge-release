import React, { useCallback, useState } from 'react'
import ThumbDownIcon from '@mui/icons-material/ThumbDown'
import ThumbDownOutlinedIcon from '@mui/icons-material/ThumbDownOutlined'
import ThumbUpIcon from '@mui/icons-material/ThumbUp'
import ThumbUpOutlinedIcon from '@mui/icons-material/ThumbUpOutlined'
import {
  Box,
  Button,
  Checkbox,
  CircularProgress,
  FormControlLabel,
  IconButton,
  Popover,
  Stack,
  TextField,
  Typography
} from '@mui/material'
import { GameChip, GameTooltip } from '../game'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { addFeedback, getMyFeedback, removeFeedback } from '../../api/rlhf'
import {
  RLHFIssueCategory,
  RLHFReactionType,
  RLHF_ISSUE_CATEGORY_INFO,
  isPositiveReaction
} from '../../types/rlhf'
/**
 * MessageFeedback Component
 *
 * RLHF-style feedback UI for assistant messages.
 * Shows thumbs up/down buttons with optional issue categorization.
 */

interface MessageFeedbackProps {
  /** The message ID to provide feedback on */
  messageId: number;
  /** Whether to show labels next to icons */
  showLabels?: boolean;
  /** Size of the icons */
  size?: 'small' | 'medium';
  /** Callback when feedback changes */
  onFeedbackChange?: (type: RLHFReactionType | null) => void;
}

/**
 * MessageFeedback - RLHF feedback buttons for assistant messages.
 *
 * Shows thumbs up/down buttons. On thumbs down, shows a popover for
 * selecting issue categories and optional feedback text.
 */
export function MessageFeedback({
  messageId,
  showLabels = false,
  size = 'small',
  onFeedbackChange,
}: MessageFeedbackProps) {
  const queryClient = useQueryClient();
  const [anchorEl, setAnchorEl] = useState<HTMLButtonElement | null>(null);
  const [selectedCategories, setSelectedCategories] = useState<RLHFIssueCategory[]>([]);
  const [feedbackText, setFeedbackText] = useState('');
  const [pendingReaction, setPendingReaction] = useState<RLHFReactionType | null>(null);

  // Get current user's feedback
  const { data: currentFeedback, isLoading: isLoadingFeedback } = useQuery({
    queryKey: ['rlhf-feedback', messageId],
    queryFn: () => getMyFeedback(messageId),
    staleTime: 30000, // Cache for 30 seconds
  });

  const currentReaction = currentFeedback?.reaction_type || null;
  const isPositive = currentReaction ? isPositiveReaction(currentReaction) : null;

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
      prev.includes(category)
        ? prev.filter((c) => c !== category)
        : [...prev, category]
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
  }, [
    messageId,
    pendingReaction,
    selectedCategories,
    feedbackText,
    addFeedbackMutation,
  ]);

  const handleSkipCategories = useCallback(() => {
    if (!pendingReaction) return;

    addFeedbackMutation.mutate({
      message_id: messageId,
      reaction_type: pendingReaction,
    });
  }, [messageId, pendingReaction, addFeedbackMutation]);

  const popoverOpen = Boolean(anchorEl);

  return (
    <Box
      sx={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 0.5,
        opacity: 0.7,
        transition: 'opacity 0.2s',
        '&:hover': { opacity: 1 },
      }}
    >
      {/* Thumbs Up */}
      <GameTooltip title={currentReaction === 'helpful' ? 'Remove feedback' : 'Helpful'}>
        <IconButton
          size={size}
          onClick={handleThumbsUp}
          disabled={isLoading}
          sx={{
            color: isPositive === true ? 'success.main' : 'action.active',
            '&:hover': { color: 'success.main' },
          }}
          aria-label="Mark as helpful"
        >
          {isLoading && currentReaction !== 'helpful' ? (
            <CircularProgress size={size === 'small' ? 16 : 20} color="inherit" />
          ) : isPositive === true ? (
            <ThumbUpIcon fontSize={size} />
          ) : (
            <ThumbUpOutlinedIcon fontSize={size} />
          )}
        </IconButton>
      </GameTooltip>
      {showLabels && (
        <Typography
          variant="caption"
          sx={{ color: isPositive === true ? 'success.main' : 'text.secondary', mr: 1 }}
        >
          Helpful
        </Typography>
      )}

      {/* Thumbs Down */}
      <GameTooltip
        title={currentReaction === 'not_helpful' ? 'Remove feedback' : 'Not helpful'}
      >
        <IconButton
          size={size}
          onClick={handleThumbsDownClick}
          disabled={isLoading}
          sx={{
            color: isPositive === false ? 'error.main' : 'action.active',
            '&:hover': { color: 'error.main' },
          }}
          aria-label="Mark as not helpful"
        >
          {isLoading && currentReaction !== 'not_helpful' ? (
            <CircularProgress size={size === 'small' ? 16 : 20} color="inherit" />
          ) : isPositive === false ? (
            <ThumbDownIcon fontSize={size} />
          ) : (
            <ThumbDownOutlinedIcon fontSize={size} />
          )}
        </IconButton>
      </GameTooltip>
      {showLabels && (
        <Typography
          variant="caption"
          sx={{ color: isPositive === false ? 'error.main' : 'text.secondary' }}
        >
          Not helpful
        </Typography>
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
            p: 2,
            minWidth: 280,
            maxWidth: 360,
          },
        }}
      >
        <Typography variant="subtitle2" gutterBottom>
          What was wrong with this response?
        </Typography>
        <Typography variant="caption" color="text.secondary" sx={{ mb: 2, display: 'block' }}>
          Select all that apply (optional)
        </Typography>

        {/* Issue Category Chips */}
        <Stack direction="row" flexWrap="wrap" gap={0.5} sx={{ mb: 2 }}>
          {Object.values(RLHF_ISSUE_CATEGORY_INFO).map((category) => (
            <GameChip
              key={category.slug}
              label={category.label}
              size="small"
              variant={selectedCategories.includes(category.slug) ? 'filled' : 'outlined'}
              onClick={() => handleCategoryToggle(category.slug)}
              color={
                category.severity === 'critical'
                  ? 'error'
                  : category.severity === 'high'
                  ? 'warning'
                  : 'default'
              }
              sx={{
                cursor: 'pointer',
                '&:hover': { opacity: 0.8 },
              }}
            />
          ))}
        </Stack>

        {/* Feedback Text */}
        <TextField
          multiline
          rows={2}
          fullWidth
          size="small"
          placeholder="Additional feedback (optional)"
          value={feedbackText}
          onChange={(e) => setFeedbackText(e.target.value)}
          inputProps={{ maxLength: 500 }}
          sx={{ mb: 2 }}
        />

        {/* Action Buttons */}
        <Box sx={{ display: 'flex', justifyContent: 'flex-end', gap: 1 }}>
          <Button size="small" onClick={handleSkipCategories} disabled={isLoading}>
            Skip
          </Button>
          <Button
            size="small"
            variant="contained"
            onClick={handleSubmitNegativeFeedback}
            disabled={isLoading}
          >
            {isLoading ? <CircularProgress size={16} /> : 'Submit'}
          </Button>
        </Box>
      </Popover>
    </Box>
  );
}

export default MessageFeedback;
