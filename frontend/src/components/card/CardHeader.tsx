import React from 'react'
import { Box } from '@mui/material'
import { GameChip, GameTooltip } from '../game'


/**
 * Badge configuration for card header
 */
export interface CardHeaderBadge {
  /** Badge label */
  label: string;
  /** MUI color */
  color?: 'default' | 'primary' | 'secondary' | 'error' | 'warning' | 'info' | 'success';
  /** Badge variant */
  variant?: 'filled' | 'outlined';
  /** Optional icon */
  icon?: React.ReactNode;
  /** Optional tooltip */
  tooltip?: string;
}

/**
 * CardHeader component props
 */
export interface CardHeaderProps {
  /** Left-side badges/indicators */
  leftBadges?: CardHeaderBadge[];
  /** Right-side badges/indicators */
  rightBadges?: CardHeaderBadge[];
  /** Leading icon (e.g., star for primary) */
  leadingIcon?: React.ReactNode;
  /** Trailing icon */
  trailingIcon?: React.ReactNode;
  /** Custom spacing (default: 1) */
  spacing?: number;
}

/**
 * Reusable card header component
 * 
 * Provides consistent header layout with badges and indicators.
 * Optimized for mobile/VR with clear visual hierarchy.
 * 
 * @example
 * ```tsx
 * <CardHeader
 *   leadingIcon={<StarIcon sx={{ color: 'warning.main' }} />}
 *   leftBadges={[
 *     { label: 'System', color: 'primary', variant: 'outlined' },
 *   ]}
 *   rightBadges={[
 *     { label: 'Enabled', color: 'success', icon: <CheckIcon />, variant: 'filled' }
 *   ]}
 * />
 * ```
 */
export function CardHeader({
  leftBadges = [],
  rightBadges = [],
  leadingIcon,
  trailingIcon,
  spacing = 1
}: CardHeaderProps) {
  const renderBadge = (badge: CardHeaderBadge, index: number) => {
    const color = badge.color || 'default';
    const variant = badge.variant || 'filled';
    
    // Block-style badge (rectangular, button-like but not clickable)
    const badgeElement = (
      <Box
        key={index}
        sx={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: 0.5,
          px: 1.5,
          py: 0.5,
          borderRadius: 1, // Subtle rounding, not pill-shaped
          fontSize: '0.75rem',
          fontWeight: 600,
          textTransform: 'uppercase',
          letterSpacing: '0.5px',
          whiteSpace: 'nowrap',
          // Filled variant
          ...(variant === 'filled' && {
            backgroundColor: color === 'default' 
              ? 'action.selected'
              : `${color}.main`,
            color: color === 'default'
              ? 'text.primary'
              : `${color}.contrastText`,
          }),
          // Outlined variant
          ...(variant === 'outlined' && {
            border: 1,
            borderColor: color === 'default'
              ? 'divider'
              : `${color}.main`,
            color: color === 'default'
              ? 'text.secondary'
              : `${color}.main`,
            backgroundColor: 'transparent',
          }),
        }}
      >
        {badge.icon && (
          <Box sx={{ display: 'flex', alignItems: 'center', fontSize: '1rem' }}>
            {badge.icon}
          </Box>
        )}
        <Box component="span">{badge.label}</Box>
      </Box>
    );

    if (badge.tooltip) {
      return (
        <GameTooltip key={index} title={badge.tooltip}>
          {badgeElement}
        </GameTooltip>
      );
    }

    return badgeElement;
  };

  return (
    <Box
      sx={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        mb: 3, // Increased from 2 to give more breathing room before content
        gap: spacing
      }}
    >
      {/* Left side: Leading icon + badges */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: spacing, flex: 1, minWidth: 0 }}>
        {leadingIcon && (
          <Box sx={{ display: 'flex', alignItems: 'center', flexShrink: 0 }}>
            {leadingIcon}
          </Box>
        )}
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5, flexWrap: 'wrap', minWidth: 0 }}>
          {leftBadges.map(renderBadge)}
        </Box>
      </Box>

      {/* Right side: Badges + trailing icon */}
      <Box sx={{ display: 'flex', alignItems: 'center', gap: spacing, flexShrink: 0 }}>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          {rightBadges.map(renderBadge)}
        </Box>
        {trailingIcon && (
          <Box sx={{ display: 'flex', alignItems: 'center' }}>
            {trailingIcon}
          </Box>
        )}
      </Box>
    </Box>
  );
}

export default CardHeader;

