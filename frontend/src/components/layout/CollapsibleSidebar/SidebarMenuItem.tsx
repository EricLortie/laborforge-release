import React, { useEffect, useRef } from 'react'
import {
  Box,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  alpha,
  useTheme
} from '@mui/material'
import { NavLink, useLocation } from 'react-router-dom'
import { emitNavigationIntent } from '../../../utils/navigationLoading'
import { useSidebarContext } from './SidebarContext'
import type { SidebarMenuItemProps } from './types'
import { GameChip, GameTooltip } from '../../game'
/**
 * SidebarMenuItem Component
 * 
 * Individual menu item with support for collapsed state,
 * tooltips, badges, and navigation.
 * 
 * Features:
 * - Auto-scrolls into view when active
 * - Highlights active menu item
 * - Tooltip support when collapsed
 */

/**
 * Individual sidebar menu item
 * 
 * Features:
 * - Tooltip support when collapsed
 * - Badge display
 * - Coming soon indicator
 * - Active state highlighting
 * - Smooth transitions
 */
export const SidebarMenuItem: React.FC<Omit<SidebarMenuItemProps, 'collapsed'>> = ({
  text,
  icon,
  path,
  onClick,
  disabled = false,
  badge,
  comingSoon = false,
}) => {
  const theme = useTheme();
  const { collapsed, setCollapsed } = useSidebarContext();
  const location = useLocation();
  const itemRef = useRef<HTMLAnchorElement>(null);
  
  // Check if this item is active
  const isActive = location.pathname === path;
  
  /**
   * Scroll this item into view
   * Extracted as reusable function with retry logic
   */
  const scrollIntoView = (delay: number = 100) => {
    const timer = setTimeout(() => {
      if (itemRef.current) {
        try {
          itemRef.current.scrollIntoView({
            behavior: 'smooth',
            block: 'nearest',
            inline: 'nearest',
          });
        } catch (error) {
          // Fallback: try without smooth behavior
          itemRef.current.scrollIntoView();
        }
      }
    }, delay);
    
    return timer;
  };
  
  /**
   * Auto-scroll to active menu item when:
   * 1. Component mounts and is active
   * 2. Route changes and becomes active
   * 3. Sidebar expands and item is active
   */
  useEffect(() => {
    if (isActive) {
      const timer = scrollIntoView(100);
      return () => clearTimeout(timer);
    }
  }, [isActive, location.pathname]);
  
  /**
   * Scroll when sidebar expands and this item is active
   * This ensures visibility when clicking collapsed sidebar icons
   * CRITICAL: This is the key effect for the collapsed -> expanded transition
   */
  useEffect(() => {
    if (!collapsed && isActive) {
      // Longer delay after expansion to ensure:
      // 1. Sidebar width transition completes (350ms)
      // 2. Menu group expands if needed
      // 3. DOM is fully rendered with new layout
      const timer = scrollIntoView(450);
      return () => clearTimeout(timer);
    }
  }, [collapsed, isActive]);
  
  /**
   * Handle click - expand sidebar if collapsed
   */
  const handleClick = (e: React.MouseEvent) => {
    // If sidebar is collapsed, expand it
    // The useEffect above will handle scrolling after expansion
    if (collapsed && setCollapsed) {
      setCollapsed(false);
    }
    
    // Call original onClick if provided
    if (path && !disabled && !comingSoon && !isActive) {
      emitNavigationIntent()
    }
    onClick?.(e);
  };
  
  // Button content
  const buttonContent = (
    <ListItemButton
      ref={itemRef}
      component={NavLink}
      to={path}
      onClick={handleClick}
      disabled={disabled || comingSoon}
      sx={{
        minHeight: 38,
        justifyContent: collapsed ? 'center' : 'initial',
        px: collapsed ? 1 : 2,
        py: 0.5,
        pl: collapsed ? 1 : 5,
        transition: theme.transitions.create(['padding', 'background-color'], {
          duration: theme.transitions.duration.short,
        }),
        '&.active': {
          bgcolor: (theme) => alpha(theme.palette.primary.main, 0.12),
          borderLeft: 3,
          borderColor: 'primary.main',
          color: 'primary.main',
          '& .MuiListItemIcon-root': {
            color: 'primary.main',
          },
          '& .MuiListItemText-primary': {
            color: 'inherit',
          },
        },
        '&:hover': {
          bgcolor: (theme) => alpha(theme.palette.action.hover, 0.08),
        },
      }}
    >
      {/* Icon */}
      <ListItemIcon
        sx={{
          minWidth: 0,
          mr: collapsed ? 0 : 2,
          justifyContent: 'center',
          transition: theme.transitions.create('margin', {
            duration: theme.transitions.duration.short,
          }),
        }}
      >
        {icon}
      </ListItemIcon>
      
      {/* Text (hidden when collapsed) */}
      {!collapsed && (
        <ListItemText 
          primary={text}
          primaryTypographyProps={{
            fontSize: '0.85rem',
            fontWeight: 400,
          }}
          sx={{
            opacity: collapsed ? 0 : 1,
            transition: theme.transitions.create('opacity', {
              duration: theme.transitions.duration.shorter,
            }),
          }}
        />
      )}
      
      {/* Coming Soon Chip */}
      {!collapsed && comingSoon && (
        <GameChip
          label="Soon"
          size="small"
          sx={{
            height: 20,
            fontSize: '0.65rem',
            bgcolor: (theme) => alpha(theme.palette.warning.main, 0.1),
            color: 'warning.main',
          }}
        />
      )}
      
      {/* Badge */}
      {!collapsed && badge && !comingSoon && (
        <Box
          sx={{
            bgcolor: 'error.main',
            color: 'white',
            borderRadius: '50%',
            width: 20,
            height: 20,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: '0.75rem',
            fontWeight: 'bold',
          }}
        >
          {badge > 99 ? '99+' : badge}
        </Box>
      )}
    </ListItemButton>
  );
  
  // Wrap in tooltip when collapsed
  if (collapsed) {
    const tooltipText = comingSoon ? `${text} (Coming Soon)` : text;
    
    return (
      <GameTooltip 
        title={tooltipText} 
        placement="right" 
        arrow
        enterDelay={300}
        leaveDelay={0}
      >
        <span>{buttonContent}</span>
      </GameTooltip>
    );
  }
  
  return buttonContent;
};
