import React, { useMemo, useState } from 'react'
import { Box, CircularProgress, Grid, Typography } from '@mui/material'
import { motion } from 'framer-motion'
import { EmptyState } from '../../../features/dashboard/components/InsightPrimitives'
import { usePublicActivity } from '../../../hooks/usePublicActivity'
import { GameCard } from '../../game'
import { staggerContainerVariants, staggerItemVariants } from '../../game/animations'
import { keyboardClickable } from '../../../utils/a11y'
import { ActivityAgentHighlights } from './components/ActivityAgentHighlights'
import { ActivityFeedCard } from './components/ActivityFeedCard'
import { ActivityFilters } from './components/ActivityFilters'
import { ActivityRefreshIndicator } from './components/ActivityRefreshIndicator'
import { ActivitySummaryBand } from './components/ActivitySummaryBand'
import { ActivityTableView } from './components/ActivityTableView'
import { ActivityTimeGroup } from './components/ActivityTimeGroup'
import { ActivityViewToggle } from './components/ActivityViewToggle'
import { useActivityExpansion } from './hooks/useActivityExpansion'
import { useActivityStats } from './hooks/useActivityStats'
import { useActivityTimeGroups } from './hooks/useActivityTimeGroups'
import { useActivityViewMode } from './hooks/useActivityViewMode'
/**
 * ActivityView Component
 *
 * Main orchestrator for the redesigned activity experience.
 * Supports feed and table view modes with time grouping, statistics, and expandable content.
 */


// Internal components

// Internal hooks


export interface ActivityViewProps {
  /** Type of entity to show activity for */
  entityType: 'agent' | 'ecosystem'
  /** Slug of the entity */
  entitySlug: string
  /** Optional title for the view */
  title?: string
  /** Whether to show filter controls */
  showFilters?: boolean
  /** Default page size */
  defaultPageSize?: number
  /** Whether to show the agent column (for ecosystem views) */
  showAgentColumn?: boolean
  /** Whether to show the summary band */
  showSummary?: boolean
  /** Whether to show the agent highlights sidebar */
  showAgentHighlights?: boolean
  /** Compact mode - reduced padding */
  compact?: boolean
  /** Use visitor-facing activity filter (discover profile streams). */
  visitorFeed?: boolean
}

