import type { CostMetrics } from '../../types/platformMetrics'
import { formatMetricDisplay } from '../../types/platformMetrics'

export function isPublicCostAvailable(costs?: CostMetrics | null): boolean {
  if (!costs) return false
  if (costs.available === false) return false
  return costs.trackedUsd24h != null || costs.trackedUsd7d != null
}

export function formatTrackedSpend24h(costs?: CostMetrics | null): string {
  if (!isPublicCostAvailable(costs)) return '—'
  return formatMetricDisplay(costs?.trackedUsd24h, 'currency_usd')
}

export function formatTrackedSpend7d(costs?: CostMetrics | null): string {
  if (!isPublicCostAvailable(costs)) return '—'
  return formatMetricDisplay(costs?.trackedUsd7d, 'currency_usd')
}

export function publicSpendHelperText(costs?: CostMetrics | null): string {
  if (!isPublicCostAvailable(costs)) return 'Cost ledger unavailable'
  const parts: string[] = []
  if (costs?.trackedUsd7d != null) {
    parts.push(`${formatMetricDisplay(costs.trackedUsd7d, 'currency_usd')} tracked (7d)`)
  }
  if (costs?.recordCount24h != null) {
    parts.push(`${costs.recordCount24h.toLocaleString()} ledger rows`)
  }
  return parts.join(' · ') || 'Tracked provider spend from the cost ledger'
}
