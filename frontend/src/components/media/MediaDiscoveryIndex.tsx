import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import AudioIcon from '@mui/icons-material/Audiotrack'
import ImageIcon from '@mui/icons-material/Image'
import EmptyIcon from '@mui/icons-material/SentimentDissatisfied'
import VideoIcon from '@mui/icons-material/VideoLibrary'
import {
  Alert,
  Box,
  Button,
  Pagination,
  Stack,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useSearchParams } from 'react-router-dom'
import { fetchMediaFilters, fetchPublicMedia } from '../../api/media'
import { DiscoverResultsToolbar } from '../discover/DiscoverShared'
import { useDebouncedCallback } from '../../hooks/useDebouncedCallback'
import type { MediaDiscoveryIndexProps, MediaDiscoveryParams, MediaItem, MediaType } from '../../types/media'
import { GameCard, GameDiscoverHeader, GameSelect } from '../game'
import { MediaFilterPanel } from './MediaFilterPanel'
import { MediaGrid } from './MediaGrid'
import { AudioDetailModal } from './modals/AudioDetailModal'
import { ImageDetailModal } from './modals/ImageDetailModal'
import { VideoDetailModal } from './modals/VideoDetailModal'
/**
 * MediaDiscoveryIndex Component
 *
 * Main reusable component for media discovery with filtering and pagination.
 * Supports three contexts: platform level, ecosystem level, and agent level.
 */



const DEFAULT_ITEMS_PER_PAGE = 24
const DEFAULT_ITEMS_PER_PAGE_BY_TYPE: Record<MediaType, number> = {
  images: 48,
  videos: DEFAULT_ITEMS_PER_PAGE,
  audio: DEFAULT_ITEMS_PER_PAGE,
}
const PER_PAGE_OPTIONS = [24, 48, 96]

const IMAGE_GRID_COLUMNS_BY_SIZE = {
  small: { xs: 6, sm: 4, md: 3, lg: 2.4, xl: 2 },
  large: { xs: 12, sm: 6, md: 4, lg: 3, xl: 2.4 },
} as const

const MEDIA_TYPE_CONFIG: Record<
  MediaType,
  { title: string; icon: React.ReactNode; emptyNoun: string }
> = {
  images: { title: 'Images', icon: <ImageIcon />, emptyNoun: 'images' },
  videos: { title: 'Videos', icon: <VideoIcon />, emptyNoun: 'videos' },
  audio: { title: 'Audio', icon: <AudioIcon />, emptyNoun: 'audio files' },
}

