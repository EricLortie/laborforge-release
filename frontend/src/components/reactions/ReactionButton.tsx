import React, { useCallback, useRef, useState } from 'react'
import {
  Box,
  Typography,
  keyframes,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { ReactionButtonProps } from './types'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameTooltip } from '../game'
/**
 * ReactionButton Component
 *
 * Individual reaction button with celebration animations and game styling.
 * Features:
 * - Particle burst animation on click
 * - Scale/glow effects
 * - Active state highlighting
 * - Configurable sizes
 */

// =============================================================================
// ANIMATIONS
// =============================================================================

const pulseGlow = keyframes`
  0%, 100% {
    box-shadow: 0 0 0 0 var(--reaction-glow-color, rgba(0, 240, 255, 0.4));
  }
  50% {
    box-shadow: 0 0 12px 4px var(--reaction-glow-color, rgba(0, 240, 255, 0.4));
  }
`;

const celebrateBurst = keyframes`
  0% {
    transform: scale(0);
    opacity: 1;
  }
  50% {
    transform: scale(1.5);
    opacity: 0.8;
  }
  100% {
    transform: scale(2);
    opacity: 0;
  }
`;

const floatUp = keyframes`
  0% {
    transform: translateY(0) scale(1);
    opacity: 1;
  }
  100% {
    transform: translateY(-40px) scale(0.5);
    opacity: 0;
  }
`;

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

interface StyledButtonProps {
  $isActive: boolean;
  $size: 'sm' | 'md' | 'lg';
  $variant: 'default' | 'minimal' | 'outlined';
  $glowColor: string;
}

const sizeConfig = {
  sm: {
    padding: '4px 8px',
    fontSize: '1rem',
    countSize: '0.65rem',
    minWidth: '32px',
    gap: '2px',
  },
  md: {
    padding: '6px 12px',
    fontSize: '1.25rem',
    countSize: '0.75rem',
    minWidth: '44px',
    gap: '4px',
  },
  lg: {
    padding: '8px 16px',
    fontSize: '1.5rem',
    countSize: '0.875rem',
    minWidth: '56px',
    gap: '6px',
  },
};

const StyledButton = styled(motion.button, {
  shouldForwardProp: shouldForwardTransientProp,
})<StyledButtonProps>(({
  $isActive,
  $size,
  $variant,
  $glowColor,
}) => {
  const config = sizeConfig[$size];

  return {
    position: 'relative',
    display: 'inline-flex',
    flexDirection: 'column',
    alignItems: 'center',
    justifyContent: 'center',
    gap: config.gap,
    padding: config.padding,
    minWidth: config.minWidth,
    border: 'none',
    borderRadius: '12px',
    cursor: 'pointer',
    fontFamily: 'var(--game-font-body, inherit)',
    transition: 'all 0.2s ease',
    '--reaction-glow-color': $glowColor,

    // Variant-specific styles
    ...($variant === 'default' && {
      backgroundColor: $isActive
        ? 'var(--game-primary, #00f0ff)'
        : 'rgba(255, 255, 255, 0.05)',
      color: $isActive
        ? 'var(--game-surface-dark, #0a0f14)'
        : 'var(--game-text-secondary, #a0aab4)',
      boxShadow: $isActive
        ? `0 0 16px 2px ${$glowColor}40, inset 0 1px 0 rgba(255,255,255,0.1)`
        : 'inset 0 1px 0 rgba(255,255,255,0.05)',
    }),

    ...($variant === 'outlined' && {
      backgroundColor: $isActive
        ? `${$glowColor}15`
        : 'transparent',
      color: $isActive
        ? $glowColor
        : 'var(--game-text-secondary, #a0aab4)',
      border: `1px solid ${$isActive ? $glowColor : 'var(--game-border-subtle, #2a3540)'}`,
    }),

    ...($variant === 'minimal' && {
      backgroundColor: 'transparent',
      color: $isActive
        ? $glowColor
        : 'var(--game-text-muted, #6b7280)',
      padding: '4px',
    }),

    '&:hover:not(:disabled)': {
      backgroundColor: $isActive
        ? 'var(--game-primary, #00f0ff)'
        : 'rgba(0, 240, 255, 0.1)',
      transform: 'scale(1.08)',
      boxShadow: $isActive
        ? `0 0 20px 4px ${$glowColor}50`
        : `0 0 12px 2px ${$glowColor}20`,
    },

    '&:active:not(:disabled)': {
      transform: 'scale(0.95)',
    },

    '&:disabled': {
      opacity: 0.5,
      cursor: 'not-allowed',
    },

    // Active pulse animation
    ...($isActive && {
      animation: `${pulseGlow} 2s ease-in-out infinite`,
    }),
  };
});

