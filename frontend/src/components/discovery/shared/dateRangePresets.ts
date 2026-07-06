/**
 * Surface-agnostic date-range preset kernel — the shared core of the
 * datetime-first index control (`docs/architecture/INDEX_CONTROLS_DESIGN.md`).
 *
 * The presets and the (pure) date math live here so every surface renders the
 * *same* windows and computes bounds identically. What differs per surface is
 * only the **param names** the bound maps to:
 *
 * - discover content → `date_from` / `date_to`   (see useDiscoverDateRange)
 * - public activity  → `start_date` / `end_date` (see ActivityFilters)
 *
 * Each surface owns that mapping; this module stays neutral.
 */

export interface DateRangePreset {
  /** Selection/URL token. The empty string is "all time" (no bound). */
  value: string
  /** Chip label. */
  label: string
  /** Window length in days, or `null` for all-time. */
  days: number | null
}

/** Preset chips offered by default. "All time" first so it reads as the base state. */
export const DATE_RANGE_PRESETS: DateRangePreset[] = [
  { value: '', label: 'All time', days: null },
  { value: '7d', label: '7 days', days: 7 },
  { value: '30d', label: '30 days', days: 30 },
  { value: '90d', label: '90 days', days: 90 },
]

const PRESET_DAYS: Record<string, number> = { '7d': 7, '30d': 30, '90d': 90 }

/** Window length in days for a token, or `null` for all-time / unknown tokens. */
export function presetDays(token: string): number | null {
  return PRESET_DAYS[token] ?? null
}

/**
 * ISO date (`YYYY-MM-DD`, UTC) `days` before `now`. Pure — `now` is injected so
 * the mapping is deterministic and unit-testable.
 */
export function isoDaysAgo(days: number, now: Date): string {
  const ms = now.getTime() - days * 24 * 60 * 60 * 1000
  return new Date(ms).toISOString().slice(0, 10)
}

/**
 * Lower-bound ISO date for a preset token, or `undefined` for all-time /
 * unknown tokens. This is the single value a preset window contributes —
 * "since N days ago, up to now". Pure.
 */
export function presetLowerBound(token: string, now: Date): string | undefined {
  const days = presetDays(token)
  if (!days) return undefined
  return isoDaysAgo(days, now)
}

/**
 * Best-effort reverse map: given an absolute lower-bound date (whatever a
 * surface currently has applied), return the preset token whose window starts
 * on that date relative to `now`, or `''` (no preset / custom range).
 *
 * Robust where the lower bound is session-local (e.g. activity params reset on
 * reload), which is why activity can derive its active chip from `start_date`
 * without storing a token. A bound that doesn't line up with any preset (a
 * hand-set custom range) simply highlights nothing — the graceful default.
 */
export function presetForLowerBound(lowerBound: string | undefined, now: Date): string {
  if (!lowerBound) return ''
  const datePart = lowerBound.slice(0, 10)
  for (const preset of DATE_RANGE_PRESETS) {
    if (preset.days !== null && isoDaysAgo(preset.days, now) === datePart) {
      return preset.value
    }
  }
  return ''
}
