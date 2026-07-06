import React from 'react'
import { Box, Grid } from '@mui/material'
import type { MediaItem, MediaType } from '../../types/media'
import { AudioCard } from './cards/AudioCard'
import { ImageCard } from './cards/ImageCard'
import { VideoCard } from './cards/VideoCard'
import { MediaCardSkeleton } from './skeletons/MediaCardSkeleton'
/**
 * MediaGrid Component
 *
 * Responsive grid layout for media cards.
 * Uses CSS Grid with masonry-like layout for images,
 * standard grid for videos/audio.
 */



export interface MediaGridProps {
  items: MediaItem[]
  mediaType: MediaType
  loading?: boolean
  /** Number of skeleton cards to show while loading */
  skeletonCount?: number
  /** Whether to show source info on cards */
  showSource?: boolean
  /** Grid columns configuration */
  gridColumns?: {
    xs?: number
    sm?: number
    md?: number
    lg?: number
    xl?: number
  }
  /** Custom spacing between items */
  spacing?: number
  /** Callback when an item is clicked */
  onItemClick?: (item: MediaItem) => void
}

// Default grid columns for each media type
const DEFAULT_COLUMNS: Record<MediaType, MediaGridProps['gridColumns']> = {
  images: { xs: 6, sm: 4, md: 3, lg: 2.4, xl: 2 },
  videos: { xs: 12, sm: 6, md: 4, lg: 3, xl: 3 },
  audio: { xs: 12, sm: 12, md: 6, lg: 6, xl: 4 },
}

export function MediaGrid({
  items,
  mediaType,
  loading = false,
  skeletonCount = 12,
  showSource = true,
  gridColumns,
  spacing = 2,
  onItemClick,
}: MediaGridProps) {
  const columns = gridColumns || DEFAULT_COLUMNS[mediaType]

  // For images, use CSS columns for masonry-like effect
  if (mediaType === 'images') {
    return (
      <Box
        sx={{
          columnCount: {
            xs: Math.round(12 / (columns?.xs || 6)),
            sm: Math.round(12 / (columns?.sm || 4)),
            md: Math.round(12 / (columns?.md || 3)),
            lg: Math.round(12 / (columns?.lg || 2.4)),
            xl: Math.round(12 / (columns?.xl || 2)),
          },
          columnGap: spacing,
        }}
      >
        {loading
          ? Array.from({ length: skeletonCount }, (_, i) => (
              <Box key={`skeleton-${i}`} sx={{ breakInside: 'avoid', mb: spacing }}>
                <MediaCardSkeleton mediaType={mediaType} />
              </Box>
            ))
          : items.map((item) => (
              <Box key={item.id} sx={{ breakInside: 'avoid', mb: spacing }}>
                <ImageCard
                  item={item}
                  showSource={showSource}
                  onClick={onItemClick ? () => onItemClick(item) : undefined}
                />
              </Box>
            ))}
      </Box>
    )
  }

  // For videos and audio, use standard grid
  const getGridSize = (size: number | undefined) => {
    if (size === undefined) return 12
    return Math.round(12 / (12 / size))
  }

  return (
    <Grid container spacing={spacing}>
      {loading
        ? Array.from({ length: skeletonCount }, (_, i) => (
            <Grid
              item
              key={`skeleton-${i}`}
              xs={columns?.xs || 12}
              sm={columns?.sm || 6}
              md={columns?.md || 4}
              lg={columns?.lg || 3}
              xl={columns?.xl || 3}
            >
              <MediaCardSkeleton mediaType={mediaType} />
            </Grid>
          ))
        : items.map((item) => (
            <Grid
              item
              key={item.id}
              xs={columns?.xs || 12}
              sm={columns?.sm || 6}
              md={columns?.md || 4}
              lg={columns?.lg || 3}
              xl={columns?.xl || 3}
            >
              {mediaType === 'videos' && (
                <VideoCard
                  item={item}
                  showSource={showSource}
                  onClick={onItemClick ? () => onItemClick(item) : undefined}
                />
              )}
              {mediaType === 'audio' && (
                <AudioCard
                  item={item}
                  showSource={showSource}
                  onClick={onItemClick ? () => onItemClick(item) : undefined}
                />
              )}
            </Grid>
          ))}
    </Grid>
  )
}

export default MediaGrid
