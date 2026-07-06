import React, { useCallback, useState } from 'react'
import AudioIcon from '@mui/icons-material/AudioFile'
import CloseIcon from '@mui/icons-material/Close'
import CodeIcon from '@mui/icons-material/Code'
import CopyIcon from '@mui/icons-material/ContentCopy'
import JsonIcon from '@mui/icons-material/DataObject'
import DocumentIcon from '@mui/icons-material/Description'
import DownloadIcon from '@mui/icons-material/Download'
import ArchiveIcon from '@mui/icons-material/Folder'
import FullscreenIcon from '@mui/icons-material/Fullscreen'
import ImageIcon from '@mui/icons-material/Image'
import FileIcon from '@mui/icons-material/InsertDriveFile'
import OpenIcon from '@mui/icons-material/OpenInNew'
import PauseIcon from '@mui/icons-material/Pause'
import PdfIcon from '@mui/icons-material/PictureAsPdf'
import PlayIcon from '@mui/icons-material/PlayArrow'
import CsvIcon from '@mui/icons-material/TableChart'
import VideoIcon from '@mui/icons-material/VideoFile'
import ZoomInIcon from '@mui/icons-material/ZoomIn'
import ZoomOutIcon from '@mui/icons-material/ZoomOut'
import {
  Box,
  Chip,
  CircularProgress,
  Dialog,
  DialogContent,
  IconButton,
  Typography,
  alpha,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameChip, GameDialog, GameTooltip } from '../game'
/**
 * GameMediaRenderer Component
 *
 * Game-themed multimodal content renderer for images, documents, files,
 * and other media types within chat messages.
 */

// =============================================================================
// TYPES
// =============================================================================

export type MediaType =
  | 'image'
  | 'pdf'
  | 'document'
  | 'code'
  | 'audio'
  | 'video'
  | 'json'
  | 'csv'
  | 'archive'
  | 'file'

export interface MediaItem {
  /** Unique ID */
  id: string
  /** Display name */
  name: string
  /** URL or base64 data */
  url?: string
  /** Base64 data (for inline content) */
  data?: string
  /**
   * Inline content payload — markdown snippet or plain string to render
   * inside the bubble when there's no URL to link out to. Distinct from
   * `data` (which expects base64).
   */
  content?: string
  /** MIME type */
  mimeType?: string
  /** File size in bytes */
  size?: number
  /** Media type */
  type?: MediaType
  /** Preview URL (for thumbnails) */
  previewUrl?: string
  /** Alias for previewUrl used by the attachment/image mapping paths. */
  thumbnail?: string
  /** Alt text for images */
  alt?: string
  /** Caption */
  caption?: string
  /** Width (for images/videos) */
  width?: number
  /** Height (for images/videos) */
  height?: number
  /** Combined dimensions struct — alternative to width/height when that's how the source shaped it. */
  dimensions?: { width?: number; height?: number }
  /** Duration in seconds (for audio/video) */
  duration?: number
}

export interface GameMediaRendererProps {
  /** Media items to render */
  items: MediaItem[]
  /** Layout mode */
  layout?: 'grid' | 'list' | 'inline' | 'gallery'
  /** Maximum items to show before "show more" */
  maxVisible?: number
  /** Size variant */
  size?: 'small' | 'medium' | 'large'
  /** Whether to allow download */
  allowDownload?: boolean
  /** Whether to allow fullscreen */
  allowFullscreen?: boolean
  /** Called when an item is clicked */
  onClick?: (item: MediaItem) => void
  /** Called when download is clicked */
  onDownload?: (item: MediaItem) => void
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const MediaContainer = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $layout: string }>(({ $layout }) => ({
  display: $layout === 'grid' ? 'grid' : $layout === 'inline' ? 'inline-flex' : 'flex',
  flexDirection: $layout === 'list' ? 'column' : 'row',
  flexWrap: $layout === 'grid' || $layout === 'gallery' ? 'wrap' : 'nowrap',
  gap: '8px',
  gridTemplateColumns: $layout === 'grid' ? 'repeat(auto-fill, minmax(120px, 1fr))' : undefined,
}))

const MediaCard = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $size: string; $type: MediaType }>(({ $size, $type }) => {
  const sizes: Record<string, { width: number; height: number }> = {
    small: { width: 80, height: 80 },
    medium: { width: 160, height: 120 },
    large: { width: 280, height: 200 },
  }
  const { width, height } = sizes[$size] ?? sizes.medium

  return {
    position: 'relative',
    width: $type === 'file' ? 'auto' : width,
    minWidth: $type === 'file' ? 200 : undefined,
    height: $type === 'file' ? 'auto' : height,
    borderRadius: '10px',
    overflow: 'hidden',
    background: 'var(--game-surface-medium, rgba(15, 30, 50, 0.9))',
    border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
    cursor: 'pointer',
    transition: 'all 0.2s ease',

    '&:hover': {
      borderColor: 'var(--game-primary, #00f0ff)',
      boxShadow: '0 0 15px var(--game-primary-glow, rgba(0, 240, 255, 0.2))',
      transform: 'translateY(-2px)',

      '& .media-overlay': {
        opacity: 1,
      },
    },
  }
})

