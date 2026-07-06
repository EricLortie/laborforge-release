import React from 'react'
import {
  Box,
  Button,
  SxProps,
  Theme,
  Typography
} from '@mui/material'


/**
 * SquareMenuButton component props
 */
export interface SquareMenuButtonProps {
  /** Icon to display (React element) */
  icon: React.ReactNode;
  /** Button label text */
  label: string;
  /** Click handler */
  onClick: () => void;
  /** Whether this button is currently active/selected */
  active?: boolean;
  /** Size variant: small (80-100px), medium (100-120px), large (120-150px) */
  size?: 'small' | 'medium' | 'large';
  /** Style variant: menu (larger, bolder), submenu (smaller, lighter) */
  variant?: 'menu' | 'submenu';
  /** Additional sx styling */
  sx?: SxProps<Theme>;
}

/**
 * Square menu button with icon-over-text layout
 * 
 * Used for navigation menus and submenus with touch-friendly square design.
 * Optimized for mobile and VR with large touch targets and clear visual hierarchy.
 * 
 * **Variants**:
 * - `menu`: Larger icons (24px), bolder text, more padding (for main navigation)
 * - `submenu`: Smaller icons (20px), lighter text, less padding (for sub-navigation)
 * 
 * **Sizes**:
 * - `small`: 80-100px square (mobile submenu)
 * - `medium`: 100-120px square (default, mobile main menu)
 * - `large`: 120-150px square (desktop)
 * 
 * @example
 * ```tsx
 * <SquareMenuButton
 *   icon={<SettingsIcon />}
 *   label="Settings"
 *   onClick={handleSettingsClick}
 *   active={currentPage === 'settings'}
 *   variant="menu"
 *   size="medium"
 * />
 * ```
 */
export function SquareMenuButton({
  icon,
  label,
  onClick,
  active = false,
  size = 'medium',
  variant = 'menu',
  sx
}: SquareMenuButtonProps) {
  // Size mappings
  const sizeMap = {
    small: { width: 80, iconSize: variant === 'menu' ? 20 : 18 },
    medium: { width: 100, iconSize: variant === 'menu' ? 24 : 20 },
    large: { width: 120, iconSize: variant === 'menu' ? 28 : 24 }
  };

  // Typography mappings
  const typographyMap = {
    menu: {
      fontSize: '0.875rem',
      fontWeight: 500,
      lineHeight: 1.2
    },
    submenu: {
      fontSize: '0.75rem',
      fontWeight: 400,
      lineHeight: 1.2
    }
  };

  // Padding mappings
  const paddingMap = {
    menu: { py: 3, px: 2 },
    submenu: { py: 2, px: 1.5 }
  };

  const { width, iconSize } = sizeMap[size];
  const typography = typographyMap[variant];
  const padding = paddingMap[variant];

  return (
    <Button
      onClick={onClick}
      variant={active ? 'contained' : 'outlined'}
      color={active ? 'primary' : 'inherit'}
      sx={{
        width: width,
        height: width, // Square aspect ratio
        minWidth: width,
        minHeight: width,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 0.5,
        borderRadius: 2, // 8-12px
        borderWidth: 1,
        borderColor: active ? 'primary.main' : 'divider',
        bgcolor: active ? 'primary.main' : 'transparent',
        color: active ? 'primary.contrastText' : 'text.primary',
        transition: 'all 0.2s ease-in-out',
        '&:hover': {
          borderColor: active ? 'primary.dark' : 'primary.light',
          bgcolor: active ? 'primary.dark' : 'action.hover',
          transform: 'translateY(-2px)',
          boxShadow: active ? 2 : 1
        },
        '&:active': {
          transform: 'translateY(0)',
          boxShadow: 0
        },
        // Touch-friendly minimum
        '@media (pointer: coarse)': {
          minWidth: 48,
          minHeight: 48
        },
        ...padding,
        ...sx
      }}
    >
      {/* Icon */}
      <Box
        sx={{
          fontSize: iconSize,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          '& > svg': {
            fontSize: iconSize
          }
        }}
      >
        {icon}
      </Box>

      {/* Label */}
      <Typography
        variant="caption"
        sx={{
          ...typography,
          textAlign: 'center',
          wordBreak: 'break-word',
          hyphens: 'auto',
          maxWidth: '100%',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          display: '-webkit-box',
          WebkitLineClamp: 2,
          WebkitBoxOrient: 'vertical'
        }}
      >
        {label}
      </Typography>
    </Button>
  );
}

export default SquareMenuButton;