const EmojiSpan = styled('span', {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => ({
  fontSize: sizeConfig[$size].fontSize,
  lineHeight: 1,
  display: 'block',
}));

const CountBadge = styled(Typography, {
  shouldForwardProp: shouldForwardTransientProp,
})<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => ({
  fontSize: sizeConfig[$size].countSize,
  fontWeight: 600,
  lineHeight: 1,
  fontFamily: 'var(--game-font-body, inherit)',
  fontVariantNumeric: 'tabular-nums',
}));

const CelebrationBurst = styled(Box)(({}) => ({
  position: 'absolute',
  top: '50%',
  left: '50%',
  width: '40px',
  height: '40px',
  borderRadius: '50%',
  background: 'radial-gradient(circle, var(--reaction-glow-color) 0%, transparent 70%)',
  transform: 'translate(-50%, -50%)',
  pointerEvents: 'none',
  animation: `${celebrateBurst} 0.5s ease-out forwards`,
}));

const FloatingEmoji = styled(motion.span)(({}) => ({
  position: 'absolute',
  fontSize: '1rem',
  pointerEvents: 'none',
  zIndex: 10,
}));

// =============================================================================
// COMPONENT
// =============================================================================

const ReactionButton: React.FC<ReactionButtonProps> = ({
  reaction,
  count,
  isActive = false,
  onClick,
  celebrateOnClick = true,
  size = 'md',
  disabled = false,
  showCount = true,
  showTooltip = true,
  variant = 'default',
}) => {
  const [showCelebration, setShowCelebration] = useState(false);
  const [floatingEmojis, setFloatingEmojis] = useState<{ id: number; x: number; y: number }[]>([]);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const emojiIdCounter = useRef(0);

  // Get glow color based on category
  const getGlowColor = useCallback(() => {
    switch (reaction.category) {
      case 'positive':
        return '#4ade80'; // Green
      case 'curious':
        return '#fbbf24'; // Amber
      case 'insightful':
        return '#3b82f6'; // Blue
      case 'social':
        return '#a855f7'; // Purple
      default:
        return '#00f0ff'; // Cyan (default game primary)
    }
  }, [reaction.category]);

  const handleClick = useCallback(() => {
    if (disabled) return;

    onClick();

    // Trigger celebration effect for new reactions
    if (celebrateOnClick && !isActive) {
      setShowCelebration(true);
      setTimeout(() => setShowCelebration(false), 500);

      // Add floating emojis
      const newEmojis = Array.from({ length: 3 }, () => ({
        id: emojiIdCounter.current++,
        x: Math.random() * 40 - 20,
        y: 0,
      }));
      setFloatingEmojis((prev) => [...prev, ...newEmojis]);

      // Clean up floating emojis after animation
      setTimeout(() => {
        setFloatingEmojis((prev) =>
          prev.filter((e) => !newEmojis.find((n) => n.id === e.id))
        );
      }, 800);
    }
  }, [onClick, disabled, celebrateOnClick, isActive]);

  const glowColor = getGlowColor();

  const buttonContent = (
    <StyledButton
      ref={buttonRef}
      $isActive={isActive}
      $size={size}
      $variant={variant}
      $glowColor={glowColor}
      onClick={handleClick}
      disabled={disabled}
      whileHover={{ scale: disabled ? 1 : 1.08 }}
      whileTap={{ scale: disabled ? 1 : 0.95 }}
      initial={false}
      aria-pressed={isActive}
      aria-label={`${reaction.label} reaction${count > 0 ? `, ${count} ${count === 1 ? 'reaction' : 'reactions'}` : ''}`}
    >
      {/* Celebration burst */}
      {showCelebration && <CelebrationBurst sx={{ '--reaction-glow-color': glowColor }} />}

      {/* Floating emojis */}
      <AnimatePresence>
        {floatingEmojis.map((emoji) => (
          <FloatingEmoji
            key={emoji.id}
            initial={{ x: emoji.x, y: 0, opacity: 1, scale: 1 }}
            animate={{ y: -40, opacity: 0, scale: 0.5 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.6, ease: 'easeOut' }}
          >
            {reaction.icon}
          </FloatingEmoji>
        ))}
      </AnimatePresence>

      {/* Emoji icon */}
      <EmojiSpan $size={size}>{reaction.icon}</EmojiSpan>

      {/* Count */}
      {showCount && count > 0 && (
        <CountBadge $size={size} component="span">
          {count > 999 ? `${Math.floor(count / 1000)}k` : count}
        </CountBadge>
      )}
    </StyledButton>
  );

  if (showTooltip) {
    return (
      <GameTooltip
        title={reaction.label}
        arrow
        placement="top"
        enterDelay={400}
        leaveDelay={0}
      >
        {buttonContent}
      </GameTooltip>
    );
  }

  return buttonContent;
};

export default ReactionButton;