const ImagePreview = styled('img')({
  width: '100%',
  height: '100%',
  objectFit: 'cover',
  display: 'block',
})

const MediaOverlay = styled(Box)({
  position: 'absolute',
  inset: 0,
  background: 'linear-gradient(180deg, transparent 40%, rgba(0, 0, 0, 0.8) 100%)',
  display: 'flex',
  flexDirection: 'column',
  justifyContent: 'flex-end',
  padding: '8px',
  opacity: 0,
  transition: 'opacity 0.2s ease',
})

const MediaActions = styled(Box)({
  position: 'absolute',
  top: '8px',
  right: '8px',
  display: 'flex',
  gap: '4px',
})

const ActionBtn = styled(IconButton)({
  padding: '4px',
  background: 'rgba(0, 0, 0, 0.6)',
  color: 'var(--game-text-primary, #ffffff)',
  backdropFilter: 'blur(4px)',
  '&:hover': {
    background: 'var(--game-primary, #00f0ff)',
    color: 'var(--game-surface-dark, #0a1929)',
  },
})

const MediaName = styled(Typography)({
  fontSize: '0.75rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-primary, #ffffff)',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
})

const MediaSize = styled(Typography)({
  fontSize: '0.65rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
})

const FileCard = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '10px',
  padding: '10px 14px',
  borderRadius: '10px',
  background: 'var(--game-surface-medium, rgba(15, 30, 50, 0.9))',
  border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.2))',
  cursor: 'pointer',
  transition: 'all 0.2s ease',

  '&:hover': {
    borderColor: 'var(--game-primary, #00f0ff)',
    background: 'rgba(0, 240, 255, 0.05)',
  },
})

const FileIcon_ = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $color: string }>(({ $color }) => ({
  width: '36px',
  height: '36px',
  borderRadius: '8px',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: alpha($color, 0.15),
  color: $color,
  flexShrink: 0,
}))

const FileInfo = styled(Box)({
  flex: 1,
  minWidth: 0,
})

const FileName = styled(Typography)({
  fontSize: '0.85rem',
  fontWeight: 600,
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
})

const FileMeta = styled(Typography)({
  fontSize: '0.7rem',
  fontFamily: 'var(--game-font-body)',
  color: 'var(--game-text-muted, #64748b)',
})

const TypeBadge = styled(Chip, { shouldForwardProp: shouldForwardTransientProp })<{ $color: string }>(({ $color }) => ({
  height: '18px',
  fontSize: '0.6rem',
  fontWeight: 600,
  background: alpha($color, 0.2),
  color: $color,
  border: 'none',
  textTransform: 'uppercase',
  '& .MuiChip-label': {
    padding: '0 6px',
  },
}))

const LoadingOverlay = styled(Box)({
  position: 'absolute',
  inset: 0,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: 'rgba(10, 25, 41, 0.8)',
})

const GalleryDialog = styled(Dialog)({
  '& .MuiDialog-paper': {
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.98))',
    border: '1px solid var(--game-border-medium, rgba(0, 240, 255, 0.3))',
    borderRadius: '12px',
    maxWidth: '90vw',
    maxHeight: '90vh',
  },
})

const GalleryImage = styled('img')({
  maxWidth: '100%',
  maxHeight: 'calc(90vh - 80px)',
  objectFit: 'contain',
  display: 'block',
  margin: '0 auto',
})

const GalleryHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'space-between',
  padding: '12px 16px',
  borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
})

const GalleryTitle = styled(Typography)({
  fontSize: '0.9rem',
  fontFamily: 'var(--game-font-heading)',
  color: 'var(--game-text-primary, #ffffff)',
})

const MoreIndicator = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '8px 12px',
  borderRadius: '8px',
  background: 'rgba(0, 240, 255, 0.1)',
  border: '1px dashed var(--game-border-medium, rgba(0, 240, 255, 0.3))',
  cursor: 'pointer',
  transition: 'all 0.2s ease',

  '&:hover': {
    borderColor: 'var(--game-primary, #00f0ff)',
    background: 'rgba(0, 240, 255, 0.15)',
  },
})

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

