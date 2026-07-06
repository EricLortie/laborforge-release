import React, { Suspense, useMemo } from 'react'
import { useLocation } from 'react-router-dom'
import { Box, Container, Grid } from '@mui/material'
import { EmptyState } from '../common'
import {
  GameButton,
  GameDiscoverHeader,
  GamePaginationControls,
  GameSearchFilterPanel,
  motion,
  staggerContainerVariants,
  staggerItemVariants,
} from '../game'
import { DiscoverPageSkeleton } from '../skeletons'
import { usePublicPageSeo } from '../../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../../utils/seo'
import {
  DISCOVER_PAGE_CONTAINER_SX,
  DISCOVER_SECTION_SX,
  DiscoverResultsToolbar,
} from './DiscoverShared'
import {
  DISCOVER_CATALOGUE_GRID_SPACING,
  resolveDiscoverCatalogueGridSpacing,
} from './discoverLayoutTokens'
import type { CatalogueDiscoverTemplateProps } from './types'
import { CATALOGUE_GRID_COLUMNS, DEFAULT_EMPTY_STATES } from './types'
import type { DiscoverCatalogueCardContext } from './types'

/**
 * CatalogueDiscoverTemplate
 *
 * Unified template for catalogue-style discovery pages (Jobs, Skills, Workflows, Projects).
 *
 * Features:
 * - Game-styled header with title and description
 * - Search and filter panel with GameSearchFilterPanel
 * - Responsive grid layout (default: 4-col on lg, 3-col on md, 2-col on sm)
 * - Staggered motion animations for grid items
 * - Pagination with previous/next buttons
 * - Empty state handling with filter-aware messaging
 * - SEO metadata management
 *
 * @example
 * ```tsx
 * <CatalogueDiscoverTemplate
 *   entityType="job"
 *   title="Job Catalog"
 *   description="Explore modular capabilities for AI agents."
 *   items={jobs}
 *   total={totalJobs}
 *   filters={[
 *     { key: 'category', label: 'Category', value: selectedCategory, options: categoryOptions, onChange: setCategory }
 *   ]}
 *   searchTerm={searchQuery}
 *   onSearchChange={setSearchQuery}
 *   page={page}
 *   totalPages={totalPages}
 *   onPreviousPage={() => setPage(p => p - 1)}
 *   onNextPage={() => setPage(p => p + 1)}
 *   renderCard={(job) => <PublicJobCard job={job} variant="catalog" />}
 * />
 * ```
 */
