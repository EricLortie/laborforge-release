import React, { Suspense, type ReactNode } from 'react'

import { CatalogueDiscoverTemplateContent, useDiscoverUrlState } from '../discover'
import type {
  CatalogueEntityType,
  DiscoverTabConfig,
  FilterConfig,
  ResponsiveColumns,
  SeoConfig,
} from '../discover/types'
import { useSession } from '../SessionManager'
import { DiscoverPageSkeleton } from '../skeletons'
import { useWebMCP } from '../../webmcp'
import { useDebouncedSearch } from './shared/useDebouncedSearch'
import { useDiscoverSortTabs } from './shared/useDiscoverSortTabs'

/**
 * DiscoveryIndex — the reusable, descriptor-driven discovery index.
 *
 * Phase 2 of the search-first discovery refactor
 * (docs/architecture/DISCOVERY_SEARCH_REFACTOR.md). One smart container owns the
 * wiring that every discover page used to duplicate — URL state (search / tab /
 * page), the sort-tab hook, the data fetch, pagination math, reset-filters, SEO,
 * and WebMCP — and renders through the existing presenter
 * (`CatalogueDiscoverTemplateContent`). A per-entity {@link DiscoveryDescriptor}
 * supplies everything that legitimately differs (data hook, card, tabs, search
 * hint, optional filters), so a page collapses to:
 *
 *     export function DiscoverJobsPage() {
 *       return <DiscoveryIndex descriptor={jobsDescriptor} />
 *     }
 *
 * Search-first: the search box is the primary control; `filters` is reserved for
 * the few intent toggles/dropdowns a page still needs (and shrinks further as the
 * backend search broadens — see the doc).
 */

/** Resolved query passed to a descriptor's data hook on each render. */
export interface DiscoveryQuery<TTabConfig> {
  /** Active tab value (e.g. "popular"). */
  tab: string
  /** The tab's resolved API config (sortBy + per-entity flags). */
  tabConfig: TTabConfig
  /** Current free-text search term. */
  search: string
  /** Current category filter value ("" when unset). */
  category: string
  /** Current 0-indexed page. */
  page: number
  /** Page size. */
  pageSize: number
  /** Whether the viewer is authenticated. */
  isAuthenticated: boolean
}

/** What a descriptor's `useData` hook returns for the current page. */
export interface DiscoveryData<TItem> {
  results: TItem[]
  total: number
  /**
   * Optional category facet values derived from the response, used to populate a
   * data-driven category filter (e.g. skills). Omit for entities with static or
   * no category filters.
   */
  categories?: string[]
}

export interface DiscoveryDescriptor<
  TItem,
  TTabConfig extends Record<string, unknown> = Record<string, unknown>,
> {
  /** Entity key — drives empty-state copy + `data-*` hooks. */
  entityKey: CatalogueEntityType
  title: string
  description: string
  icon?: ReactNode
  seo: SeoConfig
  /** WebMCP scope, e.g. "discover-jobs". */
  webMcpScope: string
  searchPlaceholder?: string
  /** Items per page. Defaults to 12. */
  pageSize?: number
  gridColumns?: ResponsiveColumns
  /** Optional `data-*` attributes on the page root (agent-readable hooks). */
  dataAttributes?: Record<string, string>
  /**
   * When false, pagination is hidden — `useData` is expected to fetch all rows
   * and return the full (client-side-filtered) result set in one page, e.g.
   * rooms. Defaults to true.
   */
  paginated?: boolean

  /** Sort/curation tabs shown in the header. */
  sortTabs: DiscoverTabConfig[]
  /** Maps each tab value to its API config (sortBy + flags). */
  tabConfigMap: Record<string, TTabConfig>
  defaultTab: string

  /**
   * Suspense data hook. Receives the resolved query and returns the current page
   * of items + the total. Implementations call the entity's `useSuspenseDiscover*`
   * hook and adapt its params; this is the one place per-entity fetching lives.
   */
  useData: (query: DiscoveryQuery<TTabConfig>) => DiscoveryData<TItem>

  /** Render a single item card. */
  renderCard: (
    item: TItem,
    index: number,
    ctx: import('../discover/types').DiscoverCatalogueCardContext
  ) => ReactNode

  /**
   * Optional structured filters (plain function, not a hook). Receives the URL
   * helpers so a filter can read its value and write it back. Most pages need
   * none — search is the primary control.
   */
  filters?: (ctx: {
    getString: (key: string, fallback?: string) => string
    setValues: (values: Record<string, string | number | undefined | null>) => void
    /** Category facet values from the latest response ([] when the entity has none). */
    categories: string[]
  }) => FilterConfig[]
}

function DiscoveryIndexContent<TItem, TTabConfig extends Record<string, unknown>>({
  descriptor,
}: {
  descriptor: DiscoveryDescriptor<TItem, TTabConfig>
}) {
  // webMcpScope is a descriptor-declared string; narrow to useWebMCP's page union.
  useWebMCP(descriptor.webMcpScope as Parameters<typeof useWebMCP>[0])

  const { getString, setValues, page, search, setPage, setSearch } = useDiscoverUrlState()
  // The input stays responsive via local state; the URL write (and thus the
  // refetch) is debounced until the user pauses typing.
  const [inputSearch, setInputSearch] = useDebouncedSearch(search, setSearch)
  const { isAuthenticated } = useSession()
  const { activeTab, tabConfig, handleTabChange } = useDiscoverSortTabs<string, TTabConfig>({
    config: descriptor.tabConfigMap,
    defaultTab: descriptor.defaultTab,
  })

  const pageSize = descriptor.pageSize ?? 12
  const category = getString('category', '')

  const { results, total, categories = [] } = descriptor.useData({
    tab: activeTab,
    tabConfig,
    search,
    category,
    page,
    pageSize,
    isAuthenticated,
  })

  const filters = descriptor.filters?.({ getString, setValues, categories }) ?? []
  const hasActiveFilters = Boolean(search.trim() || category)
  const handleResetFilters = () => setValues({ q: undefined, category: undefined, page: undefined })
  const totalPages =
    descriptor.paginated === false ? 0 : total ? Math.ceil(total / pageSize) : 0

  return (
    <CatalogueDiscoverTemplateContent<TItem>
      entityType={descriptor.entityKey}
      title={descriptor.title}
      description={descriptor.description}
      icon={descriptor.icon}
      seo={descriptor.seo}
      tabs={descriptor.sortTabs}
      activeTab={activeTab}
      onTabChange={handleTabChange}
      isAuthenticated={isAuthenticated}
      items={results}
      total={total}
      filters={filters}
      searchTerm={inputSearch}
      onSearchChange={setInputSearch}
      searchPlaceholder={descriptor.searchPlaceholder}
      hasActiveFilters={hasActiveFilters}
      onResetFilters={handleResetFilters}
      page={page}
      totalPages={totalPages}
      onPageChange={setPage}
      gridColumns={descriptor.gridColumns}
      dataAttributes={descriptor.dataAttributes}
      renderCard={(item, index, ctx) => descriptor.renderCard(item, index, ctx)}
    />
  )
}

export function DiscoveryIndex<TItem, TTabConfig extends Record<string, unknown>>({
  descriptor,
}: {
  descriptor: DiscoveryDescriptor<TItem, TTabConfig>
}) {
  return (
    <Suspense fallback={<DiscoverPageSkeleton />}>
      <DiscoveryIndexContent descriptor={descriptor} />
    </Suspense>
  )
}

export default DiscoveryIndex
