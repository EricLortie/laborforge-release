import { useCallback, useEffect, useRef, useState } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
/**
 * useBlockMenuState Hook
 * 
 * Centralized state management for BlockMenu system
 * Ensures only one section is open at a time across all menu instances
 * Supports URL state sync, auto-open on active route, and persistence
 */



export interface BlockMenuStateOptions {
  /**
   * Whether to sync open section with URL query param
   * If true, uses ?menu=<sectionId> in URL
   */
  syncWithUrl?: boolean;
  
  /**
   * Whether to persist last opened section in localStorage
   */
  persist?: boolean;
  
  /**
   * Storage key for persistence
   */
  storageKey?: string;
  
  /**
   * Auto-open section containing active route
   */
  autoOpenActive?: boolean;

  /**
   * Known section ids for this menu. When provided, persisted or URL state
   * naming a section that no longer exists is treated as "nothing open" (and
   * removed from storage), so route auto-open keeps working after a menu
   * taxonomy change renames or removes sections.
   */
  validSectionIds?: string[];
}

export interface BlockMenuState {
  /**
   * Currently open section ID (null if all closed)
   */
  openSection: string | null;
  
  /**
   * Toggle a section (close if already open)
   */
  toggle: (sectionId: string) => void;
  
  /**
   * Check if a section is open
   */
  isOpen: (sectionId: string) => boolean;
  
  /**
   * Open a specific section (close others)
   */
  open: (sectionId: string) => void;
  
  /**
   * Close all sections
   */
  close: () => void;
  
  /**
   * Set which section contains the active route
   * This will auto-open it if autoOpenActive is true
   */
  setActiveSection: (sectionId: string | null) => void;
}

/**
 * Hook for managing BlockMenu state
 * 
 * Features:
 * - Only one section open at a time
 * - URL state sync for deep linking
 * - Auto-open section containing active route
 * - Optional persistence in localStorage
 * - Shared state across multiple menu instances
 * 
 * @example
 * ```tsx
 * const menuState = useBlockMenuState({
 *   syncWithUrl: true,
 *   autoOpenActive: true,
 *   persist: true,
 *   storageKey: 'main-menu-state'
 * });
 * 
 * <BlockMenu state={menuState} sections={sections} />
 * ```
 */
export function useBlockMenuState(options: BlockMenuStateOptions = {}): BlockMenuState {
  const {
    syncWithUrl = false,
    persist = false,
    storageKey = 'block-menu-state',
    autoOpenActive = true,
    validSectionIds,
  } = options;

  const isKnownSection = (sectionId: string): boolean =>
    !validSectionIds || validSectionIds.includes(sectionId);

  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  
  // Track active section (contains current route)
  const [activeSection, setActiveSection] = useState<string | null>(null);
  
  // Initialize state from URL, localStorage, or null
  const getInitialState = (): string | null => {
    // 1. Check URL first
    if (syncWithUrl) {
      const urlSection = searchParams.get('menu');
      if (urlSection && isKnownSection(urlSection)) return urlSection;
    }

    // 2. Check localStorage
    if (persist) {
      try {
        const stored = localStorage.getItem(storageKey);
        // Section ids are slugs. Older builds persisted a function's source text
        // here (see toggle), which blocked auto-open forever — drop anything else,
        // along with ids the current menu no longer defines.
        if (stored && /^[\w-]+$/.test(stored) && isKnownSection(stored)) return stored;
        if (stored) localStorage.removeItem(storageKey);
      } catch (e) {
        console.warn('Failed to read menu state from localStorage:', e);
      }
    }
    
    // 3. Default to null (all closed)
    return null;
  };

  const [openSection, setOpenSection] = useState<string | null>(getInitialState);

  /**
   * Update open section with side effects (URL, localStorage)
   */
  const updateOpenSection = useCallback((sectionId: string | null) => {
    setOpenSection(sectionId);

    // Sync with URL
    if (syncWithUrl) {
      if (sectionId) {
        searchParams.set('menu', sectionId);
      } else {
        searchParams.delete('menu');
      }
      setSearchParams(searchParams, { replace: true });
    }

    // Persist to localStorage
    if (persist) {
      try {
        if (sectionId) {
          localStorage.setItem(storageKey, sectionId);
        } else {
          localStorage.removeItem(storageKey);
        }
      } catch (e) {
        console.warn('Failed to persist menu state:', e);
      }
    }
  }, [syncWithUrl, persist, storageKey, searchParams, setSearchParams]);

  /**
   * Toggle a section (close if already open, open if closed)
   */
  const toggle = useCallback((sectionId: string) => {
    // updateOpenSection persists its argument verbatim (localStorage / URL), so it
    // must receive a resolved value — never a functional updater.
    updateOpenSection(openSection === sectionId ? null : sectionId);
  }, [openSection, updateOpenSection]);

  /**
   * Check if a section is currently open
   */
  const isOpen = useCallback((sectionId: string): boolean => {
    return openSection === sectionId;
  }, [openSection]);

  /**
   * Open a specific section (close others)
   */
  const open = useCallback((sectionId: string) => {
    updateOpenSection(sectionId);
  }, [updateOpenSection]);

  /**
   * Close all sections
   */
  const close = useCallback(() => {
    updateOpenSection(null);
  }, [updateOpenSection]);

  /**
   * Auto-open active section when route changes
   */
  useEffect(() => {
    if (autoOpenActive && activeSection) {
      // Only auto-open if no section is currently open
      // This prevents closing a section the user explicitly opened
      if (openSection === null) {
        updateOpenSection(activeSection);
      }
    }
  }, [activeSection, autoOpenActive, openSection, updateOpenSection]);

  /**
   * Sync with URL on mount/navigation
   */
  useEffect(() => {
    if (syncWithUrl) {
      const urlSection = searchParams.get('menu');
      if (
        urlSection &&
        urlSection !== openSection &&
        (!validSectionIds || validSectionIds.includes(urlSection))
      ) {
        setOpenSection(urlSection);
      }
    }
  }, [location.pathname, searchParams, syncWithUrl, openSection]);

  return {
    openSection,
    toggle,
    isOpen,
    open,
    close,
    setActiveSection,
  };
}