function detectMediaType(item: MediaItem): MediaType {
  if (item.type) return item.type

  const mimeType = item.mimeType?.toLowerCase() || ''
  const name = item.name?.toLowerCase() || ''

  if (mimeType.startsWith('image/') || /\.(jpg|jpeg|png|gif|webp|svg|bmp)$/i.test(name)) {
    return 'image'
  }
  if (mimeType === 'application/pdf' || name.endsWith('.pdf')) {
    return 'pdf'
  }
  if (mimeType.startsWith('audio/') || /\.(mp3|wav|ogg|m4a|flac)$/i.test(name)) {
    return 'audio'
  }
  if (mimeType.startsWith('video/') || /\.(mp4|webm|mov|avi|mkv)$/i.test(name)) {
    return 'video'
  }
  if (mimeType === 'application/json' || name.endsWith('.json')) {
    return 'json'
  }
  if (mimeType === 'text/csv' || name.endsWith('.csv')) {
    return 'csv'
  }
  if (/\.(js|ts|jsx|tsx|py|rb|go|rs|java|c|cpp|h|cs|php|swift)$/i.test(name)) {
    return 'code'
  }
  if (/\.(zip|tar|gz|rar|7z)$/i.test(name)) {
    return 'archive'
  }
  if (/\.(doc|docx|xls|xlsx|ppt|pptx|odt|ods|odp)$/i.test(name)) {
    return 'document'
  }

  return 'file'
}

