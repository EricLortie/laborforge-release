
/**
 * CollapsibleSidebar Module
 * 
 * Exports all components and types for the collapsible sidebar system.
 */

export { CollapsibleSidebar } from './CollapsibleSidebar';
export { SidebarMenuItem } from './SidebarMenuItem';
export { SidebarMenuGroup } from './SidebarMenuGroup';
export { SidebarToggleButton } from './SidebarToggleButton';
export { useSidebarState } from './useSidebarState';
export { useSidebarContext, SidebarProvider } from './SidebarContext';

export type {
  CollapsibleSidebarProps,
  SidebarMenuItemProps,
  SidebarMenuGroupProps,
  SidebarToggleButtonProps,
  SidebarPosition,
  SidebarVariant,
  SidebarPositioning,
  UseSidebarStateProps,
  UseSidebarStateReturn,
} from './types';
