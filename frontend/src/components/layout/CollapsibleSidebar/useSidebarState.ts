import { useEffect, useState } from 'react'
import type { UseSidebarStateProps, UseSidebarStateReturn } from './types'
/**
 * useSidebarState Hook
 * 
 * Manages sidebar collapse state with localStorage persistence.
 */



/**
 * Custom hook for managing sidebar collapse state
 * 
 * Features:
 * - Persistent state via localStorage
 * - Temporary state changes (no persistence) for menu interactions
 * - Hover state management
 * - Automatic state synchronization
 * 
 * @param props - Hook configuration
 * @returns Sidebar state and setters
 */
export const useSidebarState = ({
  defaultCollapsed,
  persistState,
  storageKey,
}: UseSidebarStateProps): UseSidebarStateReturn => {
  /**
   * Load initial state from localStorage if persistence is enabled
   */
  const getInitialState = (): boolean => {
    if (!persistState) {
      return defaultCollapsed;
    }
    
    try {
      const stored = localStorage.getItem(storageKey);
      if (stored !== null) {
        return JSON.parse(stored);
      }
    } catch (error) {
      console.warn(`Failed to load sidebar state from localStorage: ${error}`);
    }
    
    return defaultCollapsed;
  };
  
  // Collapsed state (visual state)
  const [collapsed, setCollapsedState] = useState<boolean>(getInitialState);
  
  // Hover state (for peek behavior)
  const [isHovering, setIsHovering] = useState<boolean>(false);
  
  /**
   * Set collapsed state AND persist to localStorage
   * Use this for explicit toggle button clicks
   */
  const setCollapsed = (value: boolean): void => {
    setCollapsedState(value);
    
    if (persistState) {
      try {
        localStorage.setItem(storageKey, JSON.stringify(value));
      } catch (error) {
        console.warn(`Failed to save sidebar state to localStorage: ${error}`);
      }
    }
  };
  
  /**
   * Set collapsed state WITHOUT persisting to localStorage
   * Use this for temporary expansions (e.g., clicking a menu item)
   */
  const setCollapsedTemporary = (value: boolean): void => {
    setCollapsedState(value);
    // No localStorage update - this is a temporary state change
  };
  
  /**
   * Sync state with localStorage changes from other tabs/windows
   */
  useEffect(() => {
    if (!persistState) return;
    
    const handleStorageChange = (event: StorageEvent) => {
      if (event.key === storageKey && event.newValue !== null) {
        try {
          const newValue = JSON.parse(event.newValue);
          setCollapsedState(newValue);
        } catch (error) {
          console.warn(`Failed to parse sidebar state from storage event: ${error}`);
        }
      }
    };
    
    window.addEventListener('storage', handleStorageChange);
    
    return () => {
      window.removeEventListener('storage', handleStorageChange);
    };
  }, [persistState, storageKey]);
  
  return {
    collapsed,
    setCollapsed,
    setCollapsedTemporary,
    isHovering,
    setIsHovering,
  };
};
