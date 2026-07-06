import React, { createContext, useCallback, useContext, useState } from 'react'
/**
 * SidebarOffsetContext
 * 
 * Provides the current width of the main sidebar so child/nested sidebars
 * can position themselves correctly (e.g., settings sidebar next to main sidebar)
 */



interface SidebarOffsetContextValue {
  /**
   * Current width of the main sidebar in pixels
   */
  mainSidebarWidth: number;

  /**
   * Current visible width of the main sidebar in pixels.
   *
   * This differs from mainSidebarWidth when the main sidebar uses hover-peek:
   * the app reserves only the collapsed width (mainSidebarWidth), but the sidebar
   * can temporarily expand and visually overlap adjacent UI.
   *
   * Secondary sidebars (e.g., Settings sidebar) should typically use this value
   * for leftOffset so they don't sit underneath the expanded main sidebar.
   */
  mainSidebarVisibleWidth: number;
  
  /**
   * Update the main sidebar width
   */
  setMainSidebarWidth: (width: number) => void;

  /**
   * Update the main sidebar visible width
   */
  setMainSidebarVisibleWidth: (width: number) => void;
}

const SidebarOffsetContext = createContext<SidebarOffsetContextValue>({
  mainSidebarWidth: 0,
  mainSidebarVisibleWidth: 0,
  setMainSidebarWidth: () => {},
  setMainSidebarVisibleWidth: () => {},
});

export const useSidebarOffset = () => useContext(SidebarOffsetContext);

export const SidebarOffsetProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [mainSidebarWidth, setMainSidebarWidth] = useState(0);
  const [mainSidebarVisibleWidth, setMainSidebarVisibleWidth] = useState(0);

  const updateMainSidebarWidth = useCallback((width: number) => {
    setMainSidebarWidth(width);
  }, []);

  const updateMainSidebarVisibleWidth = useCallback((width: number) => {
    setMainSidebarVisibleWidth(width);
  }, []);

  return (
    <SidebarOffsetContext.Provider value={{ 
      mainSidebarWidth, 
      mainSidebarVisibleWidth,
      setMainSidebarWidth: updateMainSidebarWidth,
      setMainSidebarVisibleWidth: updateMainSidebarVisibleWidth,
    }}>
      {children}
    </SidebarOffsetContext.Provider>
  );
};

