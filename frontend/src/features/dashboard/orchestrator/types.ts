import type { DashboardScopeState } from '../hooks/useDashboardScope'
/**
 * Dashboard Orchestrator Types
 *
 * Shared types for dashboard panels and components.
 */



/**
 * Standard props passed to all dashboard panel components.
 */
export interface PanelProps {
  /** Dashboard data payload */
  data: Record<string, any>
  /** Current dashboard scope (platform/ecosystem, time range, density) */
  scope: DashboardScopeState
  /** Loading state */
  isLoading?: boolean
  /** Whether the current user is a superuser */
  isSuperuser?: boolean
  /** Refresh callback */
  onRefresh?: () => void
}
