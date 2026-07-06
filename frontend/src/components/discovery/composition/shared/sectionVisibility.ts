import type { DiscoveryCardLayoutMode } from '../../shell'
import type { StatItem } from '../../shared'
import { filterVisibleStatItems } from '../../shared'

/**
 * Whether an optional stats/metrics panel should render (with optional grid placeholder).
 */
export function shouldShowStatsPanel(
  items: StatItem[],
  layoutMode: DiscoveryCardLayoutMode,
  hasOtherContent = false
): { show: boolean; showPlaceholder: boolean } {
  const visible = filterVisibleStatItems(items)
  if (visible.length > 0 || hasOtherContent) {
    return { show: true, showPlaceholder: false }
  }
  if (layoutMode === 'grid') {
    return { show: true, showPlaceholder: true }
  }
  return { show: false, showPlaceholder: false }
}

/**
 * Include a body section in the ordered list when visible, or when grid mode needs a placeholder.
 */
export function sectionIncluded(
  visible: boolean,
  layoutMode: DiscoveryCardLayoutMode,
  placeholderInGrid = true
): boolean {
  if (visible) return true
  return layoutMode === 'grid' && placeholderInGrid
}
