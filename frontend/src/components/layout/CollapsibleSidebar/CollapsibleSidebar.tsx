import React, { useEffect, useRef } from 'react'
import { Box, Drawer, useMediaQuery, useTheme } from '@mui/material'
import { useSidebarOffset } from '../../../contexts/SidebarOffsetContext'
import { SidebarProvider } from './SidebarContext'
import { SidebarToggleButton } from './SidebarToggleButton'
import type { CollapsibleSidebarProps } from './types'
import { useSidebarState } from './useSidebarState'
/**
 * CollapsibleSidebar Component
 * 
 * Main collapsible sidebar component with support for:
 * - Collapse/expand functionality
 * - Persistent state
 * - Smooth animations
 * - Hover peek behavior
 * - Accessibility features
 */



/**
 * Collapsible sidebar with icon-only and expanded states
 * 
 * Features:
 * - Smooth width transitions
 * - Persistent collapse state
 * - Optional hover peek
 * - Accessible toggle button
 * - Responsive behavior
 * 
 * @example
 * ```tsx
 * <CollapsibleSidebar
 *   width={280}
 *   collapsedWidth={64}
 *   storageKey="main-sidebar"
 *   header={<EcosystemSwitcher />}
 * >
 *   <MenuContent />
 * </CollapsibleSidebar>
 * ```
 */
