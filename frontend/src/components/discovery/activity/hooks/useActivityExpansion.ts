import { useCallback, useState } from 'react'
/**
 * useActivityExpansion Hook
 *
 * Tracks which activity items are expanded in feed view.
 */



export interface UseActivityExpansionReturn {
  expandedIds: Set<number>
  isExpanded: (id: number) => boolean
  toggleExpanded: (id: number) => void
  expandAll: (ids: number[]) => void
  collapseAll: () => void
}

/**
 * Hook for managing expanded state of activity cards.
 */
export function useActivityExpansion(): UseActivityExpansionReturn {
  const [expandedIds, setExpandedIds] = useState<Set<number>>(new Set())

  const isExpanded = useCallback(
    (id: number) => expandedIds.has(id),
    [expandedIds]
  )

  const toggleExpanded = useCallback((id: number) => {
    setExpandedIds((prev) => {
      const next = new Set(prev)
      if (next.has(id)) {
        next.delete(id)
      } else {
        next.add(id)
      }
      return next
    })
  }, [])

  const expandAll = useCallback((ids: number[]) => {
    setExpandedIds(new Set(ids))
  }, [])

  const collapseAll = useCallback(() => {
    setExpandedIds(new Set())
  }, [])

  return {
    expandedIds,
    isExpanded,
    toggleExpanded,
    expandAll,
    collapseAll,
  }
}

export default useActivityExpansion