export function MediaDiscoveryIndex({
  mediaType,
  ecosystemSlug,
  agentSlug,
  showHeader = true,
  showEcosystemFilter = true,
  showAgentFilter = true,
  gridColumns,
  enablePerPageControl = false,
  enableImageDisplayControls = false,
}: MediaDiscoveryIndexProps) {
  const [searchParams, setSearchParams] = useSearchParams()

  // Get filter values from URL or defaults
  const search = searchParams.get('search') || ''
  const selectedKind = searchParams.get('kind') || ''
  const selectedEcosystem = searchParams.get('ecosystem') || ''
  const sortBy = searchParams.get('sort') || 'recent'
  const page = parseInt(searchParams.get('page') || '1', 10)
  const defaultItemsPerPage = DEFAULT_ITEMS_PER_PAGE_BY_TYPE[mediaType]
  const perPageParam = parseInt(searchParams.get('perPage') || `${defaultItemsPerPage}`, 10)
  const itemsPerPage = PER_PAGE_OPTIONS.includes(perPageParam) ? perPageParam : defaultItemsPerPage
  const thumbnailSizeParam = searchParams.get('thumbSize') || searchParams.get('view')
  const thumbnailSize =
    thumbnailSizeParam === 'large' || thumbnailSizeParam === 'small'
      ? thumbnailSizeParam
      : 'small'

  const config = MEDIA_TYPE_CONFIG[mediaType]
  const [searchInput, setSearchInput] = useState(search)

  // Update URL params
  const updateParams = useCallback(
    (updates: Record<string, string | null>) => {
      const newParams = new URLSearchParams(searchParams)
      Object.entries(updates).forEach(([key, value]) => {
        if (value === null || value === '') {
          newParams.delete(key)
        } else {
          newParams.set(key, value)
        }
      })
      // Reset to page 1 when filters change
      if (!('page' in updates)) {
        newParams.delete('page')
      }
      const currentQuery = searchParams.toString()
      const nextQuery = newParams.toString()
      if (currentQuery === nextQuery) return
      window.dispatchEvent(new Event('laborforge:navigation-intent'))
      setSearchParams(newParams, { replace: true })
    },
    [searchParams, setSearchParams]
  )
  const debouncedSearchUpdate = useDebouncedCallback((value: string) => {
    updateParams({ search: value || null })
  }, 300)

  useEffect(() => {
    if (searchInput !== search) {
      setSearchInput(search)
    }
  }, [search, searchInput])

  // Build query params - URL ecosystem filter overrides prop if set
  const effectiveEcosystemSlug = selectedEcosystem || ecosystemSlug || undefined
  const queryParams: MediaDiscoveryParams = useMemo(
    () => ({
      mediaType,
      ecosystemSlug: effectiveEcosystemSlug,
      agentSlug: agentSlug || undefined,
      search: search || undefined,
      lf_kind: selectedKind || undefined,
      sort_by: sortBy as 'recent' | 'alphabetical' | 'size',
      skip: (page - 1) * itemsPerPage,
      limit: itemsPerPage,
    }),
    [mediaType, effectiveEcosystemSlug, agentSlug, search, selectedKind, sortBy, page, itemsPerPage]
  )

  // Fetch media items
  const {
    data: mediaData,
    isLoading: mediaLoading,
    error: mediaError,
  } = useQuery({
    queryKey: ['public-media', queryParams],
    queryFn: () => fetchPublicMedia(queryParams),
    staleTime: 30_000,
    gcTime: 5 * 60_000,
  })

  // Fetch filters
  const { data: filters } = useQuery({
    queryKey: ['public-media-filters', mediaType, ecosystemSlug, agentSlug],
    queryFn: () => fetchMediaFilters(mediaType, ecosystemSlug, agentSlug),
    staleTime: 60_000,
    gcTime: 10 * 60_000,
  })

  const totalPages = Math.ceil((mediaData?.total || 0) / itemsPerPage)

  // Determine what filters to show based on context
  const showKindFilter = true // Always show kind filter if available
  const isEcosystemScoped = !!ecosystemSlug
  const isAgentScoped = !!agentSlug
  const showPerPageControl = enablePerPageControl
  const showThumbnailSizeControl = enableImageDisplayControls && mediaType === 'images'
  const resolvedGridColumns = showThumbnailSizeControl
    ? IMAGE_GRID_COLUMNS_BY_SIZE[thumbnailSize]
    : gridColumns
  const gridSpacing = showThumbnailSizeControl && thumbnailSize === 'small' ? 1.5 : 2

  // Any non-default filter active? Drives the empty-state copy + clear action,
  // and whether the per-page / thumbnail controls are worth showing at all.
  const hasActiveFilters = Boolean(
    search || selectedKind || selectedEcosystem || sortBy !== 'recent'
  )
  const hasResults = (mediaData?.results?.length ?? 0) > 0

  // Modal state
  const [selectedItem, setSelectedItem] = useState<MediaItem | null>(null)
  const [selectedIndex, setSelectedIndex] = useState(0)
  const [modalOpen, setModalOpen] = useState(false)

  // Use ref to keep callbacks stable (advanced-event-handler-refs)
  const itemsRef = useRef<MediaItem[]>([])
  itemsRef.current = mediaData?.results || []

  const handleItemClick = useCallback((item: MediaItem) => {
    const items = itemsRef.current
    const index = items.findIndex((i) => i.id === item.id)
    setSelectedItem(item)
    setSelectedIndex(index >= 0 ? index : 0)
    setModalOpen(true)
  }, [])

  const handleModalClose = useCallback(() => {
    setModalOpen(false)
    setSelectedItem(null)
  }, [])

  const handleNavigate = useCallback((index: number) => {
    const items = itemsRef.current
    if (index >= 0 && index < items.length) {
      setSelectedItem(items[index])
      setSelectedIndex(index)
    }
  }, [])

  return (
    <Box>
      {/* Header */}
      {showHeader && (
        <Box sx={{ mb: 3 }}>
          <GameDiscoverHeader
            title={config.title}
            description={`Discover public ${mediaType} across ecosystems.`}
            icon={config.icon}
            agentId={`discover-media-${mediaType}`}
          />
        </Box>
      )}

      {/* Filters */}
      <MediaFilterPanel
        mediaType={mediaType}
        search={searchInput}
        onSearchChange={(value) => {
          setSearchInput(value)
          debouncedSearchUpdate(value)
        }}
        selectedKind={selectedKind}
        onKindChange={(value) => updateParams({ kind: value || null })}
        selectedEcosystem={selectedEcosystem}
        onEcosystemChange={!isEcosystemScoped ? (value) => updateParams({ ecosystem: value || null }) : undefined}
        sortBy={sortBy}
        onSortChange={(value) => updateParams({ sort: value })}
        filters={filters}
        showKindFilter={showKindFilter}
        showEcosystemFilter={showEcosystemFilter && !isEcosystemScoped}
        compact={isEcosystemScoped || isAgentScoped}
      />

      {/* Density controls only matter once there's something to lay out. */}
      {(showPerPageControl || showThumbnailSizeControl) && hasResults && (
        <Stack
          direction={{ xs: 'column', sm: 'row' }}
          spacing={1.5}
          justifyContent="flex-end"
          sx={{ mb: 2.5 }}
        >
          {showPerPageControl && (
            <Box sx={{ minWidth: { xs: '100%', sm: 150 } }}>
              <GameSelect
                id="media-per-page"
                label="Per Page"
                ariaLabel="Items per page"
                value={itemsPerPage.toString()}
                options={PER_PAGE_OPTIONS.map((value) => ({
                  value: value.toString(),
                  label: `${value} items`,
                }))}
                onChange={(value) => updateParams({ perPage: value })}
              />
            </Box>
          )}

          {showThumbnailSizeControl && (
            <Box sx={{ minWidth: { xs: '100%', sm: 170 } }}>
              <GameSelect
                id="media-thumbnail-size"
                label="Thumbnail Size"
                ariaLabel="Thumbnail size"
                value={thumbnailSize}
                options={[
                  { value: 'small', label: 'Small (dense)' },
                  { value: 'large', label: 'Large (comfortable)' },
                ]}
                onChange={(value) => updateParams({ thumbSize: value, view: value })}
              />
            </Box>
          )}
        </Stack>
      )}

      {!mediaLoading && mediaData && (
        <DiscoverResultsToolbar
          shown={mediaData.results.length}
          total={mediaData.total}
          entityName={mediaType}
          onClearFilters={(search || selectedKind || selectedEcosystem || sortBy !== 'recent')
            ? () => updateParams({ search: null, kind: null, ecosystem: null, sort: 'recent', page: null })
            : undefined}
        />
      )}

      {/* Error state */}
      {mediaError && (
        <Alert severity="error" sx={{ mb: 3 }}>
          Failed to load media. Please try again later.
        </Alert>
      )}

      {/* Empty state */}
      {!mediaLoading && mediaData && mediaData.results.length === 0 && (
        <GameCard
          variant="default"
          size="lg"
          sx={{
            p: 4,
            textAlign: 'center',
          }}
        >
          <EmptyIcon
            sx={{
              fontSize: 64,
              color: 'var(--game-text-muted)',
              mb: 2,
            }}
          />
          <Typography
            variant="h6"
            sx={{
              color: 'var(--game-text-secondary)',
              fontFamily: 'var(--game-font-body)',
            }}
          >
            {hasActiveFilters
              ? `No ${config.emptyNoun} found. Try adjusting your filters.`
              : `No public ${config.emptyNoun} yet.`}
          </Typography>
          {hasActiveFilters && (
            <Button
              variant="outlined"
              onClick={() => updateParams({ search: null, kind: null, ecosystem: null, sort: 'recent', page: null })}
              sx={{
                mt: 2,
                borderColor: 'var(--game-primary)',
                color: 'var(--game-primary)',
                '&:hover': {
                  borderColor: 'var(--game-primary)',
                  bgcolor: 'var(--game-surface-medium)',
                },
              }}
            >
              Clear Filters
            </Button>
          )}
        </GameCard>
      )}

      {/* Media grid */}
      {(mediaLoading || (mediaData && mediaData.results.length > 0)) && (
        <MediaGrid
          items={mediaData?.results || []}
          mediaType={mediaType}
          loading={mediaLoading}
          showSource={!isAgentScoped}
          gridColumns={resolvedGridColumns}
          spacing={gridSpacing}
          onItemClick={handleItemClick}
        />
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <Stack
          direction="row"
          justifyContent="center"
          sx={{ mt: 4 }}
        >
          <Pagination
            count={totalPages}
            page={page}
            onChange={(_, newPage) =>
              updateParams({ page: newPage > 1 ? newPage.toString() : null })
            }
            color="primary"
            size="large"
            sx={{
              '& .MuiPaginationItem-root': {
                color: 'var(--game-text-secondary)',
                '&.Mui-selected': {
                  bgcolor: 'var(--game-primary)',
                  color: 'black',
                  '&:hover': {
                    bgcolor: 'var(--game-primary)',
                  },
                },
                '&:hover': {
                  bgcolor: 'var(--game-surface-medium)',
                },
              },
            }}
          />
        </Stack>
      )}

      {/* Detail modals */}
      {mediaType === 'images' && (
        <ImageDetailModal
          open={modalOpen}
          onClose={handleModalClose}
          item={selectedItem}
          items={mediaData?.results || []}
          currentIndex={selectedIndex}
          onNavigate={handleNavigate}
        />
      )}

      {mediaType === 'videos' && (
        <VideoDetailModal
          open={modalOpen}
          onClose={handleModalClose}
          item={selectedItem}
        />
      )}

      {mediaType === 'audio' && (
        <AudioDetailModal
          open={modalOpen}
          onClose={handleModalClose}
          item={selectedItem}
        />
      )}
    </Box>
  )
}

export default MediaDiscoveryIndex