export function ActivityView({
  entityType,
  entitySlug,
  title,
  showFilters = true,
  defaultPageSize = 25,
  showAgentColumn,
  showSummary = true,
  showAgentHighlights = true,
  compact = false,
  visitorFeed = false,
}: ActivityViewProps) {
  // Default showAgentColumn based on entityType
  const shouldShowAgentColumn = showAgentColumn ?? entityType === 'ecosystem'

  // View mode state
  const { viewMode, setViewMode } = useActivityViewMode('feed')

  // Activity data hook
  const {
    data,
    isLoading,
    isFetching,
    error,
    refetch,
    dataUpdatedAt,
    params,
    setPage,
    setPageSize,
    setSort,
    setFilter,
    clearFilters,
  } = usePublicActivity({
    entityType,
    entitySlug,
    initialParams: {
      page_size: defaultPageSize,
    },
    visitorFeed,
  })

  // Extract data from response
  const items = data?.items ?? []
  const total = data?.total ?? 0
  const totalPages = data?.total_pages ?? 0
  const availableCategories = data?.available_categories ?? []
  const availableTypes = data?.available_types ?? []

  // Check if filters are active
  const hasActiveFilters = useMemo(() => {
    return !!(params.event_type || params.category || params.start_date || params.end_date)
  }, [params.event_type, params.category, params.start_date, params.end_date])

  // Time grouping for feed view
  const { timeGroups, hasGroups } = useActivityTimeGroups(items)

  // Statistics computation
  const { stats, agentLeaderboard } = useActivityStats(items, total)

  // Expansion state
  const { expandedIds, isExpanded, toggleExpanded } = useActivityExpansion()

  // Sort handler
  const handleSortChange = (column: string) => {
    const isAsc = params.sort_by === column && params.sort_order === 'asc'
    setSort(column, isAsc ? 'desc' : 'asc')
  }

  // Last updated time
  const lastUpdated = dataUpdatedAt ? new Date(dataUpdatedAt) : undefined

  // Loading state
  if (isLoading && !data) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
        <CircularProgress sx={{ color: 'var(--game-primary)' }} />
      </Box>
    )
  }

  // Error state
  if (error) {
    return (
      <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
        <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
          Unable to load activity data.
        </Typography>
      </GameCard>
    )
  }

  return (
    <Box
      component={motion.div}
      initial="hidden"
      animate="visible"
      variants={staggerContainerVariants}
      data-game-component="activity-view"
      data-view-mode={viewMode}
    >
      {/* Header: Title + Refresh */}
      <Box
        component={motion.div}
        variants={staggerItemVariants}
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          mb: 2,
        }}
      >
        {title && (
          <Typography
            variant="h6"
            sx={{
              color: 'var(--game-text-primary)',
              fontWeight: 600,
              fontFamily: 'var(--game-font-heading)',
            }}
          >
            {title}
          </Typography>
        )}
        <Box sx={{ ml: 'auto' }}>
          <ActivityRefreshIndicator
            lastUpdated={lastUpdated}
            isRefreshing={isFetching}
            onRefresh={() => refetch()}
          />
        </Box>
      </Box>

      {/* Summary Statistics Band */}
      {showSummary && items.length > 0 && (
        <Box component={motion.div} variants={staggerItemVariants}>
          <ActivitySummaryBand stats={stats} />
        </Box>
      )}

      {/* Main Content Grid: Activity + Agent Highlights */}
      <Grid container spacing={2}>
        {/* Activity Content */}
        <Grid
          item
          xs={12}
          lg={showAgentHighlights && agentLeaderboard.length > 0 ? 9 : 12}
        >
          {/* Toolbar: View Toggle + Filters */}
          {showFilters && (
            <GameCard
              component={motion.div}
              variants={staggerItemVariants}
              variant="default"
              size="sm"
              disableAnimations
              sx={{ mb: 2, p: 2 }}
            >
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  flexWrap: 'wrap',
                  gap: 2,
                  mb: 2,
                }}
              >
                <ActivityViewToggle viewMode={viewMode} onViewModeChange={setViewMode} />
              </Box>
              <ActivityFilters
                params={params}
                availableCategories={availableCategories}
                availableTypes={availableTypes}
                hasActiveFilters={hasActiveFilters}
                total={total}
                onFilterChange={setFilter}
                onClearFilters={clearFilters}
              />
            </GameCard>
          )}

          {/* Empty State */}
          {items.length === 0 ? (
            <Box component={motion.div} variants={staggerItemVariants}>
              <EmptyState
                title={hasActiveFilters ? 'No matches' : 'No activity yet'}
                description={
                  hasActiveFilters
                    ? 'No activity matches your current filters. Try adjusting or clearing them.'
                    : 'No recent activity to display. Check back later!'
                }
              />
            </Box>
          ) : viewMode === 'feed' ? (
            /* Feed View */
            <Box component={motion.div} variants={staggerItemVariants}>
              {timeGroups.map((group) => (
                <Box key={group.key} sx={{ mb: 3 }}>
                  <ActivityTimeGroup
                    groupKey={group.key}
                    label={group.label}
                    count={group.items.length}
                  />
                  {group.items.map((item, index) => (
                    <ActivityFeedCard
                      key={item.id}
                      item={item}
                      isExpanded={isExpanded(item.id)}
                      onToggleExpand={() => toggleExpanded(item.id)}
                      index={index}
                    />
                  ))}
                </Box>
              ))}

              {/* Pagination info for feed view */}
              {totalPages > 1 && (
                <Box sx={{ textAlign: 'center', mt: 2 }}>
                  <Typography
                    variant="caption"
                    sx={{ color: 'var(--game-text-muted)' }}
                  >
                    Showing {items.length} of {total} events.
                    {params.page && params.page < totalPages && (
                      <span>
                        {' '}
                        <Typography
                          component="span"
                          variant="caption"
                          onClick={() => setPage((params.page || 1) + 1)}
                          {...keyboardClickable(() => setPage((params.page || 1) + 1))}
                          aria-label="Load more events"
                          sx={{
                            color: 'var(--game-primary)',
                            cursor: 'pointer',
                            '&:hover': { textDecoration: 'underline' },
                          }}
                        >
                          Load more
                        </Typography>
                      </span>
                    )}
                  </Typography>
                </Box>
              )}
            </Box>
          ) : (
            /* Table View */
            <Box component={motion.div} variants={staggerItemVariants}>
              <ActivityTableView
                items={items}
                params={params}
                total={total}
                totalPages={totalPages}
                expandedIds={expandedIds}
                onToggleExpand={toggleExpanded}
                onSortChange={handleSortChange}
                onPageChange={setPage}
                onPageSizeChange={setPageSize}
                showAgentColumn={shouldShowAgentColumn}
                compact={compact}
              />
            </Box>
          )}
        </Grid>

        {/* Agent Highlights Sidebar */}
        {showAgentHighlights && agentLeaderboard.length > 0 && (
          <Grid item xs={12} lg={3} component={motion.div} variants={staggerItemVariants}>
            <ActivityAgentHighlights
              agents={agentLeaderboard}
              maxAgents={5}
              ecosystemSlug={entityType === 'ecosystem' ? entitySlug : undefined}
            />
          </Grid>
        )}
      </Grid>
    </Box>
  )
}

export default ActivityView
