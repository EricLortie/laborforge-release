import React from 'react'
import AudioIcon from '@mui/icons-material/AudioFile'
import SuccessIcon from '@mui/icons-material/CheckCircle'
import CloseIcon from '@mui/icons-material/Close'
import DocumentIcon from '@mui/icons-material/Description'
import ErrorIcon from '@mui/icons-material/Error'
import ImageIcon from '@mui/icons-material/Image'
import FileIcon from '@mui/icons-material/InsertDriveFile'
import PdfIcon from '@mui/icons-material/PictureAsPdf'
import RetryIcon from '@mui/icons-material/Refresh'
import SubjectIcon from '@mui/icons-material/Subject'
import VideoIcon from '@mui/icons-material/VideoFile'
import {
  Box,
  CircularProgress,
  IconButton,
  Typography,
  styled
} from '@mui/material'
import { motion } from 'framer-motion'
import type { AttachmentContentType, PendingAttachment } from '../../hooks/useGameChatAttachments'
import { shouldForwardTransientProp } from '../../utils/styled'
import { isPastedTextFilename, pastedTextLabel } from '../../utils/pastedText'
import { GameTooltip } from '../game'

/**
 * GameAttachmentPreview Component
 *
 * Single attachment thumbnail with upload progress, status indicator, and remove button.
 * Styled with game theme CSS variables.
 */

// =============================================================================
// TYPES
// =============================================================================

export interface GameAttachmentPreviewProps {
  /** The attachment to display */
  attachment: PendingAttachment
  /** Called when remove button is clicked */
  onRemove?: (id: string) => void
  /** Called when retry button is clicked */
  onRetry?: (id: string) => void
  /** Called to pull a pasted-text chip's content back into the composer */
  onRestoreText?: (id: string) => void
  /** Size variant */
  size?: 'sm' | 'md' | 'lg'
  /** Whether to show the filename */
  showFilename?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const PreviewContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $size: 'sm' | 'md' | 'lg' }>(({ $size }) => ({
  position: 'relative',
  width: $size === 'sm' ? 48 : $size === 'md' ? 64 : 80,
  height: $size === 'sm' ? 48 : $size === 'md' ? 64 : 80,
  borderRadius: '8px',
  overflow: 'hidden',
  background: 'var(--game-surface-medium, rgba(30, 41, 59, 0.8))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
  flexShrink: 0,
  '&:hover': {
    borderColor: 'var(--game-primary, #00f0ff)',
    '& .remove-button': {
      opacity: 1,
    },
  },
}))

const ImagePreview = styled('img')({
  width: '100%',
  height: '100%',
  objectFit: 'cover',
})

const FilePreviewContainer = styled(Box)({
  width: '100%',
  height: '100%',
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  color: 'var(--game-text-muted, #64748b)',
})

const RemoveButton = styled(IconButton)({
  position: 'absolute',
  top: -4,
  right: -4,
  padding: 2,
  backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
  color: 'var(--game-text-muted, #64748b)',
  opacity: 0.8,
  transition: 'all 0.2s ease',
  '&:hover': {
    backgroundColor: 'var(--game-error, #ff5252)',
    color: 'white',
    borderColor: 'var(--game-error, #ff5252)',
  },
  '& svg': {
    fontSize: '0.875rem',
  },
})

const ProgressOverlay = styled(Box)({
  position: 'absolute',
  inset: 0,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  backgroundColor: 'rgba(10, 25, 41, 0.7)',
})

const StatusBadge = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $status: 'success' | 'error' }>(({ $status }) => ({
  position: 'absolute',
  bottom: 4,
  right: 4,
  width: 16,
  height: 16,
  borderRadius: '50%',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  backgroundColor: $status === 'success' ? 'var(--game-success, #00c853)' : 'var(--game-error, #ff5252)',
  color: 'white',
  '& svg': {
    fontSize: '0.75rem',
  },
}))

const FilenameText = styled(Typography)({
  fontSize: '0.65rem',
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
  textAlign: 'center',
  maxWidth: '100%',
  overflow: 'hidden',
  textOverflow: 'ellipsis',
  whiteSpace: 'nowrap',
  marginTop: 2,
})

// =============================================================================
// HELPERS
// =============================================================================

function getFileIcon(contentType: AttachmentContentType, size: 'sm' | 'md' | 'lg') {
  const fontSize = size === 'sm' ? '1.25rem' : size === 'md' ? '1.5rem' : '2rem'
  const props = { sx: { fontSize, color: 'var(--game-primary, #00f0ff)' } }

  switch (contentType) {
    case 'image':
      return <ImageIcon {...props} />
    case 'video':
      return <VideoIcon {...props} />
    case 'audio':
      return <AudioIcon {...props} />
    case 'document':
      return <DocumentIcon {...props} />
    default:
      return <FileIcon {...props} />
  }
}

