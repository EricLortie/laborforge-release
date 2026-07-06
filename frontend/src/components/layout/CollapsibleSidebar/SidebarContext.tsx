import React, { createContext, useContext } from 'react'
/**
 * SidebarContext
 * 
 * React context for sharing sidebar collapse state with child components.
 */



interface SidebarContextValue {
  collapsed: boolean;
  isHovering: boolean;
  /** Set collapsed state and persist to localStorage */
  setCollapsed?: (collapsed: boolean) => void;
  /** Set collapsed state temporarily (does NOT persist) */
  setCollapsedTemporary?: (collapsed: boolean) => void;
}

const SidebarContext = createContext<SidebarContextValue | undefined>(undefined);

export const SidebarProvider: React.FC<{
  value: SidebarContextValue;
  children: React.ReactNode;
}> = ({ value, children }) => {
  return (
    <SidebarContext.Provider value={value}>
      {children}
    </SidebarContext.Provider>
  );
};

/**
 * Hook to access sidebar context
 * 
 * @throws Error if used outside of SidebarProvider
 */
export const useSidebarContext = (): SidebarContextValue => {
  const context = useContext(SidebarContext);
  if (context === undefined) {
    throw new Error('useSidebarContext must be used within a CollapsibleSidebar');
  }
  return context;
};

/**
 * Optional variant for cases where a component can render both inside and outside a CollapsibleSidebar.
 * Returns `null` when no SidebarProvider is present.
 */
export const useSidebarContextOptional = (): SidebarContextValue | null => {
  const context = useContext(SidebarContext);
  return context ?? null;
};
