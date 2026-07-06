import React, { useCallback, useEffect, useRef } from 'react'
import {
  Box,
  CircularProgress,
  ClickAwayListener,
  Popper,
  Typography,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import ReactionButton from './ReactionButton'
import type { ReactionPickerProps } from './types'
import { useReactionTypes } from './useReactionTypes'
/**
 * ReactionPicker Component
 *
 * A floating picker panel for selecting reactions.
 * Features:
 * - Game-themed glassmorphism styling
 * - Animated entrance/exit
 * - Keyboard navigation
 * - Category grouping (optional)
 */



// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const PickerContainer = styled(motion.div)(({}) => ({
  background: 'rgba(15, 20, 30, 0.95)',
  backdropFilter: 'blur(16px)',
  WebkitBackdropFilter: 'blur(16px)',
  borderRadius: '16px',
  border: '1px solid var(--game-border-subtle, rgba(255, 255, 255, 0.1))',
  boxShadow: `
    0 8px 32px rgba(0, 0, 0, 0.5),
    0 0 0 1px rgba(0, 240, 255, 0.1),
    inset 0 1px 0 rgba(255, 255, 255, 0.05)
  `,
  padding: '12px',
  overflow: 'hidden',
  zIndex: 1400,
}));

const PickerHeader = styled(Box)(({}) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  marginBottom: '8px',
  paddingBottom: '8px',
  borderBottom: '1px solid var(--game-border-subtle, rgba(255, 255, 255, 0.08))',
}));

const PickerGrid = styled(Box)(({}) => ({
  display: 'flex',
  flexWrap: 'wrap',
  gap: '8px',
  justifyContent: 'center',
  maxWidth: '280px',
}));

const LoadingContainer = styled(Box)(({}) => ({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '24px',
  minWidth: '120px',
}));

// Animation variants
const containerVariants = {
  hidden: {
    opacity: 0,
    scale: 0.8,
    y: 10,
  },
  visible: {
    opacity: 1,
    scale: 1,
    y: 0,
    transition: {
      type: 'spring',
      stiffness: 400,
      damping: 25,
      staggerChildren: 0.03,
    },
  },
  exit: {
    opacity: 0,
    scale: 0.9,
    y: 5,
    transition: {
      duration: 0.15,
    },
  },
};

const itemVariants = {
  hidden: { opacity: 0, scale: 0.5 },
  visible: { opacity: 1, scale: 1 },
};

// =============================================================================
// COMPONENT
// =============================================================================

const ReactionPicker: React.FC<ReactionPickerProps> = ({
  currentReaction,
  reactionTypes: propReactionTypes,
  onSelect,
  onRemove,
  open,
  onClose,
  anchorEl,
  placement = 'top',
  loading = false,
  disabled = false,
  size = 'md',
  showLabels = false,
}) => {
  const pickerRef = useRef<HTMLDivElement>(null);
  const { reactionTypes: fetchedTypes, isLoading: typesLoading } = useReactionTypes({
    skipFetch: !!propReactionTypes,
  });

  const reactionTypes = propReactionTypes || fetchedTypes;
  const isLoading = loading || typesLoading;

  // Handle keyboard navigation
  useEffect(() => {
    if (!open) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
        return;
      }

      // Number keys 1-9 to select reactions
      const num = parseInt(e.key);
      if (num >= 1 && num <= reactionTypes.length) {
        const reaction = reactionTypes[num - 1];
        handleSelect(reaction.slug);
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [open, reactionTypes, onClose]);

  const handleSelect = useCallback((reactionType: string) => {
    if (disabled) return;

    if (currentReaction === reactionType && onRemove) {
      onRemove();
    } else {
      onSelect(reactionType);
    }
    onClose();
  }, [currentReaction, onSelect, onRemove, onClose, disabled]);

  const handleClickAway = useCallback((event: MouseEvent | TouchEvent) => {
    // Don't close if clicking on the anchor element
    if (anchorEl && anchorEl.contains(event.target as Node)) {
      return;
    }
    onClose();
  }, [anchorEl, onClose]);

  // Determine popper placement
  const popperPlacement = {
    top: 'top' as const,
    bottom: 'bottom' as const,
    left: 'left' as const,
    right: 'right' as const,
  }[placement];

  return (
    <Popper
      open={open}
      anchorEl={anchorEl}
      placement={popperPlacement}
      modifiers={[
        {
          name: 'offset',
          options: {
            offset: [0, 8],
          },
        },
        {
          name: 'preventOverflow',
          options: {
            padding: 16,
          },
        },
      ]}
      style={{ zIndex: 1400 }}
    >
      <AnimatePresence>
        {open && (
          <ClickAwayListener onClickAway={handleClickAway}>
            <PickerContainer
              ref={pickerRef}
              variants={containerVariants}
              initial="hidden"
              animate="visible"
              exit="exit"
              role="menu"
              aria-label="Reaction picker"
            >
              {/* Header */}
              <PickerHeader>
                <Typography
                  variant="caption"
                  sx={{
                    color: 'var(--game-text-muted, #6b7280)',
                    fontFamily: 'var(--game-font-body)',
                    textTransform: 'uppercase',
                    letterSpacing: '0.05em',
                    fontSize: '0.65rem',
                  }}
                >
                  React
                </Typography>
                {currentReaction && (
                  <Typography
                    variant="caption"
                    sx={{
                      color: 'var(--game-primary, #00f0ff)',
                      fontFamily: 'var(--game-font-body)',
                      fontSize: '0.65rem',
                      cursor: 'pointer',
                      '&:hover': { textDecoration: 'underline' },
                    }}
                    onClick={() => {
                      onRemove?.();
                      onClose();
                    }}
                  >
                    Remove
                  </Typography>
                )}
              </PickerHeader>

              {/* Loading state */}
              {isLoading ? (
                <LoadingContainer>
                  <CircularProgress
                    size={24}
                    sx={{ color: 'var(--game-primary, #00f0ff)' }}
                  />
                </LoadingContainer>
              ) : (
                /* Reaction grid */
                <PickerGrid>
                  {reactionTypes.map((reaction, index) => (
                    <motion.div
                      key={reaction.slug}
                      variants={itemVariants}
                      role="menuitem"
                    >
                      <ReactionButton
                        reaction={reaction}
                        count={0}
                        isActive={currentReaction === reaction.slug}
                        onClick={() => handleSelect(reaction.slug)}
                        size={size}
                        disabled={disabled}
                        showCount={false}
                        showTooltip={!showLabels}
                        variant="outlined"
                        celebrateOnClick={currentReaction !== reaction.slug}
                      />
                      {showLabels && (
                        <Typography
                          variant="caption"
                          sx={{
                            display: 'block',
                            textAlign: 'center',
                            color: 'var(--game-text-muted)',
                            fontSize: '0.6rem',
                            mt: 0.5,
                          }}
                        >
                          {reaction.label}
                        </Typography>
                      )}
                    </motion.div>
                  ))}
                </PickerGrid>
              )}

              {/* Keyboard hint */}
              <Typography
                variant="caption"
                sx={{
                  display: 'block',
                  textAlign: 'center',
                  color: 'var(--game-text-muted, #6b7280)',
                  fontFamily: 'var(--game-font-body)',
                  fontSize: '0.55rem',
                  mt: 1,
                  opacity: 0.6,
                }}
              >
                Press 1-{reactionTypes.length} to select • Esc to close
              </Typography>
            </PickerContainer>
          </ClickAwayListener>
        )}
      </AnimatePresence>
    </Popper>
  );
};

export default ReactionPicker;
