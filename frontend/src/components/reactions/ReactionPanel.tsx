import React, { useCallback, useRef, useState } from 'react'
import AddReactionOutlinedIcon from '@mui/icons-material/AddReactionOutlined'
import { Box, IconButton, styled } from '@mui/material'
import { GameTooltip } from '../game'
import { AnimatePresence, motion } from 'framer-motion'
import ReactionDisplay from './ReactionDisplay'
import ReactionPicker from './ReactionPicker'
import type { ReactionPanelProps } from './types'
import { useReactions } from './useReactions'
import { useReactionTypes } from './useReactionTypes'
import { shouldForwardTransientProp } from '../../utils/styled'
/**
 * ReactionPanel Component
 *
 * Full-featured reaction component that combines:
 * - ReactionDisplay for showing current reactions
 * - ReactionPicker for adding new reactions
 * - useReactions hook for state management
 *
 * This is the primary component for adding reactions to any entity.
 */

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const PanelContainer = styled(Box, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $compact: boolean }>(({ $compact }) => ({
  display: 'flex',
  flexDirection: 'row',
  alignItems: 'center',
  gap: $compact ? '8px' : '12px',
  flexWrap: 'wrap',
}));

const AddButton = styled(motion.button, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => {
  const sizeConfig = {
    sm: { size: 28, iconSize: 16, padding: 4 },
    md: { size: 36, iconSize: 20, padding: 6 },
    lg: { size: 44, iconSize: 24, padding: 8 },
  };
  const config = sizeConfig[$size];

  return {
    display: 'inline-flex',
    alignItems: 'center',
    justifyContent: 'center',
    width: config.size,
    height: config.size,
    padding: config.padding,
    border: '1px dashed var(--game-border-subtle, rgba(255, 255, 255, 0.15))',
    borderRadius: '12px',
    backgroundColor: 'transparent',
    color: 'var(--game-text-muted, #6b7280)',
    cursor: 'pointer',
    transition: 'all 0.2s ease',
    fontFamily: 'inherit',

    '& svg': {
      fontSize: config.iconSize,
    },

    '&:hover:not(:disabled)': {
      borderColor: 'var(--game-primary, #00f0ff)',
      borderStyle: 'solid',
      color: 'var(--game-primary, #00f0ff)',
      backgroundColor: 'rgba(0, 240, 255, 0.08)',
      boxShadow: '0 0 12px 2px rgba(0, 240, 255, 0.15)',
    },

    '&:active:not(:disabled)': {
      transform: 'scale(0.95)',
    },

    '&:disabled': {
      opacity: 0.4,
      cursor: 'not-allowed',
    },
  };
});

// =============================================================================
// COMPONENT
// =============================================================================

const ReactionPanel: React.FC<ReactionPanelProps> = ({
  subjectType,
  subjectId,
  initialCounts = {},
  initialUserReaction = null,
  mode = 'react',
  compact = false,
  showPickerTrigger = true,
  onReactionChange,
  reactionTypes: propReactionTypes,
  disabled = false,
  size = 'md',
}) => {
  const [pickerOpen, setPickerOpen] = useState(false);
  const addButtonRef = useRef<HTMLButtonElement>(null);

  // Fetch reaction types if not provided
  const { reactionTypes: fetchedTypes, isLoading: typesLoading } = useReactionTypes({
    skipFetch: !!propReactionTypes,
  });
  const reactionTypes = propReactionTypes || fetchedTypes;

  // Use reactions hook for state management
  const {
    counts,
    userReaction,
    toggle,
    react,
    unreact,
    isLoading: reactionLoading,
  } = useReactions({
    subjectType,
    subjectId,
    initialCounts,
    initialUserReaction,
    onSuccess: (reaction, newCounts) => {
      onReactionChange?.(newCounts, reaction);
    },
  });

  const isLoading = typesLoading || reactionLoading;

  const handleReactionClick = useCallback(async (reactionType: string) => {
    await toggle(reactionType);
  }, [toggle]);

  const handleReactionRemove = useCallback(async () => {
    await unreact();
  }, [unreact]);

  const handlePickerSelect = useCallback(async (reactionType: string) => {
    if (userReaction === reactionType) {
      await unreact();
    } else {
      await react(reactionType);
    }
  }, [userReaction, react, unreact]);

  const handlePickerRemove = useCallback(async () => {
    await unreact();
  }, [unreact]);

  const openPicker = useCallback(() => {
    if (!disabled && mode === 'react') {
      setPickerOpen(true);
    }
  }, [disabled, mode]);

  const closePicker = useCallback(() => {
    setPickerOpen(false);
  }, []);

  const totalReactions = Object.values(counts).reduce((sum, count) => sum + count, 0);
  const hasReactions = totalReactions > 0;
  const canInteract = mode === 'react' && !disabled;

  return (
    <PanelContainer $compact={compact}>
      {/* Reaction display */}
      <ReactionDisplay
        reactionCounts={counts}
        userReaction={userReaction}
        reactionTypes={reactionTypes}
        mode={mode}
        compact={compact}
        onReactionClick={handleReactionClick}
        onReactionRemove={handleReactionRemove}
        loading={isLoading}
        disabled={disabled}
        showEmptyPrompt={!showPickerTrigger}
        emptyPromptText={canInteract ? 'Add reaction' : ''}
      />

      {/* Add reaction button */}
      {showPickerTrigger && canInteract && (
        <GameTooltip title="Add reaction" arrow placement="top">
          <AddButton
            ref={addButtonRef}
            $size={size}
            onClick={openPicker}
            disabled={disabled || isLoading}
            whileHover={{ scale: 1.05 }}
            whileTap={{ scale: 0.95 }}
            aria-label="Add reaction"
            aria-expanded={pickerOpen}
            aria-haspopup="menu"
          >
            <AddReactionOutlinedIcon />
          </AddButton>
        </GameTooltip>
      )}

      {/* Reaction picker popover */}
      <ReactionPicker
        open={pickerOpen}
        onClose={closePicker}
        anchorEl={addButtonRef.current}
        currentReaction={userReaction}
        reactionTypes={reactionTypes}
        onSelect={handlePickerSelect}
        onRemove={handlePickerRemove}
        loading={isLoading}
        disabled={disabled}
        size={size}
        placement="top"
      />
    </PanelContainer>
  );
};

export default ReactionPanel;
