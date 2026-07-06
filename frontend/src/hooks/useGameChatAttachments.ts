import { useCallback, useRef, useState } from 'react'
import { api } from '../api'
/**
 * Game Chat Attachments Hook
 *
 * Manages attachment state for the game chat component.
 * Handles file uploads, progress tracking, and conversion to message metadata.
 */



// =============================================================================
// TYPES
// =============================================================================

/** Attachment upload status */
export type AttachmentStatus = 'pending' | 'uploading' | 'uploaded' | 'failed'

/** Attachment content type for display */
export type AttachmentContentType = 'image' | 'document' | 'audio' | 'video' | 'file'

/** Pending attachment being managed */
export interface PendingAttachment {
  /** Client-side temp ID */
  id: string
  /** Original file object */
  file: File
  /** File name */
  filename: string
  /** MIME type */
  mimeType: string
  /** File size in bytes */
  size: number
  /** Data URL for image preview */
  preview?: string
  /** Upload progress 0-100 */
  uploadProgress: number
  /** Current status */
  status: AttachmentStatus
  /** Backend Content.id after upload */
  contentId?: number
  /** Error message if failed */
  error?: string
  /** Content type for display */
  contentType: AttachmentContentType
  /** Image dimensions if available */
  width?: number
  height?: number
}

/** Attachment metadata for message */
export interface MessageAttachment {
  /** Content.id */
  id: number
  /** Original filename */
  filename: string
  /** MIME type */
  mimeType: string
  /** File size in bytes */
  size: number
  /** URL for display (signed URL) */
  url?: string
  /** Thumbnail URL for images */
  thumbnailUrl?: string
  /** Content type */
  contentType: AttachmentContentType
  /** Extracted text content (for documents) */
  extractedContent?: string
  /** Image dimensions */
  width?: number
  height?: number
}

/** Options for the attachments hook */
export interface UseGameChatAttachmentsOptions {
  /** Ecosystem ID for uploads */
  ecosystemId?: number
  /** Conversation ID to associate uploads with */
  conversationId?: number
  /** Agent ID to associate uploads with */
  agentId?: number
  /** Maximum number of attachments */
  maxFiles?: number
  /** Maximum file size in bytes */
  maxFileSize?: number
  /** Allowed MIME types */
  allowedTypes?: string[]
  /** Called when upload completes */
  onUploadComplete?: (attachment: PendingAttachment) => void
  /** Called when upload fails */
  onUploadError?: (attachment: PendingAttachment, error: string) => void
  /**
   * Called when files are rejected before upload (too large, unsupported type,
   * or over the per-conversation cap). Lets the surface tell the user WHY a
   * dropped/picked file didn't attach instead of silently swallowing it.
   */
  onReject?: (rejections: Array<{ file: string; reason: string }>) => void
}

/** Return type for the attachments hook */
export interface UseGameChatAttachmentsReturn {
  /** Current attachments being managed */
  attachments: PendingAttachment[]
  /** Add files to be uploaded */
  addFiles: (files: File[]) => void
  /** Remove an attachment by ID */
  removeAttachment: (id: string) => void
  /** Clear all attachments */
  clearAttachments: () => void
  /** Whether any uploads are in progress */
  isUploading: boolean
  /** Get metadata for successfully uploaded attachments */
  getUploadedMetadata: () => MessageAttachment[]
  /** Get IDs of all successfully uploaded content */
  getUploadedContentIds: () => number[]
  /** Total number of attachments */
  count: number
  /** Number of pending/uploading attachments */
  pendingCount: number
  /** Number of successfully uploaded attachments */
  uploadedCount: number
  /** Number of failed attachments */
  failedCount: number
  /** Retry a failed upload */
  retryUpload: (id: string) => void
}

// =============================================================================
// CONSTANTS
// =============================================================================

/** Default maximum file size (50MB) */
const DEFAULT_MAX_FILE_SIZE = 50 * 1024 * 1024

/** Default maximum number of files */
const DEFAULT_MAX_FILES = 10

/** Default allowed MIME types (images for vision) */
const DEFAULT_ALLOWED_TYPES = [
  'image/jpeg',
  'image/png',
  'image/gif',
  'image/webp',
  'image/bmp',
  'application/pdf',
  'text/plain',
  'text/csv',
  'application/json',
]

// =============================================================================
// HELPERS
// =============================================================================

/** Generate a unique client-side ID */
function generateId(): string {
  return `attachment-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`
}