function getMediaConfig(type: MediaType): { icon: React.ReactNode; color: string; label: string } {
  const config: Record<MediaType, { icon: React.ReactNode; color: string; label: string }> = {
    image: { icon: <ImageIcon />, color: '#4caf50', label: 'Image' },
    pdf: { icon: <PdfIcon />, color: '#f44336', label: 'PDF' },
    document: { icon: <DocumentIcon />, color: '#2196f3', label: 'Document' },
    code: { icon: <CodeIcon />, color: '#ff9800', label: 'Code' },
    audio: { icon: <AudioIcon />, color: '#9c27b0', label: 'Audio' },
    video: { icon: <VideoIcon />, color: '#e91e63', label: 'Video' },
    json: { icon: <JsonIcon />, color: '#00bcd4', label: 'JSON' },
    csv: { icon: <CsvIcon />, color: '#8bc34a', label: 'CSV' },
    archive: { icon: <ArchiveIcon />, color: '#795548', label: 'Archive' },
    file: { icon: <FileIcon />, color: '#607d8b', label: 'File' },
  }
  return config[type] || config.file
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`
}

function formatDuration(seconds: number): string {
  const mins = Math.floor(seconds / 60)
  const secs = Math.floor(seconds % 60)
  return `${mins}:${secs.toString().padStart(2, '0')}`
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameMediaRenderer({
  items,
  layout = 'grid',
  maxVisible = 6,
  size = 'medium',
  allowDownload = true,
  allowFullscreen = true,
  onClick,
  onDownload,
}: GameMediaRendererProps) {
  const [selectedItem, setSelectedItem] = useState<MediaItem | null>(null)
  const [showAll, setShowAll] = useState(false)
  const [loadingStates, setLoadingStates] = useState<Record<string, boolean>>({})

  const visibleItems = showAll ? items : items.slice(0, maxVisible)
  const hiddenCount = items.length - maxVisible

  const handleClick = useCallback(
    (item: MediaItem) => {
      const type = detectMediaType(item)
      if (type === 'image' && allowFullscreen) {
        setSelectedItem(item)
      }
      onClick?.(item)
    },
    [allowFullscreen, onClick]
  )

  const handleDownload = useCallback(
    (item: MediaItem, e: React.MouseEvent) => {
      e.stopPropagation()
      if (onDownload) {
        onDownload(item)
      } else if (item.url) {
        const link = document.createElement('a')
        link.href = item.url
        link.download = item.name
        link.click()
      }
    },
    [onDownload]
  )

  const handleImageLoad = (id: string) => {
    setLoadingStates((prev) => ({ ...prev, [id]: false }))
  }

  const handleImageError = (id: string) => {
    setLoadingStates((prev) => ({ ...prev, [id]: false }))
  }

  const renderMediaItem = (item: MediaItem) => {
    const type = detectMediaType(item)
    const { icon, color, label } = getMediaConfig(type)
    const isLoading = loadingStates[item.id]
    const src = item.data ? `data:${item.mimeType};base64,${item.data}` : item.url

    // Render file-type items differently
    if (type !== 'image' || !src) {
      return (
        <FileCard key={item.id} onClick={() => handleClick(item)}>
          <FileIcon_ $color={color}>{icon}</FileIcon_>
          <FileInfo>
            <FileName>{item.name}</FileName>
            <FileMeta>
              {item.size && formatFileSize(item.size)}
              {item.duration && ` • ${formatDuration(item.duration)}`}
            </FileMeta>
          </FileInfo>
          <TypeBadge $color={color} label={label} size="small" />
          {allowDownload && item.url && (
            <GameTooltip title="Download">
              <ActionBtn size="small" onClick={(e) => handleDownload(item, e)}>
                <DownloadIcon sx={{ fontSize: '1rem' }} />
              </ActionBtn>
            </GameTooltip>
          )}
        </FileCard>
      )
    }

    // Render image items
    return (
      <MediaCard
        key={item.id}
        $size={size}
        $type={type}
        onClick={() => handleClick(item)}
        initial={{ opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1 }}
        transition={{ duration: 0.2 }}
      >
        {isLoading && (
          <LoadingOverlay>
            <CircularProgress size={24} sx={{ color: 'var(--game-primary)' }} />
          </LoadingOverlay>
        )}

        <ImagePreview
          src={src}
          alt={item.alt || item.name}
          onLoad={() => handleImageLoad(item.id)}
          onError={() => handleImageError(item.id)}
          style={{ opacity: isLoading ? 0 : 1 }}
        />

        <MediaOverlay className="media-overlay">
          <MediaName>{item.name}</MediaName>
          {(item.size || item.width) && (
            <MediaSize>
              {item.width && item.height && `${item.width}×${item.height}`}
              {item.width && item.size && ' • '}
              {item.size && formatFileSize(item.size)}
            </MediaSize>
          )}
        </MediaOverlay>

        <MediaActions className="media-overlay">
          {allowFullscreen && (
            <GameTooltip title="View fullscreen">
              <ActionBtn size="small">
                <FullscreenIcon sx={{ fontSize: '1rem' }} />
              </ActionBtn>
            </GameTooltip>
          )}
          {allowDownload && item.url && (
            <GameTooltip title="Download">
              <ActionBtn size="small" onClick={(e) => handleDownload(item, e)}>
                <DownloadIcon sx={{ fontSize: '1rem' }} />
              </ActionBtn>
            </GameTooltip>
          )}
        </MediaActions>

        {item.caption && (
          <Box
            sx={{
              position: 'absolute',
              bottom: 0,
              left: 0,
              right: 0,
              padding: '8px',
              background: 'rgba(0, 0, 0, 0.8)',
            }}
          >
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-secondary)',
                fontFamily: 'var(--game-font-body)',
                fontSize: '0.7rem',
              }}
            >
              {item.caption}
            </Typography>
          </Box>
        )}
      </MediaCard>
    )
  }

  return (
    <>
      <MediaContainer $layout={layout}>
        {visibleItems.map(renderMediaItem)}

        {!showAll && hiddenCount > 0 && (
          <MoreIndicator onClick={() => setShowAll(true)}>
            <Typography
              variant="body2"
              sx={{
                color: 'var(--game-primary)',
                fontFamily: 'var(--game-font-body)',
                fontWeight: 600,
              }}
            >
              +{hiddenCount} more
            </Typography>
          </MoreIndicator>
        )}
      </MediaContainer>

      {/* Fullscreen Gallery Dialog */}
      <GalleryDialog
        open={!!selectedItem}
        onClose={() => setSelectedItem(null)}
        maxWidth={false}
      >
        {selectedItem && (
          <>
            <GalleryHeader>
              <GalleryTitle>{selectedItem.name}</GalleryTitle>
              <Box sx={{ display: 'flex', gap: 1 }}>
                {allowDownload && selectedItem.url && (
                  <GameTooltip title="Download">
                    <ActionBtn onClick={(e) => handleDownload(selectedItem, e)}>
                      <DownloadIcon />
                    </ActionBtn>
                  </GameTooltip>
                )}
                <GameTooltip title="Open in new tab">
                  <ActionBtn
                    onClick={() => selectedItem.url && window.open(selectedItem.url, '_blank')}
                  >
                    <OpenIcon />
                  </ActionBtn>
                </GameTooltip>
                <ActionBtn onClick={() => setSelectedItem(null)}>
                  <CloseIcon />
                </ActionBtn>
              </Box>
            </GalleryHeader>
            <DialogContent sx={{ p: 2 }}>
              <GalleryImage
                src={
                  selectedItem.data
                    ? `data:${selectedItem.mimeType};base64,${selectedItem.data}`
                    : selectedItem.url
                }
                alt={selectedItem.alt || selectedItem.name}
              />
              {selectedItem.caption && (
                <Typography
                  variant="body2"
                  sx={{
                    mt: 2,
                    textAlign: 'center',
                    color: 'var(--game-text-secondary)',
                    fontFamily: 'var(--game-font-body)',
                  }}
                >
                  {selectedItem.caption}
                </Typography>
              )}
            </DialogContent>
          </>
        )}
      </GalleryDialog>
    </>
  )
}

export default GameMediaRenderer
