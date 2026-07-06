import React, { useCallback, useEffect, useState } from 'react'
import AvatarIcon from '@mui/icons-material/AccountCircle'
import HeroIcon from '@mui/icons-material/Article'
import AttachmentIcon from '@mui/icons-material/AttachFile'
import GeneratedIcon from '@mui/icons-material/AutoAwesome'
import LogoIcon from '@mui/icons-material/Business'
import PrevIcon from '@mui/icons-material/ChevronLeft'
import NextIcon from '@mui/icons-material/ChevronRight'
import CloseIcon from '@mui/icons-material/Close'
import GalleryIcon from '@mui/icons-material/Collections'
import DocumentIcon from '@mui/icons-material/Description'
import DownloadIcon from '@mui/icons-material/Download'
import ImageIcon from '@mui/icons-material/Image'
import InfoIcon from '@mui/icons-material/Info'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import CoverIcon from '@mui/icons-material/Wallpaper'
import ZoomInIcon from '@mui/icons-material/ZoomIn'
import ZoomOutIcon from '@mui/icons-material/ZoomOut'
import {
  Box,
  DialogContent,
  Fade,
  IconButton,
  Skeleton,
  Stack,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { Link } from 'react-router-dom'
import { formatFileSize, getMediaImageUrl } from '../../../api/media'
import { GameChip, GameDialog, GameOptimizedImage } from '../../game'
import type { MediaItem } from '../../../types/media'
/**
 * ImageDetailModal Component
 *
 * Lightbox-style modal for viewing images at full size with
 * navigation, zoom, and metadata display.
 */

// Get display info for lf_kind
function getKindInfo(lfKind: string): { label: string; icon: React.ReactNode; color: string } {
  const kind = lfKind?.toLowerCase() || ''
  if (kind === 'avatar') return { label: 'Avatar', icon: <AvatarIcon sx={{ fontSize: 16 }} />, color: 'var(--game-primary)' }
  if (kind === 'logo') return { label: 'Logo', icon: <LogoIcon sx={{ fontSize: 16 }} />, color: 'var(--game-warning)' }
  if (kind === 'cover_photo' || kind === 'branding') return { label: 'Cover', icon: <CoverIcon sx={{ fontSize: 16 }} />, color: 'var(--game-accent)' }
  if (kind === 'generated' || kind === 'generated_image') return { label: 'AI Generated', icon: <GeneratedIcon sx={{ fontSize: 16 }} />, color: 'var(--game-success)' }
  if (kind === 'hero_image') return { label: 'Hero Image', icon: <HeroIcon sx={{ fontSize: 16 }} />, color: 'var(--game-info)' }
  if (kind === 'gallery') return { label: 'Gallery', icon: <GalleryIcon sx={{ fontSize: 16 }} />, color: 'var(--game-text-secondary)' }
  if (kind === 'document' || kind === 'authored_document' || kind === 'vector_source') return { label: 'Document', icon: <DocumentIcon sx={{ fontSize: 16 }} />, color: 'var(--game-text-secondary)' }
  if (kind === 'chat_attachment') return { label: 'Attachment', icon: <AttachmentIcon sx={{ fontSize: 16 }} />, color: 'var(--game-text-muted)' }
  const displayKind = kind.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase())
  return { label: displayKind || 'Image', icon: <ImageIcon sx={{ fontSize: 16 }} />, color: 'var(--game-text-muted)' }
}

export interface ImageDetailModalProps {
  open: boolean
  onClose: () => void
  item: MediaItem | null
  /** List of items for navigation */
  items?: MediaItem[]
  /** Current index in the items list */
  currentIndex?: number
  /** Callback when navigating to a different item */
  onNavigate?: (index: number) => void
}