/** Determine content type from MIME type */
function getContentType(mimeType: string): AttachmentContentType {
  if (mimeType.startsWith('image/')) return 'image'
  if (mimeType.startsWith('video/')) return 'video'
  if (mimeType.startsWith('audio/')) return 'audio'
  if (
    mimeType === 'application/pdf' ||
    mimeType.startsWith('text/') ||
    mimeType.includes('document') ||
    mimeType.includes('sheet') ||
    mimeType.includes('presentation')
  ) {
    return 'document'
  }
  return 'file'
}

/** Create a preview URL for an image file */
async function createPreview(file: File): Promise<string | undefined> {
  if (!file.type.startsWith('image/')) {
    return undefined
  }

  return new Promise((resolve) => {
    const reader = new FileReader()
    reader.onload = (e) => {
      resolve(e.target?.result as string)
    }
    reader.onerror = () => {
      resolve(undefined)
    }
    reader.readAsDataURL(file)
  })
}

/** Get image dimensions from a preview URL */
async function getImageDimensions(
  preview: string
): Promise<{ width: number; height: number } | undefined> {
  return new Promise((resolve) => {
    const img = new Image()
    img.onload = () => {
      resolve({ width: img.width, height: img.height })
    }
    img.onerror = () => {
      resolve(undefined)
    }
    img.src = preview
  })
}

// =============================================================================
// HOOK
// =============================================================================

