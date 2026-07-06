import { useCallback, useEffect, useState } from 'react'
/**
 * useActivityViewMode Hook
 *
 * Manages activity view mode state with localStorage persistence.
 */



export type ActivityViewMode = 'feed' | 'table'

const STORAGE_KEY = 'activity-view-mode'

export interface UseActivityViewModeReturn {
  viewMode: ActivityViewMode
  setViewMode: (mode: ActivityViewMode) => void
  toggleViewMode: () => void
}

/**
 * Hook for managing activity view mode with localStorage persistence.
 */
export function useActivityViewMode(
  defaultMode: ActivityViewMode = 'feed'
): UseActivityViewModeReturn {
  const [viewMode, setViewModeState] = useState<ActivityViewMode>(() => {
    // Try to load from localStorage on initial mount
    if (typeof window !== 'undefined') {
      const stored = localStorage.getItem(STORAGE_KEY)
      if (stored === 'feed' || stored === 'table') {
        return stored
      }
    }
    return defaultMode
  })

  // Persist to localStorage when viewMode changes
  useEffect(() => {
    if (typeof window !== 'undefined') {
      localStorage.setItem(STORAGE_KEY, viewMode)
    }
  }, [viewMode])

  const setViewMode = useCallback((mode: ActivityViewMode) => {
    setViewModeState(mode)
  }, [])

  const toggleViewMode = useCallback(() => {
    setViewModeState((prev) => (prev === 'feed' ? 'table' : 'feed'))
  }, [])

  return {
    viewMode,
    setViewMode,
    toggleViewMode,
  }
}

export default useActivityViewMode
