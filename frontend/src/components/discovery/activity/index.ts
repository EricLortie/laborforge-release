
/**
 * Activity View Module
 *
 * Public exports for the redesigned activity experience.
 */

// Main orchestrator
export { ActivityView } from './ActivityView'
export type { ActivityViewProps } from './ActivityView'

// Components
export { ActivityViewToggle } from './components/ActivityViewToggle'
export { ActivityFilters } from './components/ActivityFilters'
export { ActivityTimeGroup } from './components/ActivityTimeGroup'
export { ActivityFeedCard } from './components/ActivityFeedCard'
export { ActivityTableView } from './components/ActivityTableView'
export { ActivitySummaryBand } from './components/ActivitySummaryBand'
export { ActivityAgentHighlights } from './components/ActivityAgentHighlights'
export { ActivityRefreshIndicator } from './components/ActivityRefreshIndicator'

// Hooks
export { useActivityViewMode } from './hooks/useActivityViewMode'
export type { ActivityViewMode, UseActivityViewModeReturn } from './hooks/useActivityViewMode'
export { useActivityTimeGroups } from './hooks/useActivityTimeGroups'
export { useActivityStats } from './hooks/useActivityStats'
export { useActivityExpansion } from './hooks/useActivityExpansion'

// Utilities
export * from './utils/timeGrouping'
export * from './utils/activityStats'
