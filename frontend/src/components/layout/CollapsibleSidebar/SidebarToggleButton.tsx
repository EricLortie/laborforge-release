import React from 'react'
import ChevronLeftIcon from '@mui/icons-material/ChevronLeft'
import ChevronRightIcon from '@mui/icons-material/ChevronRight'
import { IconButton, useTheme } from '@mui/material'
import type { SidebarToggleButtonProps } from './types'
/**
 * SidebarToggleButton Component
 * 
 * Toggle button for collapsing/expanding the sidebar.
 * Positioned on the edge of the sidebar with appropriate icon.
 */



/**
 * Toggle button for sidebar collapse/expand
 * 
 * Features:
 * - Full-width rectangular button
 * - Icon changes based on state and position
 * - Accessible with keyboard navigation
 * - Smooth hover effects
 */
export const SidebarToggleButton: React.FC<SidebarToggleButtonProps> = ({
  collapsed,
  position,
  onClick,
}) => {
  const theme = useTheme();
  
  // Determine icon based on collapsed state and position
  const getIcon = () => {
    if (position === 'left') {
      return collapsed ? <ChevronRightIcon /> : <ChevronLeftIcon />;
    } else {
      return collapsed ? <ChevronLeftIcon /> : <ChevronRightIcon />;
    }
  };
  
  // Accessibility label
  const ariaLabel = collapsed ? 'Expand sidebar' : 'Collapse sidebar';
  
  return (
    <IconButton
      onClick={onClick}
      aria-label={ariaLabel}
      aria-expanded={!collapsed}
      sx={{
        width: '100%',
        height: 40,
        borderRadius: 0,
        // Game UI styling
        bgcolor: 'rgba(0, 240, 255, 0.05)',
        color: 'var(--game-text-muted, text.secondary)',
        borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
        transition: 'all 0.2s ease',
        '&:hover': {
          bgcolor: 'rgba(0, 240, 255, 0.1)',
          color: 'var(--game-primary, #00F0FF)',
        },
        '&:active': {
          bgcolor: 'rgba(0, 240, 255, 0.15)',
        },
        '& .MuiSvgIcon-root': {
          fontSize: '1.5rem',
          transition: 'filter 0.2s ease',
        },
        '&:hover .MuiSvgIcon-root': {
          filter: 'drop-shadow(0 0 4px var(--game-primary-glow, rgba(0, 240, 255, 0.4)))',
        },
      }}
    >
      {getIcon()}
    </IconButton>
  );
};
