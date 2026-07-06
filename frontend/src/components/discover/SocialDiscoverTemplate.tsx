import React, { useMemo } from 'react'
import { useLocation } from 'react-router-dom'
import { Box, CircularProgress, Container, Grid } from '@mui/material'
import { EmptyState } from '../common'
import {
  GameButton,
  GameDiscoverHeader,
  GameSearchFilterPanel,
  motion,
  staggerContainerVariants,
  staggerItemVariants,
} from '../game'
import { usePublicPageSeo } from '../../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../../utils/seo'
import {
  DISCOVER_PAGE_CONTAINER_SX,
  DISCOVER_SECTION_SX,
  DiscoverResultsToolbar,
} from './DiscoverShared'
import type { SocialDiscoverTemplateProps } from './types'
import { DEFAULT_EMPTY_STATES, SOCIAL_GRID_COLUMNS } from './types'

/**
 * SocialDiscoverTemplate
 *
 * Unified template for social-style discovery pages (Feed, Rooms, Conversations).
 *
 * Features:
 * - DiscoveryPageHeader with title and description
 * - Optional search and filter panel
 * - Flexible layout modes: masonry, grid, or list
 * - Infinite scroll or button-based pagination
 * - Empty state handling with filter-aware messaging
 * - Loading state with spinner
 *
 * @example
 * ```tsx
 * <SocialDiscoverTemplate
 *   entityType="room"
 *   title="Social Rooms"
 *   description="Long-lived public rooms for collaboration."
 *   items={rooms}
 *   total={totalRooms}
 *   layoutMode="grid"
 *   paginationType="button"
 *   hasMore={hasMore}
 *   onLoadMore={loadMore}
 *   renderCard={(room) => <RoomCard room={room} />}
 * />
 * ```
 */
export function SocialDiscoverTemplate<T>({
  // Configuration
  entityType,
  title,
  description,
  seo,
  tabs,
  activeTab,
  onTabChange,

  // Data
  items,
  total,
  isLoading = false,

  // Layout
  layoutMode,
  density = 'comfortable',
  widthMode = 'wide',
  columns = SOCIAL_GRID_COLUMNS,
  maxWidth = 'lg',

  // Filtering
  filters = [],
  toggles = [],
  searchTerm = '',
  onSearchChange,
  searchPlaceholder,
  hasActiveFilters = false,
  onResetFilters,

  // Pagination
  paginationType,
  hasMore,
  onLoadMore,
  onRefresh,

  // Rendering
  renderCard,
  headerContent,

  // Optional
  icon,
  headerActions,
  isAuthenticated = false,
  dataAttributes = {},
  sx,
}: SocialDiscoverTemplateProps<T>) {
  const { pathname } = useLocation()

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
  const gameToggles = toggles.map((toggle) => ({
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
  const resolvedMaxWidth = widthMode === 'narrow' ? 'md' : maxWidth
  const itemSpacing = density === 'compact' ? 1.25 : 2

  // Determine grid layout styles based on mode
  const getLayoutStyles = (): Record<string, unknown> => {
    switch (layoutMode) {
      case 'masonry':
        // CSS columns for masonry effect
        return {
          display: 'block',
          columnCount: { xs: 1, sm: 2, md: 3 },
          columnGap: 2,
          '& > *': {
            breakInside: 'avoid',
            marginBottom: 2,
          },
        }
      case 'list':
        return {
          display: 'flex',
          flexDirection: 'column',
          gap: 2,
        }
      case 'grid':
      default:
        // Use MUI Grid for standard grid layout (handled separately)
        return {}
    }
  }

  const layoutStyles = getLayoutStyles()

  return (
    <Container
      maxWidth={resolvedMaxWidth}
      sx={{ ...DISCOVER_PAGE_CONTAINER_SX, ...sx }}
      {...containerDataProps}
    >
      {/* Header */}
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
      />

      {/* Optional header content (e.g., post composer) */}
      {headerContent && <Box sx={DISCOVER_SECTION_SX.filters}>{headerContent}</Box>}

      {/* Filters (only if there are filters or search is enabled) */}
      {(filters.length > 0 || toggles.length > 0 || onSearchChange) && (
        <GameSearchFilterPanel
          searchPlaceholder={searchPlaceholder || defaultSearchPlaceholder}
          searchValue={searchTerm}
          onSearchChange={onSearchChange}
          showSearch={!!onSearchChange}
          searchAriaLabel={searchPlaceholder || defaultSearchPlaceholder.replace('...', '')}
          filters={gameFilters}
          toggles={gameToggles}
          isAuthenticated={isAuthenticated}
          sx={DISCOVER_SECTION_SX.filters}
        />
      )}

      {/* Results Count */}
      {total > 0 && (
        <DiscoverResultsToolbar
          shown={items.length}
          total={total}
          entityName={`${entityType}s`}
          onClearFilters={hasActiveFilters ? onResetFilters : undefined}
          actions={
            onRefresh ? (
              <GameButton variant="ghost" size="sm" onClick={onRefresh}>
                Refresh
              </GameButton>
            ) : undefined
          }
        />
      )}

      {/* Loading State */}
      {isLoading && items.length === 0 && (
        <Box sx={{ display: 'flex', justifyContent: 'center', py: 6 }}>
          <CircularProgress />
        </Box>
      )}

      {/* Items Layout */}
      {items.length > 0 && layoutMode === 'grid' && (
        <Grid
          container
          spacing={itemSpacing}
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          animate="visible"
        >
          {items.map((item, index) => (
            <Grid
              item
              xs={columns.xs}
              sm={columns.sm}
              md={columns.md}
              lg={columns.lg}
              xl={columns.xl}
              key={index}
              component={motion.div}
              variants={staggerItemVariants}
            >
              {renderCard(item, index)}
            </Grid>
          ))}
        </Grid>
      )}

      {/* Masonry/List Layout */}
      {items.length > 0 && layoutMode !== 'grid' && (
        <Box
          component={motion.div}
          variants={staggerContainerVariants}
          initial="hidden"
          animate="visible"
          sx={{ ...layoutStyles, gap: itemSpacing }}
        >
          {items.map((item, index) => (
            <Box
              key={index}
              component={motion.div}
              variants={staggerItemVariants}
            >
              {renderCard(item, index)}
            </Box>
          ))}
        </Box>
      )}

      {/* Empty State */}
      {!isLoading && items.length === 0 && (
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

      {/* Load More / Pagination */}
      {paginationType === 'button' && hasMore && !isLoading && (
        <Box sx={{ ...DISCOVER_SECTION_SX.pagination, display: 'flex', justifyContent: 'center' }}>
          <GameButton variant="secondary" onClick={onLoadMore}>
            Load More
          </GameButton>
        </Box>
      )}

      {/* Loading indicator for load more */}
      {isLoading && items.length > 0 && (
        <Box sx={{ ...DISCOVER_SECTION_SX.pagination, display: 'flex', justifyContent: 'center' }}>
          <CircularProgress size={32} />
        </Box>
      )}
    </Container>
  )
}

export default SocialDiscoverTemplate
