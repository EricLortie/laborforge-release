import { useCallback } from 'react'

import { useDiscoverUrlState } from '../../discover/useDiscoverUrlState'
import {
  DATE_RANGE_PRESETS,
  type DateRangePreset,
  presetDays,
  presetLowerBound,
} from './dateRangePresets'

/**
 * Standardized wiring for a discover index page's "date range" filter — the
 * datetime-first slice of the index-control system
 * (see `docs/architecture/INDEX_CONTROLS_DESIGN.md`).
 *
 * Sibling to {@link useDiscoverSortTabs}: this hook owns one URL query param
 * (`range`, a preset token like `7d`) and translates it into the discover API's
 * `date_from` / `date_to` parameters. Like the sort-tab hook it resets
 * pagination when the range changes so a new window starts at page 1.
 *
 * The preset definitions and date math come from the surface-agnostic
 * {@link ./dateRangePresets} kernel; this hook supplies only the discover URL
 * binding and the `date_from`/`date_to` param mapping. (The activity surface
 * reuses the same kernel but maps to `start_date`/`end_date`.)
 *
 * ## Why a preset *token* and not explicit `from`/`to` dates in the URL
 *
 * "Last 7 days" is a *relative* window. Storing the token (`?range=7d`) keeps
 * a shared link meaning "the 7 days ending now" for whoever opens it, and makes
 * chip-highlighting trivially correct (no day-boundary drift between the stored
 * absolute date and today−N). The absolute `date_from`/`date_to` the backend
 * wants are computed at fetch time from the token. Explicit `from`/`to` URL keys
 * are reserved for the future custom-range picker (the `urlFrom`/`urlTo` part of
 * the design's `date-range` control kind).
 *
 * @example
 * const { activePreset, setPreset, apiParams, presets } = useDiscoverDateRange()
 * // <GameDateRangeFilter presets={presets} value={activePreset} onChange={setPreset} />
 * useDiscoverContent({ ...otherParams, ...apiParams })
 */

// Re-exported for back-compat with existing importers/tests.
export { DATE_RANGE_PRESETS, isoDaysAgo } from './dateRangePresets'
export type { DateRangePreset } from './dateRangePresets'

/**
 * API params (`date_from` / `date_to`) for a preset token. Unknown or empty
 * tokens yield `{}` (all time — no bound). Pure; `now` injected for testing.
 */
export function dateRangeApiParams(
  rangeToken: string,
  now: Date,
): { date_from?: string; date_to?: string } {
  const from = presetLowerBound(rangeToken, now)
  // Only a lower bound: preset windows are "since N days ago, up to now".
  return from ? { date_from: from } : {}
}

export interface UseDiscoverDateRangeResult {
  /** The active preset token (`''` when no/unknown range is set). */
  activePreset: string
  /** Select a preset (or `''` to clear). Resets pagination. */
  setPreset: (value: string) => void
  /** `{ date_from?, date_to? }` to spread into the list-query params. */
  apiParams: { date_from?: string; date_to?: string }
  /** The preset definitions, for rendering the control. */
  presets: DateRangePreset[]
}

export function useDiscoverDateRange(
  opts: { paramKey?: string } = {},
): UseDiscoverDateRangeResult {
  const { getString, setValues } = useDiscoverUrlState()
  const paramKey = opts.paramKey ?? 'range'

  // Normalize: an unknown token (hand-edited URL, retired preset) reads as
  // "all time" rather than silently filtering on a bound nothing maps to.
  const raw = getString(paramKey, '')
  const activePreset = presetDays(raw) !== null ? raw : ''

  const setPreset = useCallback(
    (next: string) =>
      setValues({ [paramKey]: presetDays(next) !== null ? next : undefined, page: undefined }),
    [setValues, paramKey],
  )

  // `new Date()` resolves to a stable ISO *date* within a UTC day, so the
  // derived `date_from` string — and therefore the React Query key — is stable
  // across renders and won't churn refetches.
  const apiParams = dateRangeApiParams(activePreset, new Date())

  return { activePreset, setPreset, apiParams, presets: DATE_RANGE_PRESETS }
}

export default useDiscoverDateRange
