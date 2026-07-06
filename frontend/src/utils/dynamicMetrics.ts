/**
 * Dynamic metric selection for scoreboards.
 *
 * Scoreboards surface "what's interesting right now" rather than a fixed
 * tile list. This util takes a pool of candidate metrics, drops the zeroed
 * ones, and picks a top-N with category diversity so the user sees a
 * meaningful spread (e.g. one engagement number, one content number, one
 * automation number) rather than five conversation-related cards in a row.
 */

import type { ReactNode } from 'react'

export type MetricCategory =
  | 'engagement'
  | 'automation'
  | 'content'
  | 'social'
  | 'infrastructure'
  | 'cost'
  | 'memory'
  | 'reach'
  | 'other'

export interface MetricCandidate {
  /** Stable key — used for React reconciliation and as the metric id */
  key: string
  /** Display label */
  label: string
  /** Numeric value used for ranking. 0 or null → metric is filtered out. */
  value: number | null | undefined
  /** Optional pre-formatted display string (e.g. "$1.2K", "98.7%"). */
  displayValue?: string | number
  /** Suffix appended to the number when no displayValue is set (e.g. "ms", "tokens"). */
  suffix?: string
  /** Optional tooltip text. */
  tooltip?: string
  /** Category for diversity bucketing. */
  category: MetricCategory
  /** Game token (e.g. "var(--game-success)") used as the card's glow color. */
  glowColor?: string
  /** Optional leading icon. */
  icon?: ReactNode
  /**
   * Optional weight multiplier when ranking. Defaults to 1.
   * Useful when a category should be biased up/down — e.g. cost is
   * higher-signal than a raw count and warrants a 1.5x weight.
   */
  weight?: number
}

export interface SelectMetricsOptions {
  /** Total cards to return. */
  count: number
  /**
   * If true (default), prefer one card per category before doubling up on
   * any single category. With 6 cards across 4 categories, expect each
   * category to appear at least once before any category gets two.
   */
  categoryDiversity?: boolean
  /**
   * Minimum value a metric must have to be considered. Defaults to 0
   * (any non-null, non-zero metric qualifies). Raise this when zero-ish
   * numbers are noise.
   */
  minValue?: number
}

/**
 * Score a candidate. Higher is more interesting. Currently just
 * (value * weight); we keep this isolated so we can swap in a smarter
 * heuristic later (delta vs prior period, percentile rank, etc.) without
 * touching callers.
 */
function scoreCandidate(candidate: MetricCandidate): number {
  const value = Number(candidate.value ?? 0)
  const weight = candidate.weight ?? 1
  return value * weight
}

/**
 * Pick the top-N most interesting metrics from a candidate pool with
 * category diversity.
 *
 * Algorithm:
 * 1. Drop metrics with null / undefined / below-threshold values.
 * 2. Sort remaining by `scoreCandidate` descending.
 * 3. If `categoryDiversity` is on (default), greedily pick the highest-scored
 *    metric from each unseen category until either we hit `count` or run out
 *    of new categories — then fall through and fill remaining slots with the
 *    next-highest-scored metrics regardless of category.
 *
 * Always returns at most `count` items. May return fewer if the pool is
 * sparse.
 */
export function selectTopMetrics(
  candidates: MetricCandidate[],
  options: SelectMetricsOptions,
): MetricCandidate[] {
  const { count, categoryDiversity = true, minValue = 0 } = options

  if (count <= 0) return []

  const eligible = candidates
    .filter((c) => {
      const v = Number(c.value ?? 0)
      return Number.isFinite(v) && v > minValue
    })
    .sort((a, b) => scoreCandidate(b) - scoreCandidate(a))

  if (!categoryDiversity) {
    return eligible.slice(0, count)
  }

  const picked: MetricCandidate[] = []
  const seenCategories = new Set<MetricCategory>()

  // First pass: one per category, in score order.
  for (const c of eligible) {
    if (picked.length >= count) break
    if (!seenCategories.has(c.category)) {
      picked.push(c)
      seenCategories.add(c.category)
    }
  }

  // Second pass: fill any remaining slots with next-highest regardless of category.
  if (picked.length < count) {
    const pickedKeys = new Set(picked.map((p) => p.key))
    for (const c of eligible) {
      if (picked.length >= count) break
      if (!pickedKeys.has(c.key)) {
        picked.push(c)
      }
    }
  }

  return picked
}

/**
 * Helper: shape a snapshot's number/cost into a candidate.
 * Returns null when the value is missing / zero so callers can `.filter(Boolean)`.
 */
export function candidate(
  partial: Omit<MetricCandidate, 'value'> & { value: number | null | undefined },
): MetricCandidate | null {
  if (partial.value == null || Number(partial.value) === 0) return null
  return partial as MetricCandidate
}
