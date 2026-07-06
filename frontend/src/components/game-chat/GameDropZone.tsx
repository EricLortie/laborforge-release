import React, { useCallback, useRef, useState } from 'react'
import UploadIcon from '@mui/icons-material/CloudUpload'
import ImageIcon from '@mui/icons-material/Image'
import { Box, Typography, styled } from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
/**
 * GameDropZone Component
 *
 * Wrapper component that handles drag-and-drop file uploads with a visual overlay.
 * Shows a styled drop zone when files are dragged over the area.
 */



// =============================================================================
// TYPES
// =============================================================================

export interface GameDropZoneProps {
  /** Children to wrap with drop zone functionality */
  children: React.ReactNode
  /** Called when files are dropped */
  onDrop?: (files: File[]) => void
  /** Whether the drop zone is disabled */
  disabled?: boolean
  /** Accepted MIME types */
  accept?: string[]
  /** Whether to accept multiple files */
  multiple?: boolean
  /** Custom drop message */
  dropMessage?: string
  /** Custom icon for drop zone */
  dropIcon?: React.ReactNode
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const DropZoneWrapper = styled(Box)({
  position: 'relative',
  width: '100%',
  height: '100%',
})

const DropOverlay = styled(motion.div)({
  position: 'absolute',
  inset: 0,
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  gap: '16px',
  backgroundColor: 'rgba(10, 25, 41, 0.95)',
  border: '2px dashed var(--game-primary, #00f0ff)',
  borderRadius: '12px',
  zIndex: 100,
  pointerEvents: 'none',
})

const DropIconContainer = styled(Box)({
  width: 80,
  height: 80,
  borderRadius: '50%',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  backgroundColor: 'rgba(0, 240, 255, 0.1)',
  border: '2px solid var(--game-primary, #00f0ff)',
  boxShadow: '0 0 30px var(--game-primary-glow, rgba(0, 240, 255, 0.3))',
  animation: 'dropPulse 1.5s ease-in-out infinite',
  '@keyframes dropPulse': {
    '0%, 100%': {
      transform: 'scale(1)',
      boxShadow: '0 0 30px var(--game-primary-glow, rgba(0, 240, 255, 0.3))',
    },
    '50%': {
      transform: 'scale(1.05)',
      boxShadow: '0 0 50px var(--game-primary-glow, rgba(0, 240, 255, 0.5))',
    },
  },
})

const DropText = styled(Typography)({
  color: 'var(--game-primary, #00f0ff)',
  fontFamily: 'var(--game-font-heading)',
  fontSize: '1.2rem',
  fontWeight: 600,
  textShadow: '0 0 10px var(--game-primary-glow, rgba(0, 240, 255, 0.5))',
})

const SubText = styled(Typography)({
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.85rem',
})

// =============================================================================
// COMPONENT
// =============================================================================

export function GameDropZone({
  children,
  onDrop,
  disabled = false,
  accept = ['image/*'],
  multiple = true,
  dropMessage = 'Drop files here',
  dropIcon,
}: GameDropZoneProps) {
  const [isDragOver, setIsDragOver] = useState(false)
  const dragCounter = useRef(0)

  // Check if file type is accepted
  const isAcceptedType = useCallback(
    (file: File): boolean => {
      if (!accept || accept.length === 0) return true

      return accept.some((pattern) => {
        if (pattern.endsWith('/*')) {
          // Wildcard pattern like 'image/*'
          const type = pattern.replace('/*', '')
          return file.type.startsWith(type)
        }
        // Exact match
        return file.type === pattern
      })
    },
    [accept]
  )

  // Handle drag enter
  const handleDragEnter = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault()
      e.stopPropagation()

      if (disabled) return

      dragCounter.current += 1
      if (e.dataTransfer.items && e.dataTransfer.items.length > 0) {
        setIsDragOver(true)
      }
    },
    [disabled]
  )

  // Handle drag leave
  const handleDragLeave = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault()
      e.stopPropagation()

      dragCounter.current -= 1
      if (dragCounter.current === 0) {
        setIsDragOver(false)
      }
    },
    []
  )

  // Handle drag over (required for drop to work)
  const handleDragOver = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault()
      e.stopPropagation()

      if (disabled) return

      // Set the drop effect
      e.dataTransfer.dropEffect = 'copy'
    },
    [disabled]
  )

  // Handle drop
  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault()
      e.stopPropagation()

      setIsDragOver(false)
      dragCounter.current = 0

      if (disabled || !onDrop) return

      const { files } = e.dataTransfer
      if (!files || files.length === 0) return

      // Filter accepted files
      const acceptedFiles: File[] = []
      for (let i = 0; i < files.length; i++) {
        const file = files[i]
        if (isAcceptedType(file)) {
          acceptedFiles.push(file)
          if (!multiple) break // Only take first file if not multiple
        }
      }

      if (acceptedFiles.length > 0) {
        onDrop(acceptedFiles)
      }
    },
    [disabled, onDrop, isAcceptedType, multiple]
  )

  return (
    <DropZoneWrapper
      onDragEnter={handleDragEnter}
      onDragLeave={handleDragLeave}
      onDragOver={handleDragOver}
      onDrop={handleDrop}
    >
      {children}

      {/* Drop overlay */}
      <AnimatePresence>
        {isDragOver && !disabled && (
          <DropOverlay
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
          >
            <DropIconContainer>
              {dropIcon || (
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <UploadIcon
                    sx={{
                      fontSize: '2rem',
                      color: 'var(--game-primary, #00f0ff)',
                    }}
                  />
                  <ImageIcon
                    sx={{
                      fontSize: '1.5rem',
                      color: 'var(--game-primary, #00f0ff)',
                      opacity: 0.7,
                    }}
                  />
                </Box>
              )}
            </DropIconContainer>
            <DropText>{dropMessage}</DropText>
            <SubText>
              {accept.includes('image/*') ? 'Images and files' : 'Files'} will be analyzed by the agent
            </SubText>
          </DropOverlay>
        )}
      </AnimatePresence>
    </DropZoneWrapper>
  )
}

export default GameDropZone