export function ImageDetailModal({
  open,
  onClose,
  item,
  items = [],
  currentIndex = 0,
  onNavigate,
}: ImageDetailModalProps) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))

  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState(false)
  const [zoom, setZoom] = useState(1)
  const [showInfo, setShowInfo] = useState(true)

  // Reset state when item changes
  useEffect(() => {
    setLoaded(false)
    setError(false)
    setZoom(1)
  }, [item?.id])

  const canNavigate = items.length > 1 && onNavigate
  const hasPrev = canNavigate && currentIndex > 0
  const hasNext = canNavigate && currentIndex < items.length - 1

  const handlePrev = useCallback(() => {
    if (hasPrev && onNavigate) {
      onNavigate(currentIndex - 1)
    }
  }, [hasPrev, currentIndex, onNavigate])

  const handleNext = useCallback(() => {
    if (hasNext && onNavigate) {
      onNavigate(currentIndex + 1)
    }
  }, [hasNext, currentIndex, onNavigate])

  // Keyboard navigation
  useEffect(() => {
    if (!open) return

    const handleKeyDown = (e: KeyboardEvent) => {
      switch (e.key) {
        case 'ArrowLeft':
          handlePrev()
          break
        case 'ArrowRight':
          handleNext()
          break
        case 'Escape':
          onClose()
          break
        case '+':
        case '=':
          setZoom((z) => Math.min(z + 0.25, 3))
          break
        case '-':
          setZoom((z) => Math.max(z - 0.25, 0.5))
          break
        case '0':
          setZoom(1)
          break
        case 'i':
          setShowInfo((s) => !s)
          break
      }
    }

    window.addEventListener('keydown', handleKeyDown)
    return () => window.removeEventListener('keydown', handleKeyDown)
  }, [open, handlePrev, handleNext, onClose])

  if (!item) return null

  const imageUrl = getMediaImageUrl(item.canonical_key)
  const displayTitle = item.summary?.title || item.filename

  const handleDownload = () => {
    const link = document.createElement('a')
    link.href = imageUrl
    link.download = item.filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
  }

  return (
    <GameDialog compat
      open={open}
      onClose={onClose}
      maxWidth={false}
      fullScreen={isMobile}
      PaperProps={{
        sx: {
          bgcolor: 'rgba(0, 0, 0, 0.95)',
          backgroundImage: 'none',
          maxWidth: '95vw',
          maxHeight: '95vh',
          m: isMobile ? 0 : 2,
        },
      }}
    >
      <DialogContent
        sx={{
          p: 0,
          display: 'flex',
          flexDirection: 'column',
          height: isMobile ? '100vh' : '90vh',
          minWidth: isMobile ? '100vw' : '80vw',
          overflow: 'hidden',
          position: 'relative',
        }}
      >
        {/* Top toolbar */}
        <Box
          sx={{
            position: 'absolute',
            top: 0,
            left: 0,
            right: 0,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            p: 1,
            zIndex: 10,
            background: 'linear-gradient(to bottom, rgba(0,0,0,0.7), transparent)',
          }}
        >
          <Stack direction="row" spacing={1} alignItems="center">
            {canNavigate && (
              <Typography variant="body2" sx={{ color: 'white', opacity: 0.7 }}>
                {currentIndex + 1} / {items.length}
              </Typography>
            )}
          </Stack>

          <Stack direction="row" spacing={0.5}>
            <IconButton
              size="small"
              onClick={() => setZoom((z) => Math.max(z - 0.25, 0.5))}
              sx={{ color: 'white' }}
              title="Zoom out (-)"
            >
              <ZoomOutIcon />
            </IconButton>
            <Typography
              variant="caption"
              sx={{ color: 'white', alignSelf: 'center', minWidth: 40, textAlign: 'center' }}
            >
              {Math.round(zoom * 100)}%
            </Typography>
            <IconButton
              size="small"
              onClick={() => setZoom((z) => Math.min(z + 0.25, 3))}
              sx={{ color: 'white' }}
              title="Zoom in (+)"
            >
              <ZoomInIcon />
            </IconButton>
            <IconButton
              size="small"
              onClick={() => setShowInfo((s) => !s)}
              sx={{ color: showInfo ? 'var(--game-primary)' : 'white' }}
              title="Toggle info (i)"
            >
              <InfoIcon />
            </IconButton>
            <IconButton
              size="small"
              component="a"
              href={imageUrl}
              target="_blank"
              rel="noopener noreferrer"
              sx={{ color: 'white' }}
              title="Open in new tab"
            >
              <OpenInNewIcon />
            </IconButton>
            <IconButton
              size="small"
              onClick={handleDownload}
              sx={{ color: 'white' }}
              title="Download"
            >
              <DownloadIcon />
            </IconButton>
            <IconButton size="small" onClick={onClose} sx={{ color: 'white' }} title="Close (Esc)">
              <CloseIcon />
            </IconButton>
          </Stack>
        </Box>

        {/* Navigation arrows */}
        {hasPrev && (
          <IconButton
            onClick={handlePrev}
            sx={{
              position: 'absolute',
              left: 8,
              top: '50%',
              transform: 'translateY(-50%)',
              zIndex: 10,
              bgcolor: 'rgba(0,0,0,0.5)',
              color: 'white',
              '&:hover': { bgcolor: 'rgba(0,0,0,0.7)' },
            }}
          >
            <PrevIcon fontSize="large" />
          </IconButton>
        )}

        {hasNext && (
          <IconButton
            onClick={handleNext}
            sx={{
              position: 'absolute',
              right: 8,
              top: '50%',
              transform: 'translateY(-50%)',
              zIndex: 10,
              bgcolor: 'rgba(0,0,0,0.5)',
              color: 'white',
              '&:hover': { bgcolor: 'rgba(0,0,0,0.7)' },
            }}
          >
            <NextIcon fontSize="large" />
          </IconButton>
        )}

        {/* Image container */}
        <Box
          sx={{
            flex: 1,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            overflow: 'auto',
            p: 2,
          }}
        >
          {!loaded && !error && (
            <Skeleton
              variant="rectangular"
              sx={{
                width: '60%',
                height: '60%',
                bgcolor: 'rgba(255,255,255,0.1)',
              }}
            />
          )}

          {error && (
            <Typography sx={{ color: 'var(--game-error)' }}>Failed to load image</Typography>
          )}

          <GameOptimizedImage
            src={imageUrl}
            alt={displayTitle}
            mode="full"
            loading="eager"
            onLoad={() => setLoaded(true)}
            onError={() => setError(true)}
            boxProps={{
              sx: {
                maxWidth: '100%',
                maxHeight: '100%',
                objectFit: 'contain',
                transform: `scale(${zoom})`,
                transition: 'transform 0.2s',
                display: loaded && !error ? 'block' : 'none',
                cursor: zoom > 1 ? 'move' : 'default',
              },
            }}
          />
        </Box>

        {/* Bottom info panel */}
        <Fade in={showInfo}>
          <Box
            sx={{
              position: 'absolute',
              bottom: 0,
              left: 0,
              right: 0,
              p: 2,
              background: 'linear-gradient(to top, rgba(0,0,0,0.85), transparent)',
            }}
          >
            <Typography
              variant="h6"
              sx={{
                color: 'white',
                fontWeight: 500,
                mb: 0.5,
              }}
            >
              {displayTitle}
            </Typography>

            {item.summary?.description && (
              <Typography
                variant="body2"
                sx={{
                  color: 'rgba(255,255,255,0.7)',
                  mb: 1,
                  maxHeight: 60,
                  overflow: 'hidden',
                }}
              >
                {item.summary.description}
              </Typography>
            )}

            <Stack direction="row" spacing={1} flexWrap="wrap" alignItems="center" useFlexGap>
              {/* Image type/kind badge */}
              {item.lf_kind && (
                <GameChip
                  icon={getKindInfo(item.lf_kind).icon as React.ReactElement}
                  label={getKindInfo(item.lf_kind).label}
                  size="small"
                  sx={{
                    bgcolor: 'rgba(0,0,0,0.5)',
                    color: getKindInfo(item.lf_kind).color,
                    border: `1px solid ${getKindInfo(item.lf_kind).color}`,
                    '& .MuiChip-icon': { color: getKindInfo(item.lf_kind).color },
                  }}
                />
              )}
              {item.dimensions && (
                <Typography variant="caption" sx={{ color: 'rgba(255,255,255,0.6)' }}>
                  {item.dimensions.width} x {item.dimensions.height}
                </Typography>
              )}
              <Typography variant="caption" sx={{ color: 'rgba(255,255,255,0.6)' }}>
                {formatFileSize(item.size_bytes)}
              </Typography>
              {item.ecosystem_name && (
                <GameChip
                  label={item.ecosystem_name}
                  size="small"
                  component={Link}
                  to={`/discover/ecosystem/${item.ecosystem_slug}`}
                  clickable
                  sx={{
                    bgcolor: 'rgba(0,188,212,0.2)',
                    color: 'var(--game-primary)',
                    border: '1px solid var(--game-primary)',
                    '&:hover': { bgcolor: 'rgba(0,188,212,0.3)' },
                  }}
                />
              )}
              {item.agent_name && (
                <GameChip
                  label={item.agent_name}
                  size="small"
                  component={Link}
                  to={`/discover/agent/${item.agent_slug}`}
                  clickable
                  sx={{
                    bgcolor: 'rgba(255,152,0,0.15)',
                    color: 'var(--game-warning)',
                    border: '1px solid var(--game-warning)',
                    '&:hover': { bgcolor: 'rgba(255,152,0,0.25)' },
                  }}
                />
              )}
              {item.summary?.tags?.slice(0, 3).map((tag) => (
                <GameChip
                  key={tag}
                  label={tag}
                  size="small"
                  variant="outlined"
                  sx={{
                    borderColor: 'rgba(255,255,255,0.3)',
                    color: 'rgba(255,255,255,0.7)',
                  }}
                />
              ))}
            </Stack>
          </Box>
        </Fade>
      </DialogContent>
    </GameDialog>
  )
}

export default ImageDetailModal