function CatalogueDiscoverTemplateContent<T>({
  // Configuration
  entityType,
  title,
  description,
  seo,

  // Tab Navigation
  tabs,
  activeTab,
  onTabChange,

  // Data
  items,
  total,

  // Filtering
  filters = [],
  toggles = [],
  searchTerm = '',
  onSearchChange,
  searchPlaceholder,
  hasActiveFilters = false,
  onResetFilters,

  // Pagination
  page,
  totalPages,
  onPageChange,
  onPreviousPage,
  onNextPage,

  // Rendering
  renderCard,
  gridColumns = CATALOGUE_GRID_COLUMNS,
  gridSpacing = DISCOVER_CATALOGUE_GRID_SPACING,
  layoutMode = 'grid',
  cardLayoutMode = 'grid',
  density = 'comfortable',
  widthMode = 'wide',

  // Optional
  icon,
  headerActions,
  isAuthenticated = false,
  dataAttributes = {},
  sx,
  compactToolbar = true,
}: CatalogueDiscoverTemplateProps<T>) {
  const { pathname } = useLocation()

  const getItemKey = (item: T, index: number): string | number => {
    if (item && typeof item === 'object') {
      const candidate = item as Record<string, unknown>
      if (typeof candidate.id === 'number' || typeof candidate.id === 'string') return candidate.id
      if (typeof candidate.slug === 'string') return candidate.slug
      if (typeof candidate.key === 'string') return candidate.key
    }
    return index
  }

  const pageMeta = useMemo(
    () =>
      generateDiscoverHubMeta({
        path: seo?.canonicalPath || pathname,
        title: seo?.title || title,
        description: seo?.description || description,
      }),
    [seo?.canonicalPath, seo?.title, seo?.description, pathname, title, description],
  )
  usePublicPageSeo(pageMeta)

  const cardContext = useMemo<DiscoverCatalogueCardContext>(
    () => ({
      layoutMode: cardLayoutMode,
      surface: 'discover',
      compact: density === 'compact',
    }),
    [cardLayoutMode, density]
  )

  // Get empty state config for this entity type
  const emptyState = DEFAULT_EMPTY_STATES[entityType]

  // Convert filters to GameFilterConfig format
  const gameFilters = filters.map((filter) => ({
    key: filter.key,
    label: filter.label,
    value: filter.value,
    options: filter.options,
    onChange: filter.onChange,
    width: filter.width,
  }))

  // Convert toggles to GameToggleConfig format
  const gameToggles: Array<{
    key: string
    label: string
    description?: string
    icon?: React.ReactNode
    active: boolean
    onToggle: () => void
    requiresAuth?: boolean
    activeColor?: string
  }> = toggles.map((toggle) => ({
    key: toggle.key,
    label: toggle.label,
    description: toggle.description,
    icon: toggle.icon,
    active: toggle.active,
    onToggle: toggle.onToggle,
    requiresAuth: toggle.requiresAuth,
    activeColor: toggle.activeColor,
  }))

  // Build data attributes
  const containerDataProps = {
    'data-game-component': `discover-${entityType}s-page`,
    'data-agent-section': `discover-${entityType}s`,
    ...Object.entries(dataAttributes).reduce(
      (acc, [key, value]) => ({
        ...acc,
        [`data-${key}`]: value,
      }),
      {}
    ),
  }

  const defaultSearchPlaceholder = `Search ${entityType}s...`
  const resolvedContainerWidth = widthMode === 'narrow' ? 'lg' : 'xl'
  const resolvedSpacing = resolveDiscoverCatalogueGridSpacing(density, gridSpacing)
  const searchInHeader = Boolean(compactToolbar && onSearchChange)
  const showFilterCard =
    !searchInHeader || gameFilters.length > 0 || gameToggles.length > 0

  // GamePaginationControls now owns scroll-to-top on page change (honors
  // prefers-reduced-motion and fires only on actual page changes, not mount).
  // We just forward the page change.
  const handlePageChange = (nextPage: number) => {
    if (onPageChange) {
      onPageChange(nextPage)
      return
    }

    // Backward-compatible fallback for older callers.
    if (nextPage < page) {
      onPreviousPage?.()
    } else if (nextPage > page) {
      onNextPage?.()
    }
  }

  return (
    <Container
      maxWidth={resolvedContainerWidth}
      sx={{ ...DISCOVER_PAGE_CONTAINER_SX, ...sx }}
      {...containerDataProps}
    >
      <GameDiscoverHeader
        title={title}
        description={description}
        icon={icon}
        tabs={tabs}
        activeTab={activeTab}
        onTabChange={onTabChange}
        isAuthenticated={isAuthenticated}
        actions={headerActions}
        agentId={`discover-${entityType}s`}
        compact={searchInHeader}
        search={
          searchInHeader && onSearchChange
            ? {
                value: searchTerm,
                onChange: onSearchChange,
                placeholder: searchPlaceholder || defaultSearchPlaceholder,
                ariaLabel: (searchPlaceholder || defaultSearchPlaceholder).replace(/\.\.\.$/, ''),
              }
            : undefined
        }
      />

      {/* Filters (and search when not using compact header) */}
      {showFilterCard && (
        <GameSearchFilterPanel
          searchPlaceholder={searchPlaceholder || defaultSearchPlaceholder}
          searchValue={searchTerm}
          onSearchChange={onSearchChange}
          showSearch={!searchInHeader}
          searchAriaLabel={searchPlaceholder || defaultSearchPlaceholder.replace(/\.\.\.$/, '')}
          filters={gameFilters}
          toggles={gameToggles}
          isAuthenticated={isAuthenticated}
          sx={searchInHeader ? { mb: 1.5 } : DISCOVER_SECTION_SX.filters}
        />
      )}

      {/* Results Count */}
      <DiscoverResultsToolbar
        shown={items.length}
        total={total}
        entityName={`${entityType}s`}
        onClearFilters={hasActiveFilters ? onResetFilters : undefined}
      />

      {/* Items Grid */}
      {items.length > 0 && layoutMode === 'grid' && (
        <Grid
          container
          spacing={resolvedSpacing}
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          animate="visible"
        >
          {items.map((item, index) => (
            <Grid
              item
              xs={gridColumns.xs}
              sm={gridColumns.sm}
              md={gridColumns.md}
              lg={gridColumns.lg}
              xl={gridColumns.xl}
              key={getItemKey(item, index)}
              component={motion.div}
              variants={staggerItemVariants}
            >
              {renderCard(item, index, cardContext)}
            </Grid>
          ))}
        </Grid>
      )}

      {items.length > 0 && layoutMode === 'list' && (
        <Box
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          animate="visible"
          sx={{ display: 'flex', flexDirection: 'column', gap: density === 'compact' ? 1.5 : 2.5 }}
        >
          {items.map((item, index) => (
            <Box key={getItemKey(item, index)} component={motion.div} variants={staggerItemVariants}>
              {renderCard(item, index, cardContext)}
            </Box>
          ))}
        </Box>
      )}

      {/* Empty State */}
      {items.length === 0 && (
        <EmptyState
          title={emptyState.title}
          message={hasActiveFilters ? emptyState.filteredMessage : emptyState.emptyMessage}
          isFiltered={hasActiveFilters}
          actions={
            hasActiveFilters && onResetFilters
              ? [{ label: 'Clear filters', onClick: onResetFilters }]
              : []
          }
        />
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <GamePaginationControls
          page={page}
          totalPages={totalPages}
          onPageChange={handlePageChange}
          size="sm"
          styledPageInfo
          agentId={`discover-${entityType}s-pagination`}
          sx={DISCOVER_SECTION_SX.pagination}
        />
      )}
    </Container>
  )
}

/**
 * CatalogueDiscoverTemplate with Suspense wrapper
 *
 * Wraps the template content with a Suspense boundary for data loading.
 */
export function CatalogueDiscoverTemplate<T>(props: CatalogueDiscoverTemplateProps<T>) {
  return (
    <Suspense fallback={<DiscoverPageSkeleton />}>
      <CatalogueDiscoverTemplateContent {...props} />
    </Suspense>
  )
}

/**
 * Use this when you want to manage Suspense yourself (e.g., with useSuspenseQuery)
 */
export { CatalogueDiscoverTemplateContent }

export default CatalogueDiscoverTemplate
