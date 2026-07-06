import React, { useState } from 'react'
import AvatarIcon from '@mui/icons-material/AccountCircle'
import HeroIcon from '@mui/icons-material/Article'
import AttachmentIcon from '@mui/icons-material/AttachFile'
import GeneratedIcon from '@mui/icons-material/AutoAwesome'
import LogoIcon from '@mui/icons-material/Business'
import GalleryIcon from '@mui/icons-material/Collections'
import DocumentIcon from '@mui/icons-material/Description'
import ImageIcon from '@mui/icons-material/Image'
import NewsletterIcon from '@mui/icons-material/Newspaper'
import CoverIcon from '@mui/icons-material/Wallpaper'
import {
  Box,
  Skeleton,
  Stack,
  Typography,
  alpha
} from '@mui/material'
import { Link } from 'react-router-dom'
import { getMediaImageUrl } from '../../../api/media'
import { GameOptimizedImage } from '../../game'
import type { MediaItem } from '../../../types/media'
import { keyboardClickable } from '../../../utils/a11y'
/**
 * ImageCard Component
 *
 * Pinterest-style image card with variable height based on aspect ratio,
 * hover overlay with title/source, and lazy loading.
 */



// Get display info for lf_kind
function getKindInfo(lfKind: string): { label: string; icon: React.ReactNode; color: string } {
  const kind = lfKind?.toLowerCase() || ''

  if (kind === 'avatar') return { label: 'Avatar', icon: <AvatarIcon sx={{ fontSize: 12 }} />, color: 'var(--game-primary)' }
  if (kind === 'logo') return { label: 'Logo', icon: <LogoIcon sx={{ fontSize: 12 }} />, color: 'var(--game-warning)' }
  if (kind === 'cover_photo' || kind === 'branding') return { label: 'Cover', icon: <CoverIcon sx={{ fontSize: 12 }} />, color: 'var(--game-accent)' }
  if (kind === 'generated' || kind === 'generated_image') return { label: 'AI Generated', icon: <GeneratedIcon sx={{ fontSize: 12 }} />, color: 'var(--game-success)' }
  if (kind === 'hero_image') return { label: 'Hero', icon: <HeroIcon sx={{ fontSize: 12 }} />, color: 'var(--game-info)' }
  if (kind === 'gallery') return { label: 'Gallery', icon: <GalleryIcon sx={{ fontSize: 12 }} />, color: 'var(--game-text-secondary)' }
  if (kind === 'document' || kind === 'authored_document' || kind === 'vector_source') return { label: 'Document', icon: <DocumentIcon sx={{ fontSize: 12 }} />, color: 'var(--game-text-secondary)' }
  if (kind === 'chat_attachment') return { label: 'Attachment', icon: <AttachmentIcon sx={{ fontSize: 12 }} />, color: 'var(--game-text-muted)' }
  if (kind === 'newsletter') return { label: 'Newsletter', icon: <NewsletterIcon sx={{ fontSize: 12 }} />, color: 'var(--game-accent)' }

  // Fallback - show the raw kind with proper casing
  const displayKind = kind.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())
  return { label: displayKind || 'Image', icon: <ImageIcon sx={{ fontSize: 12 }} />, color: 'var(--game-text-muted)' }
}

export interface ImageCardProps {
  item: MediaItem
  /** Whether to show the ecosystem/agent source info */
  showSource?: boolean
  /** onClick handler for the card */
  onClick?: () => void
}

