
/**
 * Formatting Utilities
 * 
 * Common formatters for dashboard metrics and values.
 */

/**
 * Format a number with thousands separators. Treats null/undefined as 0,
 * which is the right behaviour for metrics where "no data" still means the
 * underlying count IS zero — e.g. "0 failures" reads positively.
 */
export function formatNumber(value: number | undefined | null): string {
  if (value === undefined || value === null) {
    return '0'
  }
  return new Intl.NumberFormat().format(value)
}

/**
 * Format a metric count that prefers an em-dash ("—") for the empty state.
 *
 * Use this for metrics where rendering "0" reads as "the feature is
 * broken / disabled" rather than "you have not done anything yet" — see
 * `docs/reports/FRONTEND_AUDIT_2026_06_04.md` finding #18. Examples:
 * Memories, Content Engagement, Agent Mentions. Tasks Failed should keep
 * `formatNumber` because there 0 is good news.
 *
 * Returns "—" (U+2014) for `0` / `null` / `undefined` and the
 * locale-formatted number otherwise.
 */
const METRIC_EMPTY_PLACEHOLDER = '—'

export function formatMetricCount(value: number | undefined | null): string {
  if (value === undefined || value === null || value === 0) {
    return METRIC_EMPTY_PLACEHOLDER
  }
  return new Intl.NumberFormat().format(value)
}

/**
 * Format a value as currency (USD)
 */
export function formatCurrency(value: number | undefined | null): string {
  if (value === undefined || value === null) {
    return '$0.00'
  }
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD'
  }).format(value)
}

/**
 * Format a value as percentage
 */
export function formatPercentage(value: number | undefined | null): string {
  if (value === undefined || value === null) {
    return '0%'
  }
  
  // If value is already in percentage format (0-100), use as is
  // If value is in decimal format (0-1), multiply by 100
  const percentValue = value > 1 ? value : value * 100
  
  return `${percentValue.toFixed(1)}%`
}

/**
 * Format duration in seconds as human-readable string
 */
export function formatDuration(seconds: number | undefined | null): string {
  if (seconds === undefined || seconds === null || seconds === 0) {
    return '0s'
  }
  
  if (seconds < 1) {
    return `${Math.round(seconds * 1000)}ms`
  }
  
  if (seconds < 60) {
    return `${seconds.toFixed(1)}s`
  }
  
  const minutes = Math.floor(seconds / 60)
  const remainingSeconds = seconds % 60
  
  if (minutes < 60) {
    return remainingSeconds > 0 
      ? `${minutes}m ${Math.round(remainingSeconds)}s`
      : `${minutes}m`
  }
  
  const hours = Math.floor(minutes / 60)
  const remainingMinutes = minutes % 60
  
  return remainingMinutes > 0
    ? `${hours}h ${remainingMinutes}m`
    : `${hours}h`
}

