import React, { useState } from 'react'
import PlayIcon from '@mui/icons-material/PlayArrow'
import VideoIcon from '@mui/icons-material/VideoLibrary'
import {
  Box,
  Skeleton,
  Stack,
  Typography,
  alpha
} from '@mui/material'
import { Link } from 'react-router-dom'
import { formatDuration, formatFileSize, getMediaImageUrl } from '../../../api/media'
import { GameOptimizedImage } from '../../game'
import type { MediaItem } from '../../../types/media'
import { keyboardClickable } from '../../../utils/a11y'
/**
 * VideoCard Component
 *
 * YouTube-style video card with 16:9 thumbnail, duration badge,
 * play button overlay, and title/source info.
 */



export interface VideoCardProps {
  item: MediaItem
  /** Whether to show the ecosystem/agent source info */
  showSource?: boolean
  /** onClick handler for the card */
  onClick?: () => void
}

export function VideoCard({ item, showSource = true, onClick }: VideoCardProps) {
  const [thumbnailLoaded, setThumbnailLoaded] = useState(false)
  const [thumbnailError, setThumbnailError] = useState(false)

  const thumbnailUrl = item.thumbnail_url || getMediaImageUrl(item.canonical_key)
  const displayTitle = item.summary?.title || item.filename

  return (
    <Box
      component={onClick ? 'div' : Link}
      to={onClick ? undefined : `/discover/videos/${item.id}`}
      onClick={onClick}
      {...(onClick ? keyboardClickable(onClick) : {})}
      aria-label={onClick ? `Open ${displayTitle}` : undefined}
      sx={{
        display: 'block',
        borderRadius: 2,
        overflow: 'hidden',
        bgcolor: 'var(--game-surface-dark)',
        cursor: 'pointer',
        textDecoration: 'none',
        transition: 'transform 0.2s, box-shadow 0.2s',
        '&:hover': {
          transform: 'translateY(-4px)',
          boxShadow: `0 8px 24px ${alpha('#000', 0.3)}`,
          '& .play-overlay': {
            opacity: 1,
            transform: 'scale(1)',
          },
          '& .video-thumbnail': {
            transform: 'scale(1.05)',
          },
        },
      }}
    >
      {/* Thumbnail container with 16:9 aspect ratio */}
      <Box
        sx={{
          position: 'relative',
          width: '100%',
          paddingBottom: '56.25%', // 16:9 aspect ratio
          bgcolor: 'var(--game-surface-medium)',
          overflow: 'hidden',
        }}
      >
        {/* Loading skeleton */}
        {!thumbnailLoaded && !thumbnailError && (
          <Skeleton
            variant="rectangular"
            sx={{
              position: 'absolute',
              top: 0,
              left: 0,
              width: '100%',
              height: '100%',
              bgcolor: 'var(--game-surface-medium)',
            }}
          />
        )}

        {/* Error/placeholder state */}
        {thumbnailError && (
          <Box
            sx={{
              position: 'absolute',
              top: 0,
              left: 0,
              width: '100%',
              height: '100%',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              bgcolor: 'var(--game-surface-medium)',
            }}
          >
            <VideoIcon sx={{ fontSize: 48, color: 'var(--game-text-muted)' }} />
          </Box>
        )}

        {/* Thumbnail image */}
        <GameOptimizedImage
          src={thumbnailUrl}
          alt={displayTitle}
          mode="preview"
          className="video-thumbnail"
          sizes="(max-width: 600px) 100vw, (max-width: 1200px) 50vw, 33vw"
          onLoad={() => setThumbnailLoaded(true)}
          onError={() => setThumbnailError(true)}
          boxProps={{
            sx: {
              position: 'absolute',
              top: 0,
              left: 0,
              width: '100%',
              height: '100%',
              objectFit: 'cover',
              opacity: thumbnailLoaded && !thumbnailError ? 1 : 0,
              transition: 'opacity 0.3s, transform 0.3s',
            },
          }}
        />

        {/* Play button overlay */}
        <Box
          className="play-overlay"
          sx={{
            position: 'absolute',
            top: '50%',
            left: '50%',
            transform: 'translate(-50%, -50%) scale(0.9)',
            width: 56,
            height: 56,
            borderRadius: '50%',
            bgcolor: 'rgba(0,0,0,0.75)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            opacity: 0.8,
            transition: 'opacity 0.2s, transform 0.2s',
          }}
        >
          <PlayIcon sx={{ fontSize: 32, color: 'white' }} />
        </Box>

        {/* Duration badge */}
        {item.duration_seconds && (
          <Box
            sx={{
              position: 'absolute',
              bottom: 8,
              right: 8,
              bgcolor: 'rgba(0,0,0,0.85)',
              borderRadius: 1,
              px: 0.75,
              py: 0.25,
            }}
          >
            <Typography
              variant="caption"
              sx={{
                color: 'white',
                fontSize: '0.75rem',
                fontWeight: 500,
                fontFamily: 'monospace',
              }}
            >
              {formatDuration(item.duration_seconds)}
            </Typography>
          </Box>
        )}
      </Box>

      {/* Info section */}
      <Box sx={{ p: 1.5 }}>
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-primary)',
            fontWeight: 500,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            display: '-webkit-box',
            WebkitLineClamp: 2,
            WebkitBoxOrient: 'vertical',
            lineHeight: 1.4,
            minHeight: '2.8em',
          }}
        >
          {displayTitle}
        </Typography>

        {showSource && (item.agent_name || item.ecosystem_name) && (
          <Stack direction="row" spacing={1} alignItems="center" sx={{ mt: 1 }}>
            {item.agent_name && (
              <Typography variant="caption" sx={{ color: 'var(--game-primary)' }}>
                {item.agent_name}
              </Typography>
            )}
            {item.agent_name && item.ecosystem_name && (
              <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
                /
              </Typography>
            )}
            {item.ecosystem_name && (
              <Typography variant="caption" sx={{ color: 'var(--game-text-secondary)' }}>
                {item.ecosystem_name}
              </Typography>
            )}
          </Stack>
        )}

        {/* File size */}
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            display: 'block',
            mt: 0.5,
          }}
        >
          {formatFileSize(item.size_bytes)}
        </Typography>
      </Box>
    </Box>
  )
}

export default VideoCard
