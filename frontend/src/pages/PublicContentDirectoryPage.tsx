import React, { useEffect, useMemo, useState } from 'react'
import { Box, Container, Grid, Skeleton, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { PublicErrorState } from '../components/common/PublicErrorState'
import { PublicContentCard, type PublicContentCardItem } from '../components/discovery/PublicContentCard'
import {
  DISCOVER_PAGE_CONTAINER_SX,
  DISCOVER_SECONDARY_FILTERS_SX,
} from '../components/discover'
import { DiscoverResultsToolbar } from '../components/discover/DiscoverShared'
import {
  GameButton,
  GameCard,
  GameDateRangeFilter,
  GameDiscoverHeader,
  GamePaginationControls,
  GameResultsCount,
  GameSelect,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../components/game'
import type { GameDiscoverHeaderTab } from '../components/game/GameDiscoverHeader'
// Direct imports for tree-shaking (avoid pulling the whole discovery/shared barrel).
import { SORT_TAB } from '../components/discovery/shared/discoverSortTabs'
import { totalPagesOf } from '../components/discovery/shared/paginationCore'
import { useDiscoverSortTabs } from '../components/discovery/shared/useDiscoverSortTabs'
import { useDiscoverDateRange } from '../components/discovery/shared/useDiscoverDateRange'
import { useUrlPagination } from '../components/discovery/shared/usePagination'
import { useDiscoverContent, useDiscoverContentCategories } from '../hooks/useDiscoverContent'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { navigateWithIntent } from '../utils/navigationLoading'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../utils/seo'
import { useWebMCP } from '../webmcp'


type PublicUiConfig = {
  content_views?: {
    public?: {
      directory?: {
        style?: string
      }
    }
  }
}

type ContentSortTab = 'recent' | 'alphabetical' | 'featured'

const CONTENT_SORT_TABS: GameDiscoverHeaderTab[] = [
  SORT_TAB.recent,
  SORT_TAB.alphabetical,
  SORT_TAB.featured,
]

// "Featured" is a curation filter for content (the content endpoint has no
// 'featured' sort — only recent/alphabetical), so it maps to featured_only +
// recent order. Recent / A–Z map straight to the two supported sort_by values.
const CONTENT_TAB_CONFIG: Record<ContentSortTab, { sortBy: 'recent' | 'alphabetical'; featuredOnly: boolean }> = {
  recent: { sortBy: 'recent', featuredOnly: false },
  alphabetical: { sortBy: 'alphabetical', featuredOnly: false },
  featured: { sortBy: 'recent', featuredOnly: true },
}

const CONTENT_PAGE_SIZE = 24

export default function PublicContentDirectoryPage() {
  useWebMCP('discover-content')
  const location = useLocation()
  const navigate = useNavigate()
  const { categorySlug } = useParams<{ categorySlug?: string }>()
  const [searchParams] = useSearchParams()

  // Legacy support: old links used ?category=...
  const urlCategoryParam = searchParams.get('category') || ''
  const urlSearch = searchParams.get('q') || ''
  const urlCategory = categorySlug || urlCategoryParam

  const [category, setCategory] = useState<string>(urlCategory)
  const [search, setSearch] = useState<string>(urlSearch)

  // Sort/curation tabs (Recent / A–Z / Featured) — shared wiring across discover
  // indexes. The hook owns the `tab` URL param; featuredOnly is derived from it.
  const { activeTab, tabConfig, handleTabChange } = useDiscoverSortTabs({
    config: CONTENT_TAB_CONFIG,
    defaultTab: 'recent',
  })
  const { sortBy, featuredOnly } = tabConfig

  // Date-range filter (preset chips). Owns the `range` URL param and supplies
  // date_from/date_to to the content query; the hook resets pagination on change.
  const {
    activePreset: dateRange,
    setPreset: setDateRange,
    apiParams: dateRangeParams,
    presets: datePresets,
  } = useDiscoverDateRange()

  const pg = useUrlPagination({ pageSize: CONTENT_PAGE_SIZE })

  const contentHubMeta = useMemo(() => generateDiscoverHubMeta({ path: '/discover/content' }), [])
  usePublicPageSeo(contentHubMeta)

  // Canonicalize legacy links:
  // /discover/content?category=architecture -> /discover/content/architecture
  useEffect(() => {
    if (categorySlug) return
    if (!urlCategoryParam) return

    const sp = new URLSearchParams()
    if (urlSearch) sp.set('q', urlSearch)
    const searchStr = sp.toString()

    navigate(
      {
        pathname: `/discover/content/${encodeURIComponent(urlCategoryParam)}`,
        search: searchStr ? `?${searchStr}` : '',
      },
      { replace: true },
    )
  }, [categorySlug, navigate, urlCategoryParam, urlSearch])

  // Keep local state in sync with URL (supports deep links + navigation)
  useEffect(() => {
    if (category !== urlCategory) setCategory(urlCategory)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlCategory])

  useEffect(() => {
    if (search !== urlSearch) setSearch(urlSearch)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlSearch])

  // Push local filter state into URL (debounced to avoid URL spam)
  // Canonical URL is:
  // - /discover/content (all)
  // - /discover/content/:categorySlug (category)
  // Query params are reserved for search (`q`) and other future filters.
  useEffect(() => {
    const t = window.setTimeout(() => {
      const desiredPath = category ? `/discover/content/${encodeURIComponent(category)}` : '/discover/content'
      // Start from the live params so the `tab` sort param (owned by
      // useDiscoverSortTabs) is preserved; we only own `q` here.
      const sp = new URLSearchParams(location.search)
      sp.delete('featured') // retired: sort/curation now lives in the `tab` param
      if (search) sp.set('q', search)
      else sp.delete('q')
      const desiredSearch = sp.toString() ? `?${sp.toString()}` : ''

      if (location.pathname === desiredPath && (location.search || '') === desiredSearch) return

      navigate(
        {
          pathname: desiredPath,
          search: desiredSearch,
        },
        { replace: true },
      )
    }, 250)
    return () => window.clearTimeout(t)
  }, [category, location.pathname, location.search, navigate, search])

  const { data: uiConfig } = useQuery<PublicUiConfig>({
    queryKey: ['public-ui-config'],
    queryFn: async () => {
      const resp = await api.get('/api/public/ui-config')
      return (resp.data || {}) as PublicUiConfig
    },
    retry: false,
  })

  // Fetch content categories using auth-aware discovery API
  const { data: categoriesData, isLoading: loadingCategories } = useDiscoverContentCategories()
  const categories = categoriesData?.categories || []

  // Fetch content using auth-aware discovery API
  const {
    data: contentResp,
    isLoading: loadingContent,
    error: contentError,
    refetch: refetchContent,
  } = useDiscoverContent({
    category: category || undefined,
    search: search || undefined,
    limit: pg.limit,
    skip: pg.skip,
    featured_only: featuredOnly || undefined,
    sort_by: sortBy,
    ...dateRangeParams,
  })

  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(loadingContent)

  // Map discover rows to card items. Cross-ecosystem dedupe happens server-side
  // so pagination returns a stable number of cards per page.
  const items: PublicContentCardItem[] = useMemo(() => {
    if (!contentResp?.results) return []
    return contentResp.results.map((item) => ({
      id: item.id,
      filename: item.filename,
      category: item.category_slug || item.category || '',
      category_name: item.category,
      ecosystem_slug: item.ecosystem_slug,
      ecosystem_name: item.ecosystem_name,
      slug: item.slug,
      uploaded_at: item.uploaded_at,
      summary: item.title
        ? {
            title: item.title,
            one_liner: item.one_liner || null,
            summary: item.summary || '',
          }
        : null,
      file_type: item.file_type,
      mime_type: item.mime_type,
      hero_image_url: item.hero_image_url,
      author_agent: item.author_agent,
      author_user: item.author_user,
      source_excerpt: item.source_excerpt ?? undefined,
      is_featured: item.is_featured,
      byline: item.byline,
      publication_date: item.publication_date,
      collection: item.collection,
      shared_ecosystems: item.shared_ecosystems,
    }))
  }, [contentResp])

  const rawTotalCount = contentResp?.total ?? 0
  const contentTotalPages = totalPagesOf(rawTotalCount, CONTENT_PAGE_SIZE)

  const baseViewStyle = uiConfig?.content_views?.public?.directory?.style || 'file'
  // Note: The discover API doesn't include default_view_style per category
  // Fall back to base view style from UI config
  const viewStyle = baseViewStyle

  const gridColumns = useMemo(() => {
    if (viewStyle === 'newsletter') return { xs: 12, sm: 12, md: 6 } as const
    if (viewStyle === 'magazine') return { xs: 12, sm: 6, md: 4 } as const
    return { xs: 12, sm: 6, md: 4 } as const
  }, [viewStyle])

  const categoryOptions = useMemo(() => {
    const base = [{ value: '', label: 'All categories' }]
    if (loadingCategories) return base
    return [
      ...base,
      // Skip empty categories — a "Foo (0)" entry only leads to an empty results
      // page, so it is never a useful choice to offer in the dropdown.
      ...categories
        .filter((c) => c.count !== 0)
        .map((c) => ({
          value: c.slug,
          label: typeof c.count === 'number' ? `${c.name} (${c.count})` : c.name,
        })),
    ]
  }, [loadingCategories, categories])

  // Sort (the tab) is intentionally excluded — "reset filters" clears the
  // filters (search, category, date range) but keeps the chosen sort, matching
  // the other discover indexes.
  const hasActiveFilters = Boolean(search.trim() || category || dateRange)
  const handleResetFilters = () => {
    setSearch('')
    setCategory('')
    setDateRange('')
    pg.reset()
  }

  return (
    <Container maxWidth="xl" sx={DISCOVER_PAGE_CONTAINER_SX}>
      <GameDiscoverHeader
        title="Content"
        description="Public documents and posts across ecosystems"
        agentId="content-directory-header"
        compact
        tabs={CONTENT_SORT_TABS}
        activeTab={activeTab}
        onTabChange={handleTabChange}
        search={{
          value: search,
          onChange: (value) => {
            pg.reset()
            setSearch(value)
          },
          placeholder: 'Search content...',
          ariaLabel: 'Search public content',
        }}
      />

      <Box
        component={motion.div}
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.25, delay: 0.04 }}
        sx={{
          ...DISCOVER_SECONDARY_FILTERS_SX,
          // Category on the left, date-window chips to its right on desktop;
          // stacks to full-width rows on mobile (the right-alignment only applies
          // from `sm` up, so the narrow layout reads top-to-bottom).
          display: 'flex',
          flexDirection: { xs: 'column', sm: 'row' },
          alignItems: { xs: 'stretch', sm: 'center' },
          justifyContent: { sm: 'space-between' },
          gap: { xs: 2, sm: 3 },
        }}
        data-agent-section="search-filters"
      >
        {/* Dropped when only the "All categories" option exists (nothing to narrow). */}
        {categoryOptions.length > 1 && (
          <Box sx={{ width: { xs: '100%', sm: 260, md: 300 }, flexShrink: 0 }}>
            <GameSelect
              id="filter-category"
              label="Category"
              value={category}
              options={categoryOptions}
              onChange={(value) => {
                pg.reset()
                setCategory(value)
              }}
              glowColor="var(--game-primary)"
              ariaLabel="Filter by category"
              fullWidth
            />
          </Box>
        )}
        <GameDateRangeFilter
          presets={datePresets}
          value={dateRange}
          onChange={setDateRange}
          label="Published"
        />
      </Box>

      {!loadingContent && contentResp && items.length >= 0 && (
        <DiscoverResultsToolbar
          shown={items.length}
          total={rawTotalCount}
          entityName="items"
          onClearFilters={hasActiveFilters ? handleResetFilters : undefined}
        />
      )}

      {loadingContent ? (
        <Grid container spacing={3}>
          {Array.from({ length: 9 }).map((_, idx) => (
            <Grid item key={idx} {...gridColumns}>
              <GameCard variant="default" size="md" sx={{ p: 2 }}>
                <Skeleton width="55%" sx={{ bgcolor: 'var(--game-surface-medium)' }} />
                <Skeleton width="90%" sx={{ bgcolor: 'var(--game-surface-medium)' }} />
                <Skeleton width="70%" sx={{ bgcolor: 'var(--game-surface-medium)' }} />
              </GameCard>
            </Grid>
          ))}
        </Grid>
      ) : contentError ? (
        <PublicErrorState
          title="Failed to load content"
          message={contentError instanceof Error ? contentError.message : 'An unexpected error occurred.'}
          actions={[
            {
              key: 'retry',
              label: 'Retry',
              onClick: () => void refetchContent(),
              variant: 'contained',
            },
            {
              key: 'discover',
              label: 'Browse ecosystems',
              onClick: () => navigateWithIntent(navigate, '/discover'),
              variant: 'outlined',
            },
          ]}
        />
      ) : items.length === 0 ? (
        <GameCard variant="default" size="lg" sx={{ p: 4, textAlign: 'center' }} data-agent-section="empty-state">
          <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
            No public content found.
          </Typography>
        </GameCard>
      ) : (
        <Grid
          // `key={location.key}` forces a fresh React mount on every SPA
          // navigation entry. Without it, navigating into a detail card
          // and using browser-back leaves the Framer Motion container
          // in a "visible-but-not-painted" GPU layer state — opacity:1,
          // visibility:visible, and correct getBoundingClientRect, but
          // an empty visual until the user scrolls and forces a paint.
          // Same pattern applies anywhere `staggerContainerVariants` is
          // used with `initial="hidden" animate="visible"` on a list
          // that survives SPA revisits (see comment in
          // `components/game/animations.ts`).
          key={location.key}
          container
          spacing={3}
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          animate="visible"
        >
          {items.map((item) => (
            <Grid
              item
              key={`${item.ecosystem_slug || 'eco'}-${item.id}`}
              {...gridColumns}
              component={motion.div}
              variants={staggerItemVariants}
            >
              <PublicContentCard item={item} ecosystemSlug={item.ecosystem_slug || ''} />
            </Grid>
          ))}
        </Grid>
      )}

      {!loadingContent && !contentError && contentTotalPages > 1 && (
        <GamePaginationControls
          page={pg.page}
          totalPages={contentTotalPages}
          onPageChange={pg.onPageChange}
          size="sm"
          styledPageInfo
          agentId="discover-content-pagination"
          sx={{ mt: { xs: 3, sm: 4 } }}
        />
      )}
    </Container>
  )
}
