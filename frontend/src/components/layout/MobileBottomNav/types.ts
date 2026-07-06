import { ReactNode } from 'react'
/**
 * MobileBottomNav Types
 * 
 * Type definitions for mobile bottom navigation component
 */



export interface MobileNavItem {
  label: string;
  icon: ReactNode;
  groupKey: string;
  items: MobileNavSubItem[];
  /**
   * When true, render this item as the prominent center action (e.g., Chat)
   * that visually protrudes above the top border of the dock.
   */
  isPrimaryAction?: boolean;
}

export interface MobileNavSubItem {
  text: string;
  /**
   * Optional description shown in fly-up menus (mirrors BlockMenuItem description).
   */
  description?: string;
  icon: ReactNode;
  path: string;
  onClick?: (e: React.MouseEvent) => void;
  disabled?: boolean;
  badge?: number;
  comingSoon?: boolean;
  adminOnly?: boolean;
  superadminOnly?: boolean;
}

export interface MobileBottomNavProps {
  /**
   * Array of navigation groups to display
   */
  items: MobileNavItem[];

  /**
   * Current active path
   */
  activePath?: string;

  /**
   * User role for RBAC filtering
   */
  userRole?: string;

  /**
   * Custom styles
   */
  sx?: object;

  /**
   * Whether to render an in-flow spacer element that prevents content from being
   * hidden behind the fixed bottom nav. Useful in simple page layouts.
   *
   * In fixed-height shell layouts (e.g., nested scroll containers), prefer
   * includeSpacer=false and apply padding to the scroll container instead.
   */
  includeSpacer?: boolean;

  /**
   * Custom React node to render in the fly-up drawer when the primary action
   * (isPrimaryAction=true) is clicked. If not provided, uses standard FlyUpMenu.
   * This enables rendering chat launchers or other specialized content.
   */
  primaryActionContent?: ReactNode;

  /**
   * Callback fired when the primary action drawer should close.
   * Required when primaryActionContent is provided.
   */
  onPrimaryActionClose?: () => void;

  /**
   * Whether the primary action drawer is currently open.
   * Controlled externally when primaryActionContent is provided.
   */
  primaryActionOpen?: boolean;
}

export interface FlyUpMenuProps {
  /**
   * Whether the menu is open
   */
  open: boolean;
  
  /**
   * Close handler
   */
  onClose: () => void;
  
  /**
   * Menu title
   */
  title: string;
  
  /**
   * Menu icon
   */
  icon: ReactNode;
  
  /**
   * Menu items to display
   */
  items: MobileNavSubItem[];
  
  /**
   * Current active path
   */
  activePath?: string;
  
  /**
   * User role for filtering
   */
  userRole?: string;
}
