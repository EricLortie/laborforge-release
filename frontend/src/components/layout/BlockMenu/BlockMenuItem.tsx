import React, { memo, useCallback, useRef, useState } from 'react'
import {
  Box,
  Button,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { emitNavigationIntent, navigateWithIntent } from '../../../utils/navigationLoading'
import { GameTooltip } from '../../game'
/**
 * BlockMenuItem Component
 * 
 * Individual menu item button with icon-over-text layout
 * Production-ready with debouncing, ARIA, agent selectors, and touch feedback
 */

export interface BlockMenuItemProps {
  /**
   * Unique key for this item (used for data attributes)
   */
  itemKey: string;
  
  /**
   * Display label
   */
  label: string;
  
  /**
   * Optional description text (shown below label in smaller font)
   */
  description?: string;
  
  /**
   * Icon element
   */
  icon: React.ReactNode;
  
  /**
   * Navigation path
   */
  path?: string;
  
  /**
   * Click handler (alternative to path)
   */
  onClick?: (event: React.MouseEvent) => void;
  
  /**
   * Whether this item is currently active
   */
  active?: boolean;
  
  /**
   * Whether this item is disabled
   */
  disabled?: boolean;
  
  /**
   * Tooltip text (optional, defaults to label)
   */
  tooltip?: string;
  
  /**
   * Badge count (optional)
   */
  badge?: number;
  
  /**
   * Coming soon indicator
   */
  comingSoon?: boolean;
  
  /**
   * Item color accent (optional)
   */
  color?: string;
  
  /**
   * Size variant
   */
  size?: 'normal' | 'large'; // large for VR/10-foot mode
}

/**
 * Debounce utility to prevent double-clicks
 */
function useDebouncedCallback<T extends (...args: any[]) => any>(
  callback: T,
  delay: number
): (...args: Parameters<T>) => void {
  const timeoutRef = useRef<NodeJS.Timeout>();
  const lockRef = useRef(false);

  return useCallback((...args: Parameters<T>) => {
    // If locked, ignore click
    if (lockRef.current) {
      console.debug('[BlockMenuItem] Click ignored (debounced)');
      return;
    }

    // Lock immediately
    lockRef.current = true;

    // Execute callback
    callback(...args);

    // Clear any existing timeout
    if (timeoutRef.current) {
      clearTimeout(timeoutRef.current);
    }

    // Unlock after delay
    timeoutRef.current = setTimeout(() => {
      lockRef.current = false;
    }, delay);
  }, [callback, delay]);
}

/**
 * Haptic feedback for mobile (fallback gracefully)
 */
function triggerHaptic() {
  try {
    if ('vibrate' in navigator) {
      navigator.vibrate(10); // 10ms subtle tap
    }
  } catch (e) {
    // Silently fail - haptic is optional
  }
}

/**
 * BlockMenuItem - Individual menu item button
 * 
 * Features:
 * - Icon-over-text vertical layout
 * - Debounced clicks (200ms) to prevent double-submit
 * - Stable data-lf-item selector for agents
 * - ARIA label and role
 * - Press state animation (scale 0.98)
 * - Haptic feedback on mobile
 * - VR/Large UI mode support
 * - Tooltip on truncated labels
 * 
 * @example
 * ```tsx
 * <BlockMenuItem
 *   itemKey="dashboard"
 *   label="Dashboard"
 *   icon={<DashboardIcon />}
 *   path="/dashboard"
 *   active={true}
 * />
 * ```
 */
export const BlockMenuItem = memo<BlockMenuItemProps>(({
  itemKey,
  label,
  description,
  icon,
  path,
  onClick,
  active = false,
  disabled = false,
  tooltip,
  badge,
  comingSoon = false,
  color,
  size = 'normal',
}) => {
  const theme = useTheme();
  const navigate = useNavigate();
  const [isPressed, setIsPressed] = useState(false);
  
  // Detect large UI mode (VR, 10-foot, kiosk)
  const isLargeUI = useMediaQuery(theme.breakpoints.up('xl')); // ≥1536px
  const shouldUseLargeMode = size === 'large' || isLargeUI;

  // Debounced click handler (200ms)
  const handleClick = useDebouncedCallback((event: React.MouseEvent) => {
    if (disabled || comingSoon) return;

    // Trigger haptic feedback
    triggerHaptic();

    // Execute custom onClick or navigate
    if (onClick) {
      emitNavigationIntent()
      onClick(event);
    } else if (path) {
      navigateWithIntent(navigate, path);
    }
  }, 200);

  // Button dimensions based on mode and description presence
  const hasDescription = Boolean(description);
  const buttonHeight = hasDescription 
    ? (shouldUseLargeMode ? 100 : 80) // Shorter for horizontal layout with description
    : (shouldUseLargeMode ? 120 : 100); // Original height for icon-over-text
  const iconSize = shouldUseLargeMode ? 36 : 32; // Bigger icons: 32px normal, 36px for VR
  const fontSize = shouldUseLargeMode ? '1rem' : '0.875rem'; // Bigger text: 0.875rem normal, 1rem for VR
  const descriptionFontSize = shouldUseLargeMode ? '0.8rem' : '0.7rem'; // Description slightly smaller

  const buttonContent = (
    <Button
      fullWidth
      variant="outlined"
      disabled={disabled || comingSoon}
      data-lf-item={itemKey}
      aria-label={tooltip || label}
      aria-current={active ? 'page' : undefined}
      onClick={handleClick}
      onMouseDown={() => setIsPressed(true)}
      onMouseUp={() => setIsPressed(false)}
      onMouseLeave={() => setIsPressed(false)}
      onTouchStart={() => setIsPressed(true)}
      onTouchEnd={() => setIsPressed(false)}
      sx={{
        height: buttonHeight,
        minWidth: 44, // iOS/Android minimum touch target
        minHeight: 44,
        p: hasDescription ? 2 : 1,
        m: 0, // NO MARGIN - only padding
        borderRadius: 1,
        flexDirection: hasDescription ? 'row' : 'column', // Horizontal for description, vertical otherwise
        gap: hasDescription ? 2 : 0.5,
        justifyContent: hasDescription ? 'flex-start' : 'center',
        alignItems: hasDescription ? 'center' : 'center',
        position: 'relative',
        // Game UI base styling
        bgcolor: 'transparent',
        borderColor: 'var(--game-border-subtle, rgba(0, 240, 255, 0.2))',
        color: 'var(--game-text-primary, inherit)',
        fontFamily: 'var(--game-font-body, inherit)',
        transition: 'all 0.2s ease',
        // Active state styling - game UI cyan glow
        ...(active && {
          bgcolor: 'rgba(0, 240, 255, 0.1)',
          color: 'var(--game-primary, #00F0FF)',
          borderColor: 'var(--game-primary, #00F0FF)',
          borderWidth: 2,
          borderLeftWidth: 4, // Thicker left border as indicator
          boxShadow: '0 0 10px var(--game-primary-glow, rgba(0, 240, 255, 0.3)), inset 0 0 20px rgba(0, 240, 255, 0.05)',
          '&:hover': {
            bgcolor: 'rgba(0, 240, 255, 0.15)',
          },
        }),
        // Press state
        transform: isPressed ? 'scale(0.98)' : 'scale(1)',
        // Hover state
        '&:hover': {
          transform: isPressed ? 'scale(0.98)' : 'scale(1.02)',
          bgcolor: 'rgba(0, 240, 255, 0.08)',
          borderColor: 'var(--game-primary-dim, rgba(0, 240, 255, 0.5))',
          boxShadow: '0 0 8px var(--game-primary-glow, rgba(0, 240, 255, 0.2))',
        },
        // Focus visible (keyboard/remote nav)
        '&:focus-visible': {
          outline: '2px solid var(--game-primary, #00F0FF)',
          outlineOffset: '2px',
          zIndex: 1,
        },
        // Coming soon badge
        ...(comingSoon && {
          opacity: 0.5,
          pointerEvents: 'none',
        }),
        // Reduced motion
        '@media (prefers-reduced-motion: reduce)': {
          transition: 'none',
          transform: 'none !important',
        },
      }}
    >
      {/* Icon */}
      <Box
        sx={{
          fontSize: iconSize,
          lineHeight: 1,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          flexShrink: 0, // Prevent icon from shrinking
          color: active ? 'var(--game-primary, #00F0FF)' : 'inherit',
          '& > svg': {
            fontSize: iconSize,
            filter: active
              ? 'drop-shadow(0 0 4px var(--game-primary-glow, rgba(0, 240, 255, 0.5)))'
              : 'none',
            transition: 'filter 0.2s ease',
          },
        }}
      >
        {icon}
      </Box>

      {/* Label + Description Container */}
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          gap: hasDescription ? 0.5 : 0,
          alignItems: hasDescription ? 'flex-start' : 'center',
          textAlign: hasDescription ? 'left' : 'center',
          flex: hasDescription ? 1 : 'none',
          minWidth: 0, // Allow text truncation
        }}
      >
        {/* Label */}
        <Typography
          variant="caption"
          sx={{
            fontSize,
            fontWeight: active ? 600 : 500,
            textAlign: hasDescription ? 'left' : 'center',
            lineHeight: 1.2,
            maxWidth: '100%',
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            display: '-webkit-box',
            WebkitLineClamp: hasDescription ? 1 : 2, // Single line when description present
            WebkitBoxOrient: 'vertical',
            wordBreak: hasDescription ? 'normal' : 'break-word',
            hyphens: 'auto',
            fontFamily: 'var(--game-font-heading, inherit)',
            color: active ? 'var(--game-primary, #00F0FF)' : 'var(--game-text-primary, inherit)',
          }}
        >
          {label}
        </Typography>

        {/* Description (optional) */}
        {hasDescription && (
          <Typography
            variant="caption"
            sx={{
              fontSize: descriptionFontSize,
              fontWeight: 400,
              textAlign: 'left',
              lineHeight: 1.3,
              maxWidth: '100%',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              display: '-webkit-box',
              WebkitLineClamp: 2, // Max 2 lines for description
              WebkitBoxOrient: 'vertical',
              opacity: 0.8,
              color: 'var(--game-text-muted, text.secondary)',
              fontFamily: 'var(--game-font-body, inherit)',
            }}
          >
            {description}
          </Typography>
        )}
      </Box>

      {/* Badge (optional) */}
      {badge !== undefined && badge > 0 && (
        <Box
          sx={{
            position: 'absolute',
            top: 4,
            right: 4,
            minWidth: 18,
            height: 18,
            borderRadius: '9px',
            bgcolor: 'var(--game-warning, #FFD700)',
            color: 'var(--game-surface-dark, #0A0F14)',
            fontSize: '0.65rem',
            fontWeight: 'bold',
            fontFamily: 'var(--game-font-body, inherit)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            px: 0.5,
            boxShadow: '0 0 6px var(--game-warning, #FFD700)',
          }}
        >
          {badge > 99 ? '99+' : badge}
        </Box>
      )}

      {/* Coming Soon Badge */}
      {comingSoon && (
        <Box
          sx={{
            position: 'absolute',
            bottom: 4,
            right: 4,
            bgcolor: 'var(--game-surface-medium, #1A2430)',
            color: 'var(--game-text-muted, #8899A6)',
            fontSize: '0.55rem',
            fontWeight: 'bold',
            fontFamily: 'var(--game-font-body, inherit)',
            textTransform: 'uppercase',
            letterSpacing: '0.05em',
            px: 0.75,
            py: 0.25,
            borderRadius: 0.5,
            border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.2))',
          }}
        >
          Soon
        </Box>
      )}
    </Button>
  );

  // Wrap in tooltip if label is long or tooltip provided
  if (tooltip || label.length > 15) {
    return (
      <GameTooltip
        title={tooltip || label}
        placement="top"
        arrow
        enterDelay={500}
        leaveDelay={0}
      >
        <Box>{buttonContent}</Box>
      </GameTooltip>
    );
  }

  return buttonContent;
});

BlockMenuItem.displayName = 'BlockMenuItem';

export default BlockMenuItem;

