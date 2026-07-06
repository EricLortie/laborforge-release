import { useCallback } from 'react'

import { useDiscoverUrlState } from '../../discover/useDiscoverUrlState'

/**
 * Standardized wiring for a discover index page's "sort tabs"
 * (Featured / Popular / Recent / A–Z / …).
 *
 * Replaces the `activeTab` → `tabConfig` → `handleTabChange` block that was
 * copy-pasted across the ecosystems, agents, and jobs index pages. Each page
 * still supplies its own tab→config map — the configs legitimately differ
 * (`sortBy`, plus flags like `memberOnly` / `featuredOnly`) — while this hook
 * owns the shared mechanics: reading/writing the `tab` query param (via
 * {@link useDiscoverUrlState}) and the change handler (which also resets
 * pagination so a new sort starts at page 1).
 *
 * Tab visibility/auth-gating stays with `GameDiscoverHeader`, which already
 * filters `requiresAuth` tabs — so pages keep passing their `tabs` array
 * straight to the header (compose it from {@link SORT_TAB} presets).
 *
 * @example
 * const { activeTab, tabConfig, handleTabChange } = useDiscoverSortTabs({
 *   config: TAB_CONFIG,
 *   defaultTab: 'featured',
 * })
 * const { sortBy, featuredOnly } = tabConfig
 * // <GameDiscoverHeader tabs={TABS} activeTab={activeTab} onTabChange={handleTabChange} />
 */
export function useDiscoverSortTabs<TKey extends string, TConfig>(opts: {
  /** Maps each tab value to its per-page config (sort key + any filter flags). */
  config: Record<TKey, TConfig>
  /**
   * Tab used when the URL carries no `tab` (or an unknown one). `NoInfer` keeps
   * `TKey` inferred from `config` (the full tab union) rather than collapsing it
   * to this single literal — so callers' `activeTab === 'someTab'` checks stay valid.
   */
  defaultTab: NoInfer<TKey>
  /** URL query-param key. Defaults to `'tab'`. */
  paramKey?: string
}): {
  activeTab: TKey
  tabConfig: TConfig
  handleTabChange: (next: string) => void
} {
  const { getString, setValues } = useDiscoverUrlState()
  const paramKey = opts.paramKey ?? 'tab'

  // Mirror the prior per-page logic: the active tab is whatever's in the URL
  // (or the default), and the config falls back to the default for an unknown
  // tab so the page never lands on `undefined`.
  const activeTab = (getString(paramKey, opts.defaultTab) || opts.defaultTab) as TKey
  const tabConfig = opts.config[activeTab] ?? opts.config[opts.defaultTab]

  const handleTabChange = useCallback(
    (next: string) => setValues({ [paramKey]: next, page: undefined }),
    [setValues, paramKey],
  )

  return { activeTab, tabConfig, handleTabChange }
}

export default useDiscoverSortTabs