function getFileExtension(filename: string): string {
  const parts = filename.split('.')
  if (parts.length > 1) {
    return parts.pop()?.toUpperCase() || ''
  }
  return ''
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameAttachmentPreview({
  attachment,
  onRemove,
  onRetry,
  onRestoreText,
  size = 'md',
  showFilename = false,
}: GameAttachmentPreviewProps) {
  const { id, filename, preview, status, uploadProgress, contentType, error } = attachment

  // A reversible pasted-text chip: clicking the body pulls the content back
  // into the composer ("Show in text field") rather than opening a preview.
  const isPastedText = isPastedTextFilename(filename)
  const canRestore = isPastedText && !!onRestoreText

  const handleRemove = (e: React.MouseEvent) => {
    e.stopPropagation()
    onRemove?.(id)
  }

  const handleRetry = (e: React.MouseEvent) => {
    e.stopPropagation()
    onRetry?.(id)
  }

  const handleRestore = (e: React.MouseEvent) => {
    e.stopPropagation()
    onRestoreText?.(id)
  }

  const isUploading = status === 'uploading'
  const isUploaded = status === 'uploaded'
  const isFailed = status === 'failed'

  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center' }}>
      <PreviewContainer
        $size={size}
        initial={{ opacity: 0, scale: 0.8 }}
        animate={{ opacity: 1, scale: 1 }}
        exit={{ opacity: 0, scale: 0.8 }}
        transition={{ duration: 0.15 }}
      >
        {/* Image preview, reversible pasted-text chip, or generic file icon */}
        {preview && contentType === 'image' ? (
          <ImagePreview src={preview} alt={filename} />
        ) : isPastedText ? (
          <GameTooltip title={canRestore ? 'Show in text field' : pastedTextLabel(filename)}>
            <FilePreviewContainer
              component={canRestore ? 'button' : 'div'}
              onClick={canRestore ? handleRestore : undefined}
              aria-label={canRestore ? `Show ${pastedTextLabel(filename).toLowerCase()} in the text field` : undefined}
              sx={
                canRestore
                  ? { cursor: 'pointer', border: 'none', background: 'transparent', font: 'inherit', p: 0 }
                  : undefined
              }
            >
              <SubjectIcon sx={{ fontSize: size === 'sm' ? '1.25rem' : size === 'md' ? '1.5rem' : '2rem', color: 'var(--game-primary, #00f0ff)' }} />
              {size !== 'sm' && (
                <Typography
                  sx={{ fontSize: '0.55rem', fontFamily: 'var(--game-font-body)', mt: 0.5, textAlign: 'center', lineHeight: 1.1 }}
                >
                  {pastedTextLabel(filename)}
                </Typography>
              )}
            </FilePreviewContainer>
          </GameTooltip>
        ) : (
          <FilePreviewContainer>
            {getFileIcon(contentType, size)}
            {size !== 'sm' && (
              <Typography
                sx={{
                  fontSize: '0.55rem',
                  fontFamily: 'var(--game-font-body)',
                  mt: 0.5,
                }}
              >
                {getFileExtension(filename)}
              </Typography>
            )}
          </FilePreviewContainer>
        )}

        {/* Upload progress overlay */}
        {isUploading && (
          <ProgressOverlay>
            <CircularProgress
              variant="determinate"
              value={uploadProgress}
              size={size === 'sm' ? 20 : size === 'md' ? 24 : 32}
              thickness={4}
              sx={{ color: 'var(--game-primary, #00f0ff)' }}
            />
          </ProgressOverlay>
        )}

        {/* Status badge */}
        {isUploaded && (
          <StatusBadge $status="success">
            <SuccessIcon />
          </StatusBadge>
        )}

        {isFailed && (
          <GameTooltip title={error || 'Upload failed'}>
            <StatusBadge $status="error">
              <ErrorIcon />
            </StatusBadge>
          </GameTooltip>
        )}

        {/* Remove button */}
        {!isUploading && onRemove && (
          <RemoveButton
            className="remove-button"
            size="small"
            onClick={handleRemove}
            aria-label={`Remove ${filename}`}
          >
            <CloseIcon />
          </RemoveButton>
        )}

        {/* Retry button for failed uploads */}
        {isFailed && onRetry && (
          <GameTooltip title="Retry upload">
            <IconButton
              size="small"
              onClick={handleRetry}
              aria-label={`Retry uploading ${filename}`}
              sx={{
                position: 'absolute',
                bottom: 4,
                left: 4,
                padding: '2px',
                backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
                color: 'var(--game-warning, #ffc107)',
                '&:hover': {
                  backgroundColor: 'var(--game-warning, #ffc107)',
                  color: 'var(--game-surface-dark)',
                },
                '& svg': {
                  fontSize: '0.75rem',
                },
              }}
            >
              <RetryIcon />
            </IconButton>
          </GameTooltip>
        )}
      </PreviewContainer>

      {/* Filename */}
      {showFilename && (
        <GameTooltip title={filename}>
          <FilenameText
            sx={{
              maxWidth: size === 'sm' ? 48 : size === 'md' ? 64 : 80,
            }}
          >
            {filename}
          </FilenameText>
        </GameTooltip>
      )}
    </Box>
  )
}

export default GameAttachmentPreview