export function ImageCard({ item, showSource = true, onClick }: ImageCardProps) {
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState(false)

  // Calculate aspect ratio for height
  const aspectRatio = item.dimensions
    ? item.dimensions.height / item.dimensions.width
    : 1

  // Clamp aspect ratio to reasonable bounds
  const clampedRatio = Math.max(0.5, Math.min(aspectRatio, 2))

  // Preview pipeline: thumbnail first, with responsive upgrades.
  const previewImageUrl = item.thumbnail_url || getMediaImageUrl(item.canonical_key)
  const displayTitle = item.summary?.title || item.filename

  return (
    <Box
      component={onClick ? 'div' : Link}
      to={onClick ? undefined : `/discover/images/${item.id}`}
      onClick={onClick}
      {...(onClick ? keyboardClickable(onClick) : {})}
      aria-label={onClick ? `Open ${displayTitle}` : undefined}
      sx={{
        display: 'block',
        position: 'relative',
        borderRadius: 2,
        overflow: 'hidden',
        bgcolor: 'var(--game-surface-dark)',
        cursor: 'pointer',
        textDecoration: 'none',
        transition: 'transform 0.2s, box-shadow 0.2s',
        '&:hover': {
          transform: 'translateY(-4px)',
          boxShadow: `0 8px 24px ${alpha('#000', 0.3)}`,
          '& .image-overlay': {
            opacity: 1,
          },
        },
      }}
    >
      {/* Image container with dynamic height */}
      <Box
        sx={{
          position: 'relative',
          width: '100%',
          paddingBottom: `${clampedRatio * 100}%`,
          bgcolor: 'var(--game-surface-medium)',
        }}
      >
        {/* Loading skeleton */}
        {!loaded && !error && (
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

        {/* Error state */}
        {error && (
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
            <ImageIcon sx={{ fontSize: 48, color: 'var(--game-text-muted)' }} />
          </Box>
        )}

        {/* Image */}
        <GameOptimizedImage
          src={previewImageUrl}
          alt={displayTitle}
          mode="preview"
          sizes="(max-width: 600px) 50vw, (max-width: 900px) 33vw, (max-width: 1200px) 25vw, 20vw"
          onLoad={() => setLoaded(true)}
          onError={() => setError(true)}
          boxProps={{
            sx: {
              position: 'absolute',
              top: 0,
              left: 0,
              width: '100%',
              height: '100%',
              objectFit: 'cover',
              opacity: loaded && !error ? 1 : 0,
              transition: 'opacity 0.3s',
            },
          }}
        />

        {/* Hover overlay */}
        <Box
          className="image-overlay"
          sx={{
            position: 'absolute',
            bottom: 0,
            left: 0,
            right: 0,
            background: 'linear-gradient(transparent, rgba(0,0,0,0.8))',
            opacity: 0,
            transition: 'opacity 0.2s',
            p: 1.5,
            pt: 4,
          }}
        >
          <Typography
            variant="body2"
            sx={{
              color: 'white',
              fontWeight: 500,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {displayTitle}
          </Typography>

          {showSource && (
            <Stack direction="row" spacing={1} alignItems="center" sx={{ mt: 0.5 }}>
              {item.agent_name && (
                <Typography variant="caption" sx={{ color: 'var(--game-primary)' }}>
                  {item.agent_name}
                </Typography>
              )}
              {item.agent_name && item.ecosystem_name && (
                <Typography variant="caption" sx={{ color: 'rgba(255,255,255,0.5)' }}>
                  /
                </Typography>
              )}
              {item.ecosystem_name && (
                <Typography variant="caption" sx={{ color: 'rgba(255,255,255,0.6)' }}>
                  {item.ecosystem_name}
                </Typography>
              )}
            </Stack>
          )}
        </Box>
      </Box>

      {/* Kind badge - shows what the image is for */}
      {item.lf_kind && (
        <Box
          sx={{
            position: 'absolute',
            top: 8,
            left: 8,
            bgcolor: 'rgba(0,0,0,0.7)',
            borderRadius: 1,
            px: 0.75,
            py: 0.25,
            display: 'flex',
            alignItems: 'center',
            gap: 0.5,
            backdropFilter: 'blur(4px)',
          }}
        >
          <Box sx={{ color: getKindInfo(item.lf_kind).color, display: 'flex', alignItems: 'center' }}>
            {getKindInfo(item.lf_kind).icon}
          </Box>
          <Typography variant="caption" sx={{ color: 'white', fontSize: '0.65rem', fontWeight: 500 }}>
            {getKindInfo(item.lf_kind).label}
          </Typography>
        </Box>
      )}

      {/* Dimensions badge */}
      {item.dimensions && (
        <Box
          sx={{
            position: 'absolute',
            top: 8,
            right: 8,
            bgcolor: 'rgba(0,0,0,0.6)',
            borderRadius: 1,
            px: 0.75,
            py: 0.25,
          }}
        >
          <Typography variant="caption" sx={{ color: 'white', fontSize: '0.7rem' }}>
            {item.dimensions.width} x {item.dimensions.height}
          </Typography>
        </Box>
      )}
    </Box>
  )
}

export default ImageCard