export const CollapsibleSidebar: React.FC<CollapsibleSidebarProps> = ({
  width = 280,
  collapsedWidth = 64,
  defaultCollapsed = false,
  forceCollapsed = false,
  forceExpanded = false,
  position = 'left',
  header,
  footer,
  children,
  persistState = true,
  storageKey = 'sidebar-collapsed',
  collapsible = true,
  variant = 'permanent',
  positioning = 'fixed',
  elevation = 0,
  sx = {},
  onCollapseChange,
  onHover,
  autoExpandOnInteraction = true,
  hoverPeek = true,
  leftOffset = 0,
  topOffset = 0,
  isMainSidebar = false,
  disableContentScroll = false,
}) => {
  const theme = useTheme();
  const isMobile = useMediaQuery(theme.breakpoints.down('md'));
  const { setMainSidebarWidth, setMainSidebarVisibleWidth } = useSidebarOffset();
  const isPeekingRef = useRef(false);
  
  // Use custom hook for state management
  const { collapsed: internalCollapsed, setCollapsed, setCollapsedTemporary, isHovering, setIsHovering } = useSidebarState({
    defaultCollapsed: defaultCollapsed,
    persistState,
    storageKey,
  });
  
  // When forceCollapsed is TRUE, force the sidebar to collapse
  // (but don't force it to expand when forceCollapsed is false - respect user preference)
  useEffect(() => {
    if (forceCollapsed === true && !internalCollapsed) {
      setCollapsed(true);
    }
  }, [forceCollapsed]);

  useEffect(() => {
    const handleAgentToggleSidebar = (event: Event) => {
      const customEvent = event as CustomEvent<{ open?: boolean }>
      const requestedOpen = customEvent.detail?.open

      if (forceExpanded) return

      if (typeof requestedOpen === 'boolean') {
        setCollapsed(!requestedOpen)
        onCollapseChange?.(!requestedOpen)
        return
      }

      const nextCollapsed = !internalCollapsed
      setCollapsed(nextCollapsed)
      onCollapseChange?.(nextCollapsed)
    }

    window.addEventListener('agent-toggle-sidebar', handleAgentToggleSidebar as EventListener)
    return () => {
      window.removeEventListener('agent-toggle-sidebar', handleAgentToggleSidebar as EventListener)
    }
  }, [forceExpanded, internalCollapsed, onCollapseChange, setCollapsed]);
  
  // Use internal state (user can toggle even when forceCollapsed is active)
  const collapsed = forceExpanded ? false : internalCollapsed;
  const effectiveHoverPeek = forceExpanded ? false : hoverPeek;
  const effectiveCollapsible = forceExpanded ? false : collapsible;
  
  // Calculate current width
  const currentWidth = collapsed ? collapsedWidth : width;
  // Layout width = how much horizontal space the rest of the app should
  // reserve so it doesn't sit underneath the sidebar.
  //
  // For the main sidebar there are TWO expanded states with different
  // layout intents:
  //
  //   1. Hover peek (flyout on focus). The user mouses into the
  //      collapsed rail, the sidebar temporarily expands to show
  //      labels, mouse-out collapses it back. Set via
  //      `setCollapsedTemporary` and tracked through `isPeekingRef`.
  //      The peek is intended to OVERLAY the page so the user's
  //      reading context doesn't reflow horizontally — content still
  //      reserves `collapsedWidth`.
  //
  //   2. Locked open (toggle-pinned). The user clicked the toggle
  //      button to expand. Set via `setCollapsed` (persists to
  //      localStorage). This is the user's deliberate "I want the
  //      menu visible" state — content SHOULD reflow to make room,
  //      otherwise the expanded rail visually clips the page content
  //      behind it. Reserve the full expanded width.
  //
  //   3. `forceExpanded` prop (e.g. sidebar chat needs the panel
  //      always open) — already treated like locked-open, reserves
  //      full width.
  //
  // Before this distinction, locked-open was treated the same as
  // peek and overlayed the page — clicking the toggle on a wide-
  // enough viewport silently clipped the first column of any
  // content grid. Tracked as task #53.
  const isPeekExpanded = isPeekingRef.current
  const isLockedOpen = !collapsed && !isPeekExpanded
  const layoutWidth = isMainSidebar
    ? (forceExpanded || isLockedOpen ? currentWidth : collapsedWidth)
    : currentWidth;
  
  // Report width changes if this is the main sidebar
  useEffect(() => {
    if (isMainSidebar) {
      setMainSidebarWidth(layoutWidth);
      // Visible width is the actual drawer paper width currently shown.
      // This allows secondary sidebars to avoid sitting underneath hover-peek expansions.
      setMainSidebarVisibleWidth(currentWidth);
    }
  }, [layoutWidth, currentWidth, isMainSidebar, setMainSidebarWidth, setMainSidebarVisibleWidth]);
  
  /**
   * Handle collapse toggle
   */
  const handleToggle = () => {
    if (forceExpanded) return;
    const newCollapsed = !internalCollapsed;
    setCollapsed(newCollapsed);
    onCollapseChange?.(newCollapsed);
  };
  
  /**
   * Handle mouse enter for peek behavior
   */
  const handleMouseEnter = () => {
    if (!effectiveHoverPeek) {
      if (collapsed) {
        setIsHovering(true);
        onHover?.(true);
      }
      return;
    }

    // Hover peek: if collapsed, temporarily expand while hovering (no persistence)
    if (internalCollapsed) {
      isPeekingRef.current = true;
      setIsHovering(true);
      setCollapsedTemporary(false);
      onHover?.(true);
    }
  };
  
  /**
   * Handle mouse leave
   */
  const handleMouseLeave = () => {
    if (isPeekingRef.current) {
      isPeekingRef.current = false;
      setIsHovering(false);
      setCollapsedTemporary(true);
      onHover?.(false);
      return;
    }

    if (collapsed) {
      setIsHovering(false);
      onHover?.(false);
    }
  };
  
  /**
   * Handle click inside sidebar - auto-expand if collapsed (temporary, not persisted)
   */
  const handleClick = (event: React.MouseEvent) => {
    if (!forceExpanded && autoExpandOnInteraction && internalCollapsed) {
      // Expand the sidebar temporarily when user clicks inside it
      // This does NOT persist - only explicit toggle button clicks persist state
      setCollapsedTemporary(false);
      onCollapseChange?.(false);
    }
  };
  
  // Render content
  const content = (
    <>
        {/* Collapse/Expand Button at TOP */}
        {effectiveCollapsible && !isMobile && (
          <SidebarToggleButton
            collapsed={collapsed}
            position={position}
            onClick={handleToggle}
          />
        )}
        
        {/* Header (only when expanded) */}
        {header && !collapsed && (
          <Box
            sx={{
              p: 2,
              borderBottom: '1px solid var(--game-border-subtle)',
              transition: theme.transitions.create('padding', {
                duration: theme.transitions.duration.short,
              }),
              // Subtle gradient at the bottom
              background: 'linear-gradient(0deg, var(--game-surface-medium) 0%, var(--game-surface-dark) 100%)',
            }}
            data-game-component="sidebar-header"
          >
            {header}
          </Box>
        )}
        
        {/* Main Content */}
        <Box
          sx={{
            flex: 1,
            minHeight: 0,
            display: 'flex',
            flexDirection: 'column',
            // Vertical nav scrolls vertically only. A sub-pixel-wide child must
            // never surface a horizontal scrollbar inside the rail.
            overflowX: 'hidden',
            overflowY: disableContentScroll ? 'hidden' : 'auto',
            ...(disableContentScroll ? {} : {
              '&::-webkit-scrollbar': {
                width: '10px', // Touch-friendly width (44px tap target not possible for scrollbar, but 10px is more usable)
              },
              '&::-webkit-scrollbar-track': {
                bgcolor: 'transparent',
              },
              '&::-webkit-scrollbar-thumb': {
                bgcolor: 'var(--game-primary-dim)',
                borderRadius: '5px',
                minHeight: '44px', // Minimum touch target height
                '&:hover': {
                  bgcolor: 'var(--game-primary)',
                },
              },
            }),
          }}
          data-game-component="sidebar-content"
        >
          {children}
        </Box>
        
        {/* Footer */}
        {footer && (
          <Box
            onClick={(e) => e.stopPropagation()}
            sx={{
              p: collapsed ? 0 : 1,
              borderTop: '1px solid var(--game-border-subtle)',
              display: 'flex',
              flexDirection: 'column',
              gap: collapsed ? 0 : 0.5,
              transition: theme.transitions.create('padding', {
                duration: theme.transitions.duration.short,
              }),
              // Subtle gradient at the top
              background: collapsed
                ? 'transparent'
                : 'linear-gradient(180deg, var(--game-surface-medium) 0%, var(--game-surface-dark) 100%)',
            }}
            data-game-component="sidebar-footer"
          >
            {footer}
          </Box>
        )}
    </>
  );

  // Use Drawer for fixed positioning (main app sidebar)
  if (positioning === 'fixed') {
    return (
      <SidebarProvider value={{ collapsed, isHovering, setCollapsed, setCollapsedTemporary }}>
        <Drawer
          variant={variant}
          anchor={position}
          open={true}
          onMouseEnter={handleMouseEnter}
          onMouseLeave={handleMouseLeave}
          onClick={handleClick}
          PaperProps={{
            component: 'nav',
            'aria-label': position === 'left' ? 'Main navigation' : 'Secondary navigation',
          }}
          sx={{
            width: layoutWidth,
            flexShrink: 0,
            '& .MuiDrawer-paper': {
              width: currentWidth,
              boxSizing: 'border-box',
              // Apply left offset for nested sidebars
              ...(leftOffset > 0 && position === 'left' && {
                left: leftOffset,
              }),
              // Apply top offset so a fixed sidebar starts below a full-width
              // top element (e.g. the public alpha banner) instead of overlapping it.
              ...(topOffset > 0 && {
                top: topOffset,
                height: `calc(100% - ${topOffset}px)`,
              }),
              transition: theme.transitions.create(['width', 'left'], {
                easing: theme.transitions.easing.sharp,
                duration: theme.transitions.duration.enteringScreen,
              }),
              overflowX: 'hidden',
              // Game UI styling
              bgcolor: 'var(--game-surface-dark, background.paper)',
              color: 'var(--game-text-primary, text.primary)',
              borderRight: position === 'left' ? '1px solid var(--game-border-subtle)' : 0,
              borderLeft: position === 'right' ? '1px solid var(--game-border-subtle)' : 0,
              // Subtle inner glow on the edge
              boxShadow: position === 'left'
                ? 'inset -1px 0 15px rgba(0, 240, 255, 0.03)'
                : 'inset 1px 0 15px rgba(0, 240, 255, 0.03)',
              // Game scrollbar - touch-friendly sizing
              '& *::-webkit-scrollbar': {
                width: '10px',
              },
              '& *::-webkit-scrollbar-track': {
                bgcolor: 'transparent',
              },
              '& *::-webkit-scrollbar-thumb': {
                bgcolor: 'var(--game-primary-dim)',
                borderRadius: '5px',
                minHeight: '44px',
                '&:hover': {
                  bgcolor: 'var(--game-primary)',
                },
              },
            },
            ...sx,
          }}
          elevation={elevation}
        >
          {content}
        </Drawer>
      </SidebarProvider>
    );
  }

  // Use Box for relative positioning (nested sidebars like NodePalette)
  return (
    <SidebarProvider value={{ collapsed, isHovering, setCollapsed, setCollapsedTemporary }}>
      <Box
        component="nav"
        aria-label={position === 'left' ? 'Main navigation' : 'Secondary navigation'}
        onMouseEnter={handleMouseEnter}
        onMouseLeave={handleMouseLeave}
        onClick={handleClick}
        sx={{
          width: currentWidth,
          height: '100%',
          flexShrink: 0,
          display: 'flex',
          flexDirection: 'column',
          boxSizing: 'border-box',
          transition: theme.transitions.create('width', {
            easing: theme.transitions.easing.sharp,
            duration: theme.transitions.duration.enteringScreen,
          }),
          overflowX: 'hidden',
          // Game UI styling
          bgcolor: 'var(--game-surface-dark, background.paper)',
          color: 'var(--game-text-primary, text.primary)',
          borderRight: position === 'left' ? '1px solid var(--game-border-subtle)' : 0,
          borderLeft: position === 'right' ? '1px solid var(--game-border-subtle)' : 0,
          position: 'relative',
          // Subtle inner glow
          boxShadow: position === 'left'
            ? 'inset -1px 0 15px rgba(0, 240, 255, 0.03)'
            : 'inset 1px 0 15px rgba(0, 240, 255, 0.03)',
          ...sx,
        }}
      >
        {content}
      </Box>
    </SidebarProvider>
  );
};
