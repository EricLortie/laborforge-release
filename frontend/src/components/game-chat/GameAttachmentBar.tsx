import { Box, Typography, styled } from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { PendingAttachment } from '../../hooks/useGameChatAttachments'
import { GameAttachmentPreview } from './GameAttachmentPreview'
/**
 * GameAttachmentBar Component
 *
 * Horizontal row of attachment previews displayed above the chat input.
 * Shows all pending/uploaded attachments with progress and actions.
 */



// =============================================================================
// TYPES
// =============================================================================

export interface GameAttachmentBarProps {
  /** List of attachments to display */
  attachments: PendingAttachment[]
  /** Called when an attachment is removed */
  onRemove?: (id: string) => void
  /** Called when a failed upload is retried */
  onRetry?: (id: string) => void
  /** Called to pull a pasted-text chip's content back into the composer */
  onRestoreText?: (id: string) => void
  /** Maximum number of visible attachments before scrolling */
  maxVisible?: number
  /** Size variant for previews */
  previewSize?: 'sm' | 'md' | 'lg'
  /** Whether to show filenames */
  showFilenames?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const BarContainer = styled(motion.div)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  padding: '8px 12px',
  borderRadius: '12px',
  background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.9))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
  marginBottom: '8px',
})

const ScrollContainer = styled(Box)({
  display: 'flex',
  alignItems: 'flex-start',
  gap: '8px',
  overflowX: 'auto',
  flex: 1,
  paddingBottom: '4px',
  // Custom scrollbar
  '&::-webkit-scrollbar': {
    height: '4px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'transparent',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-subtle, rgba(0, 240, 255, 0.3))',
    borderRadius: '2px',
  },
})

const CountBadge = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  minWidth: '24px',
  height: '24px',
  borderRadius: '12px',
  backgroundColor: 'rgba(0, 240, 255, 0.15)',
  border: '1px solid var(--game-primary, #00f0ff)',
  color: 'var(--game-primary, #00f0ff)',
  fontSize: '0.7rem',
  fontWeight: 600,
  fontFamily: 'var(--game-font-body)',
  padding: '0 8px',
})

const ProgressText = styled(Typography)({
  fontSize: '0.7rem',
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
  whiteSpace: 'nowrap',
})

// =============================================================================
// COMPONENT
// =============================================================================

export function GameAttachmentBar({
  attachments,
  onRemove,
  onRetry,
  onRestoreText,
  maxVisible = 5,
  previewSize = 'md',
  showFilenames = false,
}: GameAttachmentBarProps) {
  if (attachments.length === 0) {
    return null
  }

  // Calculate upload progress
  const uploadingCount = attachments.filter((a) => a.status === 'uploading').length
  const uploadedCount = attachments.filter((a) => a.status === 'uploaded').length
  const failedCount = attachments.filter((a) => a.status === 'failed').length
  const totalCount = attachments.length

  // Overall progress percentage
  const overallProgress = totalCount > 0
    ? Math.round(
        attachments.reduce((sum, a) => {
          if (a.status === 'uploaded') return sum + 100
          if (a.status === 'uploading') return sum + a.uploadProgress
          return sum
        }, 0) / totalCount
      )
    : 0

  return (
    <BarContainer
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: 10 }}
      transition={{ duration: 0.2 }}
    >
      {/* Attachment count */}
      <CountBadge>{totalCount}</CountBadge>

      {/* Scrollable attachment previews */}
      <ScrollContainer>
        <AnimatePresence mode="popLayout">
          {attachments.map((attachment) => (
            <GameAttachmentPreview
              key={attachment.id}
              attachment={attachment}
              onRemove={onRemove}
              onRetry={onRetry}
              onRestoreText={onRestoreText}
              size={previewSize}
              showFilename={showFilenames}
            />
          ))}
        </AnimatePresence>
      </ScrollContainer>

      {/* Upload progress indicator */}
      {uploadingCount > 0 && (
        <ProgressText>
          {overallProgress}%
        </ProgressText>
      )}

      {/* Status summary */}
      {uploadingCount === 0 && (
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          {uploadedCount > 0 && uploadedCount === totalCount && (
            <ProgressText sx={{ color: 'var(--game-success, #00c853)' }}>
              Ready
            </ProgressText>
          )}
          {failedCount > 0 && (
            <ProgressText sx={{ color: 'var(--game-error, #ff5252)' }}>
              {failedCount} failed
            </ProgressText>
          )}
        </Box>
      )}
    </BarContainer>
  )
}

export default GameAttachmentBar
