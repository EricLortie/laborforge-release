import { SxProps, Theme } from '@mui/material'
/**
 * CollapsibleSidebar Types
 * 
 * Type definitions for the collapsible sidebar component system.
 */



/**
 * Position of the sidebar
 */
export type SidebarPosition = 'left' | 'right';

/**
 * Variant of the sidebar
 */
export type SidebarVariant = 'permanent' | 'temporary';

/**
 * Positioning mode of the sidebar
 */
export type SidebarPositioning = 'fixed' | 'relative';

/**
 * Props for the main CollapsibleSidebar component
 */
export interface CollapsibleSidebarProps {
  /** Expanded width in pixels */
  width?: number;
  
  /** Collapsed width in pixels */
  collapsedWidth?: number;
  
  /** Initial collapsed state */
  defaultCollapsed?: boolean;
  
  /** Force collapsed state (overrides user preference when true) */
  forceCollapsed?: boolean;

  /** Force expanded (non-collapsed) state while true (does not overwrite persisted user preference). */
  forceExpanded?: boolean;
  
  /** Position of the sidebar */
  position?: SidebarPosition;
  
  /** Optional header content */
  header?: React.ReactNode;
  
  /** Optional footer content */
  footer?: React.ReactNode;
  
  /** Main content */
  children: React.ReactNode;
  
  /** Persist collapse state to localStorage */
  persistState?: boolean;
  
  /** localStorage key for persistence */
  storageKey?: string;
  
  /** Whether the sidebar can be collapsed */
  collapsible?: boolean;
  
  /** Drawer variant */
  variant?: SidebarVariant;
  
  /** Positioning mode: 'fixed' for viewport-edge sidebars, 'relative' for nested sidebars */
  positioning?: SidebarPositioning;
  
  /** Material-UI elevation */
  elevation?: number;
  
  /** Custom styles */
  sx?: SxProps<Theme>;
  
  /** Callback when collapse state changes */
  onCollapseChange?: (collapsed: boolean) => void;
  
  /** Callback when hover state changes */
  onHover?: (hovering: boolean) => void;
  
  /** Auto-expand on interaction (clicks, focus) */
  autoExpandOnInteraction?: boolean;

  /** Temporarily expand on hover when collapsed (peek behavior) */
  hoverPeek?: boolean;
  
  /** Left offset in pixels (for nested sidebars that should appear after main sidebar) */
  leftOffset?: number;

  /** Top offset in pixels for fixed positioning — starts the sidebar below a full-width
   *  top element (e.g. a sitewide banner) instead of overlapping it. Default 0. */
  topOffset?: number;

  /** Whether this is the main sidebar (reports its width to context) */
  isMainSidebar?: boolean;

  /** Disable content area scrolling (use when children handle their own scrolling, e.g., chat) */
  disableContentScroll?: boolean;
}

/**
 * Props for the useSidebarState hook
 */
export interface UseSidebarStateProps {
  /** Initial collapsed state */
  defaultCollapsed: boolean;
  
  /** Whether to persist state */
  persistState: boolean;
  
  /** localStorage key */
  storageKey: string;
}

/**
 * Return type for useSidebarState hook
 */
export interface UseSidebarStateReturn {
  /** Current collapsed state */
  collapsed: boolean;
  
  /** Function to set collapsed state (persists to localStorage) */
  setCollapsed: (value: boolean) => void;
  
  /** Function to set collapsed state temporarily (does NOT persist) */
  setCollapsedTemporary: (value: boolean) => void;
  
  /** Current hovering state */
  isHovering: boolean;
  
  /** Function to set hovering state */
  setIsHovering: (value: boolean) => void;
}

/**
 * Props for SidebarMenuItem component
 */
export interface SidebarMenuItemProps {
  /** Display text */
  text: string;
  
  /** Icon element */
  icon: React.ReactNode;
  
  /** Navigation path */
  path: string;
  
  /** Whether sidebar is collapsed */
  collapsed: boolean;
  
  /** Click handler */
  onClick?: () => void;
  
  /** Whether item is disabled */
  disabled?: boolean;
  
  /** Badge count */
  badge?: number;
  
  /** Whether item is coming soon */
  comingSoon?: boolean;
}

/**
 * Props for SidebarMenuGroup component
 */
export interface SidebarMenuGroupProps {
  /** Group title */
  title: string;
  
  /** Group icon */
  icon: React.ReactNode;
  
  /** Group items */
  items: SidebarMenuItemProps[];
  
  /** Whether sidebar is collapsed */
  collapsed: boolean;
  
  /** Whether group is initially expanded */
  defaultExpanded?: boolean;
  
  /** Group key for state management */
  groupKey: string;
}

/**
 * Props for SidebarToggleButton component
 */
export interface SidebarToggleButtonProps {
  /** Whether sidebar is collapsed */
  collapsed: boolean;
  
  /** Position of the sidebar */
  position: SidebarPosition;
  
  /** Click handler */
  onClick: () => void;
}
