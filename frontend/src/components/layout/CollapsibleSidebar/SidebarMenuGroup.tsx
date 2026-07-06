import React, { useEffect, useState } from 'react'
import ExpandLessIcon from '@mui/icons-material/ExpandLess'
import ExpandMoreIcon from '@mui/icons-material/ExpandMore'
import {
  Box,
  Collapse,
  List,
  ListItemButton,
  ListItemIcon,
  ListItemText,
  Typography,
  alpha,
  useTheme
} from '@mui/material'
import { useLocation } from 'react-router-dom'
import { useSidebarContext } from './SidebarContext'
import { SidebarMenuItem } from './SidebarMenuItem'
import type { SidebarMenuGroupProps } from './types'
import { GameTooltip } from '../../game'
/**
 * SidebarMenuGroup Component
 * 
 * Collapsible group of menu items with header and expand/collapse functionality.
 * 
 * Features:
 * - Auto-expands when contains active menu item
 * - Auto-collapses when navigating away (if defaultExpanded is false)
 */

/**
 * Collapsible group of sidebar menu items
 * 
 * Features:
 * - Collapsible header
 * - Icon-only mode when sidebar collapsed
 * - Tooltip with item count when collapsed
 * - Smooth expand/collapse animations
 * - Route-aware expand/collapse state
 */
export const SidebarMenuGroup: React.FC<Omit<SidebarMenuGroupProps, 'collapsed'>> = ({
  title,
  icon,
  items,
  defaultExpanded = true,
  groupKey,
}) => {
  const theme = useTheme();
  const { collapsed, setCollapsed } = useSidebarContext();
  const location = useLocation();
  
  // Initialize expanded state based on active route
  const [expanded, setExpanded] = useState(() => {
    // Check if this group contains the current active page
    const hasActiveItem = items.some(item => location.pathname === item.path);
    
    // If current page is in this group, expand it
    if (hasActiveItem) {
      return true;
    }
    
    // Otherwise, use defaultExpanded (ignore localStorage for collapsed-by-default behavior)
    return defaultExpanded;
  });
  
  // Filter out items that should be hidden
  const visibleItems = items.filter(item => !item.disabled);
  const itemCount = visibleItems.length;
  
  /**
   * Auto-expand/collapse group based on active menu item when route changes
   * Only run when location changes, not when expanded state changes
   */
  useEffect(() => {
    const hasActiveItem = items.some(item => location.pathname === item.path);
    
    if (hasActiveItem) {
      // Expand if this group contains the active page
      setExpanded(true);
    } else if (defaultExpanded === false) {
      // Collapse if this group doesn't contain the active page and should be collapsed by default
      setExpanded(false);
    }
  }, [location.pathname, items, defaultExpanded]);
  
  /**
   * Handle group header click
   * If sidebar is collapsed, expand both sidebar and this group
   * If sidebar is expanded, just toggle this group
   */
  const handleToggle = () => {
    if (collapsed && setCollapsed) {
      // Expand sidebar first
      setCollapsed(false);
      // Ensure this group is expanded after sidebar expands
      setExpanded(true);
    } else {
      // Normal toggle behavior when sidebar is expanded
      setExpanded(!expanded);
    }
  };
  
  // Group header content
  const headerContent = (
    <ListItemButton
      onClick={handleToggle}
      sx={{
        minHeight: 48,
        justifyContent: collapsed ? 'center' : 'initial',
        px: collapsed ? 1 : 2,
        py: 1,
        transition: theme.transitions.create(['padding', 'background-color'], {
          duration: theme.transitions.duration.short,
        }),
        '&:hover': {
          bgcolor: (theme) => alpha(theme.palette.action.hover, 0.08),
        },
      }}
    >
      {/* Group Icon */}
      <ListItemIcon
        sx={{
          minWidth: 0,
          mr: collapsed ? 0 : 2.5,
          justifyContent: 'center',
          color: 'text.secondary',
          transition: theme.transitions.create('margin', {
            duration: theme.transitions.duration.short,
          }),
        }}
      >
        {icon}
      </ListItemIcon>
      
      {/* Group Title (hidden when collapsed) */}
      {!collapsed && (
        <>
          <ListItemText 
            primary={
              <Typography 
                variant="subtitle1" 
                fontWeight={600}
                sx={{ 
                  fontSize: '0.95rem',
                  letterSpacing: '0.01em',
                }}
              >
                {title}
              </Typography>
            }
            sx={{
              opacity: collapsed ? 0 : 1,
              transition: theme.transitions.create('opacity', {
                duration: theme.transitions.duration.shorter,
              }),
            }}
          />
          
          {/* Expand/Collapse Icon */}
          <Box
            sx={{
              display: 'flex',
              alignItems: 'center',
              color: 'text.secondary',
              ml: 0.5,
            }}
          >
            {expanded ? (
              <ExpandLessIcon sx={{ fontSize: 24, fontWeight: 600 }} />
            ) : (
              <ExpandMoreIcon sx={{ fontSize: 24, fontWeight: 600 }} />
            )}
          </Box>
        </>
      )}
    </ListItemButton>
  );
  
  // When collapsed, show tooltip with group info
  if (collapsed) {
    return (
      <GameTooltip 
        title={`${title} (${itemCount} items)`}
        placement="right"
        arrow
        enterDelay={300}
        leaveDelay={0}
      >
        <Box>
          {headerContent}
        </Box>
      </GameTooltip>
    );
  }
  
  // When expanded, show full group with collapsible items
  return (
    <Box>
      {headerContent}
      
      <Collapse in={expanded} timeout="auto" unmountOnExit>
        <List component="div" disablePadding>
          {visibleItems.map((item, index) => (
            <SidebarMenuItem
              key={`${groupKey}-${index}`}
              {...item}
              collapsed={collapsed}
            />
          ))}
        </List>
      </Collapse>
    </Box>
  );
};
