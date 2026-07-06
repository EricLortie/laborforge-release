import React, { useCallback, useEffect, useRef } from 'react'
import { Box, Paper, useTheme } from '@mui/material'
import { useLocation } from 'react-router-dom'
import { useBlockMenuState } from '../../../hooks/useBlockMenuState'
import type { BlockMenuItemProps } from './BlockMenuItem'
import { BlockMenuSection } from './BlockMenuSection'
/**
 * BlockMenu Component
 * 
 * Main container for BlockMenu system
 * Manages sections, state, and keyboard navigation
 */



export interface BlockMenuSectionConfig {
  /**
   * Unique section ID
   */
  id: string;
  
  /**
   * Section title
   */
  title: string;
  
  /**
   * Section icon
   */
  icon: React.ReactNode;
  
  /**
   * Section accent color
   */
  color: string;
  
  /**
   * Array of menu items
   */
  items: Omit<BlockMenuItemProps, 'size'>[];

  /**
   * Optional navigation path for section header (used for "link sections").
   * When provided and `collapsible` is false, the section header acts as a navigation item.
   */
  path?: string;

  /**
   * Optional description for the section header (used for "link sections").
   */
  description?: string;

  /**
   * Whether this section is collapsible (default: true).
   * If false, the header behaves like a top-level navigation item.
   */
  collapsible?: boolean;
  
  /**
   * Grid columns configuration
   */
  gridColumns?: {
    xs?: number;
    sm?: number;
    md?: number;
    lg?: number;
    xl?: number;
  };
  
  /**
   * Optional badge count (e.g., unread notifications)
   */
  badge?: number;
}

export interface BlockMenuProps {
  /**
   * Array of section configurations
   */
  sections: BlockMenuSectionConfig[];
  
  /**
   * Menu state (from useBlockMenuState hook)
   * If not provided, creates internal state
   */
  state?: ReturnType<typeof useBlockMenuState>;
  
  /**
   * Width of the menu (default: 320)
   */
  width?: number;
  
  /**
   * Whether to show as elevated paper (default: true)
   */
  elevated?: boolean;
  
  /**
   * Size mode (normal or large for VR)
   */
  size?: 'normal' | 'large';
  
  /**
   * Whether the parent sidebar is collapsed (shows icons only)
   */
  collapsed?: boolean;
  
  /**
   * Additional sx styles
   */
  sx?: any;
}

/**
 * BlockMenu - Main menu container
 * 
 * Features:
 * - Manages section expand/collapse state
 * - Only one section open at a time
 * - Auto-opens section containing active route
 * - Keyboard navigation (Tab, Arrow keys, Escape)
 * - URL state sync for deep linking
 * - Agent-friendly stable selectors
 * - VR/Large UI mode support
 * 
 * @example
 * ```tsx
 * const menuState = useBlockMenuState({
 *   syncWithUrl: true,
 *   autoOpenActive: true
 * });
 * 
 * <BlockMenu
 *   sections={[...]}
 *   state={menuState}
 *   width={320}
 * />
 * ```
 */
export const BlockMenu: React.FC<BlockMenuProps> = ({
  sections,
  state: externalState,
  width = 320,
  elevated = true,
  size = 'normal',
  collapsed = false,
  sx = {},
}) => {
  const theme = useTheme();
  const location = useLocation();
  const menuRef = useRef<HTMLDivElement>(null);

  // Use external state or create internal state
  const internalState = useBlockMenuState({
    autoOpenActive: true,
    persist: false, // Can be customized
  });
  const menuState = externalState || internalState;

  /**
   * Determine which section contains the active route
   */
  const getActiveSectionId = useCallback((): string | null => {
    const currentPath = location.pathname;
    const currentFullPath = `${location.pathname}${location.search || ''}`;
    
    for (const section of sections) {
      const hasActiveItem =
        section.items.some((item) => {
          if (!item.path) return false;
          // If item.path includes query params, match against full path including search.
          return item.path.includes('?') ? currentFullPath === item.path : currentPath === item.path;
        }) ||
        // Section-level link (header is a nav item)
        (section.path ? (section.path.includes('?') ? currentFullPath === section.path : currentPath === section.path) : false);
      if (hasActiveItem) {
        return section.id;
      }
    }
    
    return null;
  }, [location.pathname, sections]);

  /**
   * Update active section when route changes
   */
  useEffect(() => {
    const activeSectionId = getActiveSectionId();
    menuState.setActiveSection(activeSectionId);
  }, [location.pathname, getActiveSectionId, menuState]);

  /**
   * Keyboard navigation
   */
  const handleKeyDown = useCallback((event: React.KeyboardEvent) => {
    // Escape: Close all sections
    if (event.key === 'Escape') {
      event.preventDefault();
      menuState.close();
      return;
    }

    // Arrow keys: Navigate between sections (future enhancement)
    // For now, Tab navigation works out of the box
  }, [menuState]);

  /**
   * Mark active items in each section
   */
  const sectionsWithActiveState = sections.map(section => {
    const currentPath = location.pathname;
    const currentFullPath = `${location.pathname}${location.search || ''}`;
    const hasActiveItem =
      section.items.some((item) => {
        if (!item.path) return false;
        return item.path.includes('?') ? currentFullPath === item.path : currentPath === item.path;
      }) ||
      (section.path ? (section.path.includes('?') ? currentFullPath === section.path : currentPath === section.path) : false);
    
    const itemsWithActiveState = section.items.map(item => ({
      ...item,
      active: item.path ? (item.path.includes('?') ? item.path === currentFullPath : item.path === currentPath) : false,
    }));

    return {
      ...section,
      items: itemsWithActiveState,
      active: hasActiveItem,
    };
  });

  return (
    <Paper
      ref={menuRef}
      elevation={elevated ? 1 : 0}
      data-lf-menu="block-menu"
      onKeyDown={handleKeyDown}
      sx={{
        width: collapsed ? '100%' : width,
        height: '100%',
        overflow: 'auto',
        borderRight: elevated ? 0 : 1,
        // Game UI styling with fallbacks
        borderColor: 'var(--game-border-subtle, var(--sidebar-border, divider))',
        bgcolor: 'transparent',
        color: 'var(--game-text-primary, var(--sidebar-text, inherit))',
        fontFamily: 'var(--game-font-body, inherit)',
        // Remove default padding
        p: 0,
        m: 0,
        ...sx,
      }}
    >
      {sectionsWithActiveState.map((section) => (
        <BlockMenuSection
          key={section.id}
          sectionId={section.id}
          title={section.title}
          icon={section.icon}
          items={section.items}
          color={section.color}
          expanded={menuState.isOpen(section.id)}
          onToggle={() => menuState.toggle(section.id)}
          active={section.active}
          gridColumns={section.gridColumns}
          size={size}
          collapsed={collapsed}
          badge={section.badge}
          path={section.path}
          description={section.description}
          collapsible={section.collapsible}
        />
      ))}
    </Paper>
  );
};

export default BlockMenu;