export function useGameChatAttachments({
  ecosystemId,
  conversationId,
  agentId,
  maxFiles = DEFAULT_MAX_FILES,
  maxFileSize = DEFAULT_MAX_FILE_SIZE,
  allowedTypes = DEFAULT_ALLOWED_TYPES,
  onUploadComplete,
  onUploadError,
  onReject,
}: UseGameChatAttachmentsOptions = {}): UseGameChatAttachmentsReturn {
  const [attachments, setAttachments] = useState<PendingAttachment[]>([])
  const uploadAbortControllers = useRef<Map<string, AbortController>>(new Map())

  // Upload a single file
  const uploadFile = useCallback(
    async (attachment: PendingAttachment) => {
      const controller = new AbortController()
      uploadAbortControllers.current.set(attachment.id, controller)

      try {
        // Update status to uploading
        setAttachments((prev) =>
          prev.map((a) =>
            a.id === attachment.id
              ? { ...a, status: 'uploading' as AttachmentStatus, uploadProgress: 0 }
              : a
          )
        )

        // Build form data
        const formData = new FormData()
        formData.append('file', attachment.file)
        if (agentId) {
          formData.append('agent_id', agentId.toString())
        }
        if (conversationId) {
          formData.append('conversation_id', conversationId.toString())
        }
        // Mark as chat attachment for proper handling
        formData.append('source', 'chat_attachment')

        // Upload with progress tracking
        const response = await api.post('/api/content', formData, {
          headers: { 'Content-Type': 'multipart/form-data' },
          signal: controller.signal,
          onUploadProgress: (progressEvent) => {
            const progress = progressEvent.total
              ? Math.round((progressEvent.loaded * 100) / progressEvent.total)
              : 0
            setAttachments((prev) =>
              prev.map((a) =>
                a.id === attachment.id ? { ...a, uploadProgress: progress } : a
              )
            )
          },
        })

        // Extract content ID from response
        const contentId = response.data.id || response.data.content_id
        const url = response.data.url || response.data.download_url
        const thumbnailUrl = response.data.thumbnail_url

        // Update with success
        setAttachments((prev) =>
          prev.map((a) =>
            a.id === attachment.id
              ? {
                  ...a,
                  status: 'uploaded' as AttachmentStatus,
                  uploadProgress: 100,
                  contentId,
                  url,
                  thumbnailUrl,
                }
              : a
          )
        )

        onUploadComplete?.({ ...attachment, contentId, status: 'uploaded' })
      } catch (error: any) {
        if (error.name === 'CanceledError' || error.name === 'AbortError') {
          // Upload was cancelled, remove from list
          setAttachments((prev) => prev.filter((a) => a.id !== attachment.id))
          return
        }

        const errorMessage = error.response?.data?.detail || error.message || 'Upload failed'

        setAttachments((prev) =>
          prev.map((a) =>
            a.id === attachment.id
              ? { ...a, status: 'failed' as AttachmentStatus, error: errorMessage }
              : a
          )
        )

        onUploadError?.({ ...attachment, status: 'failed', error: errorMessage }, errorMessage)
      } finally {
        uploadAbortControllers.current.delete(attachment.id)
      }
    },
    [agentId, conversationId, onUploadComplete, onUploadError]
  )

  // Add files to be uploaded
  const addFiles = useCallback(
    async (files: File[]) => {
      const rejections: Array<{ file: string; reason: string }> = []
      const currentCount = attachments.length
      const availableSlots = maxFiles - currentCount

      if (availableSlots <= 0) {
        onReject?.([{ file: '', reason: `You can attach at most ${maxFiles} files.` }])
        return
      }

      // Take only as many files as we have slots for
      const filesToAdd = files.slice(0, availableSlots)
      if (files.length > availableSlots) {
        rejections.push({
          file: '',
          reason: `Only ${availableSlots} more file(s) can be attached (limit ${maxFiles}).`,
        })
      }

      // Validate and create pending attachments
      const newAttachments: PendingAttachment[] = []

      for (const file of filesToAdd) {
        // Validate file size
        if (file.size > maxFileSize) {
          rejections.push({
            file: file.name,
            reason: `is over the ${Math.round(maxFileSize / 1024 / 1024)}MB limit`,
          })
          continue
        }

        // Validate file type
        if (allowedTypes.length > 0 && !allowedTypes.includes(file.type)) {
          rejections.push({
            file: file.name,
            reason: file.type ? `is an unsupported type (${file.type})` : 'has an unknown/unsupported type',
          })
          continue
        }

        const id = generateId()
        const contentType = getContentType(file.type)
        const preview = await createPreview(file)

        let width: number | undefined
        let height: number | undefined
        if (preview) {
          const dimensions = await getImageDimensions(preview)
          if (dimensions) {
            width = dimensions.width
            height = dimensions.height
          }
        }

        newAttachments.push({
          id,
          file,
          filename: file.name,
          mimeType: file.type,
          size: file.size,
          preview,
          uploadProgress: 0,
          status: 'pending',
          contentType,
          width,
          height,
        })
      }

      if (rejections.length > 0) {
        onReject?.(rejections)
      }

      if (newAttachments.length > 0) {
        setAttachments((prev) => [...prev, ...newAttachments])

        // Start uploading each file
        for (const attachment of newAttachments) {
          uploadFile(attachment)
        }
      }
    },
    [attachments.length, maxFiles, maxFileSize, allowedTypes, uploadFile, onReject]
  )

  // Remove an attachment
  const removeAttachment = useCallback((id: string) => {
    // Cancel upload if in progress
    const controller = uploadAbortControllers.current.get(id)
    if (controller) {
      controller.abort()
    }

    setAttachments((prev) => prev.filter((a) => a.id !== id))
  }, [])

  // Clear all attachments
  const clearAttachments = useCallback(() => {
    // Cancel all uploads
    uploadAbortControllers.current.forEach((controller) => {
      controller.abort()
    })
    uploadAbortControllers.current.clear()

    setAttachments([])
  }, [])

  // Retry a failed upload
  const retryUpload = useCallback(
    (id: string) => {
      const attachment = attachments.find((a) => a.id === id)
      if (attachment && attachment.status === 'failed') {
        uploadFile({ ...attachment, status: 'pending', error: undefined, uploadProgress: 0 })
      }
    },
    [attachments, uploadFile]
  )

  // Get metadata for successfully uploaded attachments
  const getUploadedMetadata = useCallback((): MessageAttachment[] => {
    return attachments
      .filter((a) => a.status === 'uploaded' && a.contentId)
      .map((a) => ({
        id: a.contentId!,
        filename: a.filename,
        mimeType: a.mimeType,
        size: a.size,
        contentType: a.contentType,
        width: a.width,
        height: a.height,
      }))
  }, [attachments])

  // Get IDs of all successfully uploaded content
  const getUploadedContentIds = useCallback((): number[] => {
    return attachments
      .filter((a) => a.status === 'uploaded' && a.contentId)
      .map((a) => a.contentId!)
  }, [attachments])

  // Computed states
  const isUploading = attachments.some((a) => a.status === 'uploading')
  const count = attachments.length
  const pendingCount = attachments.filter((a) => a.status === 'pending' || a.status === 'uploading').length
  const uploadedCount = attachments.filter((a) => a.status === 'uploaded').length
  const failedCount = attachments.filter((a) => a.status === 'failed').length

  return {
    attachments,
    addFiles,
    removeAttachment,
    clearAttachments,
    isUploading,
    getUploadedMetadata,
    getUploadedContentIds,
    count,
    pendingCount,
    uploadedCount,
    failedCount,
    retryUpload,
  }
}

export default useGameChatAttachments
