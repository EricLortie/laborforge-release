import React, { useCallback, useEffect, useRef, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import AttachFileIcon from '@mui/icons-material/AttachFile'
import ImageIcon from '@mui/icons-material/Image'
import MicIcon from '@mui/icons-material/Mic'
import MicOffIcon from '@mui/icons-material/MicOff'
import SendIcon from '@mui/icons-material/Send'
import StopIcon from '@mui/icons-material/Stop'
import VideoCallIcon from '@mui/icons-material/VideoCall'
import {
  Alert,
  Badge,
  Box,
  IconButton,
  Snackbar,
  Typography,
  styled,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { PendingAttachment } from '../../hooks/useGameChatAttachments'
import { useMentionAutocomplete } from '../../hooks/useMentionAutocomplete'
import { useSlashCommandAutocomplete } from '../../hooks/useSlashCommandAutocomplete'
import type { MessageCommandRef } from '../../api/chatCommands'
import ChatFileService from '../../services/chatFileService'
import FileUploadModal, { type UploadFile } from '../chat/FileUploadModal'
import { logger } from '../../utils/logger'
import { buildPastedTextFile, PASTE_AS_FILE_LINE_THRESHOLD } from '../../utils/pastedText'

const log = logger.scope('GameChatInput')

/**
 * Metadata for a file that has already been uploaded to the backend.
 * The `onFileUpload` callback receives these post-upload — distinct from the
 * UploadFile tracking shape used inside FileUploadModal during the upload.
 */
export interface UploadedFileMetadata {
  id: number | undefined
  filename: string | undefined
  size: number | undefined
  type: string | undefined
  uploadTime: string
  processingStatus: 'uploading' | 'processed' | 'failed'
}
import MentionAutocomplete from '../chat/MentionAutocomplete'
import SlashCommandAutocomplete from '../chat/SlashCommandAutocomplete'
import SlashCommandChip from '../chat/SlashCommandChip'
import { GameAttachmentBar } from './GameAttachmentBar'
import { shouldForwardTransientProp } from '../../utils/styled'
import { GameTooltip, GameRadialMenu } from '../game'
import type { RadialMenuOption } from '../game'

/**
 * GameChatInput Component
 *
 * Game-themed chat input with file attachments, voice toggle, and @mentions.
 * Styled with game theme CSS variables for consistent theming.
 */

// =============================================================================
// TYPES
// =============================================================================

export interface GameChatInputProps {
  /** Current input value */
  value: string
  /** Called when input value changes */
  onChange: (value: string) => void
  /**
   * Called when user sends a message.
   *
   * `extras.commands` is the set of `/`-selected commands sitting in the chip
   * bar at send time. The parent is expected to forward them to the message
   * metadata; this component clears its own chip state once `onSend` returns.
   */
  onSend: (
    message: string,
    extras?: { commands?: MessageCommandRef[] },
  ) => void
  /** Called after files have been uploaded to the backend */
  onFileUpload?: (files: UploadedFileMetadata[]) => Promise<void>
  /**
   * Called when the composer gains or loses focus. Blur is debounced so tapping
   * an in-composer control (radial tools, send, voice) — which momentarily
   * pulls focus out of the textarea — doesn't report a spurious blur. Used by
   * the page to drive the mobile focus reflow (ChatFocusContext).
   */
  onFocusChange?: (focused: boolean) => void
  /** Called when voice toggle is clicked */
  onVoiceToggle?: () => void
  /** Called when video conversation is toggled */
  onVideoToggle?: () => void
  /** Whether the input is disabled */
  disabled?: boolean
  /** Whether we're currently loading/waiting for response */
  isLoading?: boolean
  /**
   * Whether the agent is actively streaming a response. Together with
   * `isLoading` this defines the "response in-flight" window during which the
   * Send button becomes a Stop button. Mirrors the `isStreaming || isLoading`
   * signal the container already uses to mark the transcript active.
   */
  isStreaming?: boolean
  /**
   * Called to interrupt an in-flight response. When provided, the composer
   * swaps Send → Stop while a response is streaming (and binds Escape to it),
   * instead of merely disabling Send. Wire this to the conversation's
   * cancel/abort. When omitted, the composer keeps the legacy disabled-Send
   * behavior (no in-composer stop).
   */
  onStop?: () => void
  /** Placeholder text */
  placeholder?: string
  /**
   * Soft character threshold driving the counter + warning color. Does NOT
   * hard-block input — large pastes are accepted in full (the backend body is
   * uncapped; the token/context budget is the real limit). Defaults to 32000.
   */
  maxLength?: number
  /** Whether voice mode is currently active */
  voiceActive?: boolean
  /** Whether to show voice controls */
  showVoiceControls?: boolean
  /** Whether to show video controls */
  showVideoControls?: boolean
  /** Ecosystem ID for file uploads */
  ecosystemId?: number
  /** Agent ID for context */
  agentId?: number
  /** Conversation ID for context */
  conversationId?: number
  /**
   * Conversation slug — drives the `/` slash-command catalog endpoint.
   * When absent, the slash-command palette is disabled (degrades gracefully
   * the same way @mention does without an ecosystem).
   */
  conversationSlug?: string
  /**
   * Notified whenever the user's pending command list changes (adds, removes,
   * clears on send). The parent can mirror this into a separate piece of
   * state and surface it however it wants; this component already renders
   * chips above the textarea, so most callers won't need to react.
   */
  onCommandsChange?: (commands: MessageCommandRef[]) => void
  /** Current token count */
  tokenCount?: number
  /** Context limit for token display */
  contextLimit?: number
  /** Optional footer slot (e.g. ChatSessionHUD footer variant) */
  contextFooterSlot?: React.ReactNode
  /** When true, never show eternal Loading for token footer */
  contextFooterLoading?: boolean
  /** Model context capabilities */
  modelContextCaps?: {
    max_context: number
    feature_restrictions: Record<string, boolean>
    restriction_warnings: Record<string, string>
  }
  /** Whether context is being summarized */
  isSummarizing?: boolean
  /**
   * Optional slot for custom voice input component (e.g., GameVoiceInput).
   * Rendered before the send button for push-to-talk or voice-enabled chat.
   */
  voiceSlot?: React.ReactNode
  /**
   * Optional operating-mode selector slot, rendered in the controls row before
   * the voice/send controls (the "select a mode" picker).
   */
  modeSlot?: React.ReactNode

  // =============================================================================
  // IMAGE/FILE ATTACHMENT PROPS (Vision capability)
  // =============================================================================

  /** Whether to show the image attach button (vision capability) */
  showImageAttachButton?: boolean
  /** List of pending attachments being uploaded */
  attachments?: PendingAttachment[]
  /** Called when files are selected for upload */
  onFilesSelected?: (files: File[]) => void
  /** Called when an attachment is removed */
  onRemoveAttachment?: (id: string) => void
  /** Called when a failed upload is retried */
  onRetryAttachment?: (id: string) => void
  /** Whether attachments are currently uploading */
  isUploadingAttachments?: boolean
  /** Supported image formats for upload */
  supportedFormats?: string[]
  /**
   * Character count at/above which a single pasted text blob is converted into
   * a removable "Pasted text" attachment instead of flooding the textarea —
   * the ChatGPT/Claude behavior that protects the context window and keeps the
   * composer legible. A paste over ~200 lines also converts regardless of
   * length. Requires `onFilesSelected` (the attachment controller) to be wired.
   * Set to 0 to disable. Defaults to 6000.
   */
  pasteAsFileThreshold?: number
  /**
   * Compact layout for narrow surfaces (e.g. public sidebar): tighter chrome,
   * taller minimum textarea so drafting short replies is easier.
   */
  density?: 'default' | 'compact'
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const InputContainer = styled(Box)({
  position: 'relative',
  width: '100%',
})

const InputWrapper = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{
  $density?: 'default' | 'compact'
}>(({ $density }) => ({
  display: 'flex',
  alignItems: 'flex-end',
  gap: $density === 'compact' ? '6px' : '8px',
  padding: $density === 'compact' ? '8px 10px' : '12px 16px',
  borderRadius: $density === 'compact' ? '12px' : '16px',
  background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.9))',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
  transition: 'border-color 0.2s ease, box-shadow 0.2s ease',
  '&:focus-within': {
    borderColor: 'var(--game-primary, #00f0ff)',
    boxShadow: '0 0 20px var(--game-primary-glow, rgba(0, 240, 255, 0.2))',
  },
}))

const SecondaryControlsRow = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  flexWrap: 'wrap',
  gap: '8px',
  marginTop: '8px',
  paddingLeft: '4px',
})

const TextInput = styled('textarea', { shouldForwardProp: shouldForwardTransientProp })<{
  $density?: 'default' | 'compact'
}>(({ $density }) => ({
  flex: 1,
  minHeight: $density === 'compact' ? '56px' : '24px',
  maxHeight: $density === 'compact' ? '120px' : '150px',
  resize: 'none',
  border: 'none',
  outline: 'none',
  background: 'transparent',
  color: 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-body)',
  fontSize: $density === 'compact' ? '0.9rem' : '0.95rem',
  lineHeight: 1.5,
  padding: '0',
  // Ensure no browser focus ring appears
  '&:focus': {
    outline: 'none',
    border: 'none',
    boxShadow: 'none',
  },
  '&:focus-visible': {
    outline: 'none',
  },
  '&::placeholder': {
    color: 'var(--game-text-muted, #64748b)',
  },
  '&:disabled': {
    color: 'var(--game-text-muted, #64748b)',
    cursor: 'not-allowed',
  },
  // Hide scrollbar but allow scrolling
  '&::-webkit-scrollbar': {
    width: '4px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'transparent',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-subtle, rgba(0, 240, 255, 0.2))',
    borderRadius: '2px',
  },
}))

const ActionButton = styled(IconButton, { shouldForwardProp: shouldForwardTransientProp })<{ $active?: boolean; $variant?: 'primary' | 'secondary' | 'default' }>(
  ({ $active, $variant = 'default' }) => ({
    padding: '8px',
    borderRadius: '10px',
    transition: 'all 0.2s ease',
    color:
      $variant === 'primary'
        ? 'var(--game-surface-dark, #0a1929)'
        : $active
        ? 'var(--game-primary, #00f0ff)'
        : 'var(--game-text-muted, #64748b)',
    background:
      $variant === 'primary'
        ? 'var(--game-primary, #00f0ff)'
        : $active
        ? 'rgba(0, 240, 255, 0.15)'
        : 'transparent',
    border: $active ? '1px solid var(--game-primary, #00f0ff)' : '1px solid transparent',
    '&:hover': {
      background:
        $variant === 'primary'
          ? 'var(--game-primary-light, #66f7ff)'
          : 'rgba(0, 240, 255, 0.1)',
      color:
        $variant === 'primary'
          ? 'var(--game-surface-dark, #0a1929)'
          : 'var(--game-primary, #00f0ff)',
    },
    '&:disabled': {
      color: 'var(--game-text-muted, #64748b)',
      background: $variant === 'primary' ? 'rgba(0, 240, 255, 0.3)' : 'transparent',
      cursor: 'not-allowed',
    },
  })
)

// The composer's one big primary action — chunky + labeled, deliberately not
// the tiny send arrow of mainstream chat wrappers.
const SendButton = styled('button')(({ disabled }) => ({
  display: 'inline-flex',
  alignItems: 'center',
  gap: '6px',
  height: '40px',
  padding: '0 18px',
  flexShrink: 0,
  borderRadius: '12px',
  border: 'none',
  cursor: disabled ? 'not-allowed' : 'pointer',
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.85rem',
  fontWeight: 600,
  letterSpacing: '0.02em',
  color: 'var(--game-surface-dark, #0a1929)',
  background: disabled ? 'rgba(0, 240, 255, 0.3)' : 'var(--game-primary, #00f0ff)',
  transition: 'all 0.2s ease',
  '&:hover': disabled ? {} : { background: 'var(--game-primary-light, #66f7ff)' },
  '&:active': disabled ? {} : { transform: 'scale(0.98)' },
}))

// Stop button: occupies the same footprint as Send (no layout thrash on the
// send↔stop swap) but reads as "interrupt" — a filled square glyph on a muted
// surface with a subtle stop-colored border, not the primary cyan.
const StopButton = styled('button')({
  display: 'inline-flex',
  alignItems: 'center',
  gap: '6px',
  height: '40px',
  padding: '0 18px',
  flexShrink: 0,
  borderRadius: '12px',
  cursor: 'pointer',
  fontFamily: 'var(--game-font-heading)',
  fontSize: '0.85rem',
  fontWeight: 600,
  letterSpacing: '0.02em',
  color: 'var(--game-error, #ff5252)',
  background: 'var(--game-surface-light, rgba(255, 82, 82, 0.12))',
  border: '1px solid var(--game-error, #ff5252)',
  transition: 'all 0.2s ease',
  '&:hover': { background: 'rgba(255, 82, 82, 0.22)' },
  '&:active': { transform: 'scale(0.98)' },
})

const CounterRow = styled(Box)({
  display: 'flex',
  justifyContent: 'space-between',
  alignItems: 'center',
  marginTop: '6px',
  padding: '0 4px',
})

const CounterText = styled(Typography, { shouldForwardProp: shouldForwardTransientProp })<{ $warning?: boolean }>(({ $warning }) => ({
  fontSize: '0.7rem',
  color: $warning ? 'var(--game-warning, #ffc107)' : 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
}))

const SummarizingOverlay = styled(motion.div)({
  position: 'absolute',
  inset: 0,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: 'rgba(10, 25, 41, 0.9)',
  borderRadius: '16px',
  zIndex: 10,
})

const SummarizingText = styled(Typography)({
  color: 'var(--game-primary, #00f0ff)',
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.85rem',
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
})

const PulsingDot = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $delay: number }>(({ $delay }) => ({
  width: '6px',
  height: '6px',
  borderRadius: '50%',
  backgroundColor: 'var(--game-primary, #00f0ff)',
  animation: 'pulse 1.4s ease-in-out infinite',
  animationDelay: `${$delay}s`,
  '@keyframes pulse': {
    '0%, 80%, 100%': {
      transform: 'scale(0.6)',
      opacity: 0.5,
    },
    '40%': {
      transform: 'scale(1)',
      opacity: 1,
    },
  },
}))

// =============================================================================
// COMPONENT
// =============================================================================

export function GameChatInput({
  value,
  onChange,
  onSend,
  onFileUpload,
  onFocusChange,
  onVoiceToggle,
  onVideoToggle,
  disabled = false,
  isLoading = false,
  isStreaming = false,
  onStop,
  placeholder = 'Type your message...',
  maxLength = 32000,
  voiceActive = false,
  showVoiceControls = false,
  showVideoControls = false,
  ecosystemId,
  agentId,
  conversationId,
  conversationSlug,
  onCommandsChange,
  tokenCount,
  contextLimit,
  contextFooterSlot,
  contextFooterLoading = false,
  modelContextCaps,
  isSummarizing = false,
  voiceSlot,
  modeSlot,
  // Image/attachment props
  showImageAttachButton = false,
  attachments = [],
  onFilesSelected,
  onRemoveAttachment,
  onRetryAttachment,
  isUploadingAttachments = false,
  supportedFormats = ['image/jpeg', 'image/png', 'image/gif', 'image/webp'],
  pasteAsFileThreshold = 6000,
  density = 'default',
}: GameChatInputProps) {
  const isCompact = density === 'compact'
  const [showFileUpload, setShowFileUpload] = useState(false)
  const [isComposing, setIsComposing] = useState(false)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploadSuccess, setUploadSuccess] = useState<string | null>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const containerRef = useRef<HTMLDivElement>(null)
  const blurTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const imageInputRef = useRef<HTMLInputElement>(null)
  const toolsAnchorRef = useRef<HTMLButtonElement>(null)
  const [toolsOpen, setToolsOpen] = useState(false)
  const theme = useTheme()
  // Drives the responsive collapse: on narrow viewports (or the compact
  // sidebar surface) secondary controls move to their own row so the textarea
  // keeps the majority of the input width.
  const isNarrow = useMediaQuery(theme.breakpoints.down('sm'))

  // File service
  const fileService = ecosystemId ? new ChatFileService(ecosystemId, agentId, conversationId) : null

  // @mention autocomplete
  const handleMentionInsert = useCallback(
    (mention: string, startPos: number, endPos: number) => {
      const newValue = value.substring(0, startPos) + mention + ' ' + value.substring(endPos)
      const cursorPos = startPos + mention.length + 1
      onChange(newValue)

      // Focus and set cursor position
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          const input = inputRef.current
          if (input) {
            input.focus()
            input.setSelectionRange(cursorPos, cursorPos)
          }
        })
      })
    },
    [value, onChange]
  )

  const mentionAutocomplete = useMentionAutocomplete(value, handleMentionInsert)

  // Slash-command autocomplete. Selecting an item removes the `/<query>` from
  // the textarea and pushes the chosen command onto pendingCommands; the
  // chip rendered above the textarea shows it. Phase 3 will pick this up and
  // serialize it into message_metadata.commands[] on send.
  const [pendingCommands, setPendingCommands] = useState<MessageCommandRef[]>([])

  const removeCommandAt = useCallback(
    (idx: number) => {
      setPendingCommands((prev) => {
        const next = prev.filter((_, i) => i !== idx)
        onCommandsChange?.(next)
        return next
      })
    },
    [onCommandsChange],
  )

  const handleCommandPicked = useCallback(
    (command: MessageCommandRef, startPos: number, endPos: number) => {
      // Strip the `/<query>` fragment that opened the palette.
      const newValue = value.substring(0, startPos) + value.substring(endPos)
      onChange(newValue)
      setPendingCommands((prev) => {
        const next = [...prev, command]
        onCommandsChange?.(next)
        return next
      })
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          const input = inputRef.current
          if (input) {
            input.focus()
            input.setSelectionRange(startPos, startPos)
          }
        })
      })
    },
    [value, onChange, onCommandsChange],
  )

  const slashAutocomplete = useSlashCommandAutocomplete(
    conversationSlug,
    handleCommandPicked,
  )

  // Composer focus reporting. Blur is debounced and re-checked against the
  // container so moving focus to an in-composer control (radial "+", send,
  // voice toggle) is not reported as the composer losing focus.
  const handleInputFocus = useCallback(() => {
    if (blurTimerRef.current) {
      clearTimeout(blurTimerRef.current)
      blurTimerRef.current = null
    }
    onFocusChange?.(true)
  }, [onFocusChange])

  const handleInputBlur = useCallback(() => {
    if (!onFocusChange) return
    if (blurTimerRef.current) clearTimeout(blurTimerRef.current)
    blurTimerRef.current = setTimeout(() => {
      blurTimerRef.current = null
      const active = document.activeElement
      if (active && containerRef.current?.contains(active)) return
      onFocusChange(false)
    }, 150)
  }, [onFocusChange])

  // Flush the pending blur timer on unmount so a queued callback never fires
  // against a torn-down tree.
  useEffect(() => {
    return () => {
      if (blurTimerRef.current) clearTimeout(blurTimerRef.current)
    }
  }, [])

  // Auto-resize textarea
  const maxInputScrollHeight = isCompact ? 120 : 150
  useEffect(() => {
    const textarea = inputRef.current
    if (textarea) {
      textarea.style.height = 'auto'
      textarea.style.height = `${Math.min(textarea.scrollHeight, maxInputScrollHeight)}px`
    }
  }, [value, maxInputScrollHeight])

  // Handle input change
  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const newValue = e.target.value
    // No hard length gate. A large paste (e.g. a pasted article) must land in
    // the input, not silently vanish — the previous `length > maxLength` early
    // return swallowed the whole paste and was why pasting long text "did
    // nothing". `maxLength` is now a soft display threshold only; the backend
    // message body is uncapped and the token/context budget governs the real
    // limit (parity with Claude Code / ChatGPT).
    onChange(newValue)

    // Update mention + slash-command autocompletes
    const cursorPosition = e.target.selectionStart || 0
    mentionAutocomplete.handleInputChange(newValue, cursorPosition)
    slashAutocomplete.handleInputChange(newValue, cursorPosition)
  }

  // Handle key press
  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // Slash autocomplete takes priority when its popover is open — the
    // mention popover never overlaps it since the triggers are distinct.
    if (slashAutocomplete.isOpen) {
      const handled = slashAutocomplete.handleKeyDown(e)
      if (handled) return
    }
    if (mentionAutocomplete.isOpen) {
      const handled = mentionAutocomplete.handleKeyDown(e)
      if (handled) return
    }

    // Escape interrupts an in-flight response (parity with Claude's Esc-to-stop).
    // Runs only after the autocomplete popovers have had a chance to consume
    // Escape (they return handled=true above when open), so Esc still closes an
    // open palette first and only stops generation when no popover is showing.
    if (e.key === 'Escape' && onStop && isBusy) {
      e.preventDefault()
      onStop()
      return
    }

    // Send on Enter (without Shift)
    if (e.key === 'Enter' && !e.shiftKey && !isComposing) {
      e.preventDefault()
      handleSend()
    }
  }

  // Handle send
  const handleSend = () => {
    // Can send if we have text OR attachments (all uploaded) OR commands.
    const hasText = value.trim().length > 0
    const hasUploadedAttachments = attachments.some(a => a.status === 'uploaded')
    const hasCommands = pendingCommands.length > 0
    const canSend =
      (hasText || hasUploadedAttachments || hasCommands) && !isUploadingAttachments

    if (!canSend || disabled || isLoading || isSummarizing) return
    onSend(value.trim(), pendingCommands.length > 0 ? { commands: pendingCommands } : undefined)

    // Clear the chip bar — the parent has them now.
    setPendingCommands([])
    onCommandsChange?.([])

    // Refocus input
    requestAnimationFrame(() => {
      inputRef.current?.focus()
    })
  }

  // Handle paste: images → attachment (vision), then large text → file chip.
  const handlePaste = useCallback(
    (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
      const clipboard = e.clipboardData
      if (!clipboard || !onFilesSelected) return

      // 1) Pasted image(s) → attachment. Only when the vision path is wired;
      // pasting a screenshot must never dump a base64 blob into the textarea.
      if (showImageAttachButton) {
        const imageFiles: File[] = []
        for (let i = 0; i < clipboard.items.length; i++) {
          const item = clipboard.items[i]
          if (item.type.startsWith('image/') && supportedFormats.includes(item.type)) {
            const file = item.getAsFile()
            if (file) imageFiles.push(file)
          }
        }
        if (imageFiles.length > 0) {
          e.preventDefault()
          onFilesSelected(imageFiles)
          return
        }
      }

      // 2) Large pasted text → "Pasted text" file chip instead of flooding the
      // textarea (ChatGPT/Claude behavior). Independent of vision — a text blob
      // is a document, not an image. Sub-threshold pastes fall through to the
      // native textarea unchanged, preserving the deliberate "don't swallow
      // pastes" fix.
      if (pasteAsFileThreshold > 0) {
        const text = clipboard.getData('text/plain')
        if (
          text &&
          (text.length >= pasteAsFileThreshold ||
            text.split('\n').length > PASTE_AS_FILE_LINE_THRESHOLD)
        ) {
          e.preventDefault()
          onFilesSelected([buildPastedTextFile(text)])
        }
      }
    },
    [showImageAttachButton, onFilesSelected, supportedFormats, pasteAsFileThreshold]
  )

  // "Show in text field" — pull a pasted-text chip's content back into the
  // composer and drop the chip, so the paste→file conversion is a reversible
  // aid and never a one-way trap (ChatGPT parity).
  const handleRestorePastedText = useCallback(
    async (id: string) => {
      const att = attachments.find((a) => a.id === id)
      if (!att) return
      let text = ''
      try {
        text = await att.file.text()
      } catch {
        return
      }
      onChange(value ? `${value}\n\n${text}` : text)
      onRemoveAttachment?.(id)
      requestAnimationFrame(() => inputRef.current?.focus())
    },
    [attachments, value, onChange, onRemoveAttachment]
  )

  // Handle image file input change
  const handleImageInputChange = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const files = e.target.files
      if (!files || !onFilesSelected) return

      const fileArray = Array.from(files)
      onFilesSelected(fileArray)

      // Reset input so same file can be selected again
      e.target.value = ''
    },
    [onFilesSelected]
  )

  // Open image file picker
  const handleImageAttachClick = () => {
    imageInputRef.current?.click()
  }

  // Handle file upload
  const handleFileUpload = async (files: UploadFile[]) => {
    if (!fileService || !onFileUpload) return

    try {
      setUploadError(null)
      setUploadSuccess(null)

      // Validate files
      const validationResults = files.map((file) => fileService.validateFile(file.originalFile))
      const invalidFiles = validationResults.filter((result) => !result.valid)

      if (invalidFiles.length > 0) {
        setUploadError(`Invalid files: ${invalidFiles.map((_, i) => files[i].name).join(', ')}`)
        return
      }

      // Upload files
      const results = await fileService.uploadFiles(files)
      const successfulUploads = results.filter((result) => result.success)
      const failedUploads = results.filter((result) => !result.success)

      if (successfulUploads.length > 0) {
        setUploadSuccess(`Successfully uploaded ${successfulUploads.length} file(s)`)

        const uploadedFiles = successfulUploads.map((result) => ({
          id: result.fileId,
          filename: result.filename,
          size: result.size,
          type: result.type,
          uploadTime: new Date().toISOString(),
          processingStatus: 'uploading' as const,
        }))

        await onFileUpload(uploadedFiles)
      }

      if (failedUploads.length > 0) {
        const errorMessages = failedUploads.map((result) => `${result.filename}: ${result.error}`).join(', ')
        setUploadError(`Upload failed: ${errorMessages}`)
      }

      setShowFileUpload(false)
    } catch (error) {
      log.error('File upload failed:', error)
      setUploadError(error instanceof Error ? error.message : 'Upload failed')
    }
  }

  // File upload restrictions
  const fileUploadDisabled = modelContextCaps?.feature_restrictions?.file_upload === false
  const fileUploadWarning = modelContextCaps?.restriction_warnings?.file_upload

  // Token warning threshold
  const tokenWarning = tokenCount && contextLimit ? tokenCount > contextLimit * 0.9 : false
  const charWarning = value.length > maxLength * 0.9

  // Text input is disabled only when explicitly disabled or summarizing context
  // We keep it enabled during loading so users can type their next message
  const isTextInputDisabled = disabled || isSummarizing

  // Other controls (attach buttons, voice controls) are disabled during loading
  const isControlsDisabled = disabled || isLoading || isSummarizing

  // Determine if send button should be enabled
  const hasText = value.trim().length > 0
  const hasUploadedAttachments = attachments.some(a => a.status === 'uploaded')
  const hasCommands = pendingCommands.length > 0
  const canSend =
    (hasText || hasUploadedAttachments || hasCommands) && !isUploadingAttachments && !isLoading

  // A response is in-flight from send until completion/abort. When the caller
  // wires onStop we swap Send → Stop across this whole window (rather than just
  // disabling Send), matching ChatGPT/Claude.
  const isBusy = isLoading || isStreaming
  const showStop = isBusy && !!onStop

  // Autocomplete a11y: point the textarea at the open popover's active option
  // so screen readers announce the highlighted mention/command as the user
  // arrows through it (aria-activedescendant pattern).
  const slashOpen = slashAutocomplete.isOpen
  const mentionOpen = mentionAutocomplete.isOpen
  const activeListboxId = slashOpen ? 'slash-listbox' : mentionOpen ? 'mention-listbox' : undefined
  const activeOptionId = slashOpen
    ? `slash-opt-${slashAutocomplete.selectedIndex}`
    : mentionOpen
      ? `mention-opt-${mentionAutocomplete.selectedIndex}`
      : undefined

  // Narrow viewport or compact sidebar → stack secondary controls on a second row.
  const stacked = isNarrow || isCompact

  // Composer-owned "tool" actions (attach image/file, video). These collapse
  // into a single radial "+" so the input row stays uncluttered — several
  // inline control clusters flanking the textarea were the cause of the mobile
  // squeeze.
  const toolOptions: RadialMenuOption[] = []
  if (showImageAttachButton && onFilesSelected) {
    toolOptions.push({
      id: 'attach-image',
      icon: <ImageIcon fontSize="small" />,
      label: 'Images',
      description: 'Attach images',
      disabled: isControlsDisabled,
      onClick: handleImageAttachClick,
    })
  }
  if (onFileUpload && fileService) {
    toolOptions.push({
      id: 'attach-file',
      icon: <AttachFileIcon fontSize="small" />,
      label: 'Files',
      description: 'PDF, DOCX, XLSX, TXT',
      disabled: isControlsDisabled || fileUploadDisabled,
      onClick: () => setShowFileUpload(true),
    })
  }
  if (showVideoControls && onVideoToggle) {
    toolOptions.push({
      id: 'video',
      icon: <VideoCallIcon fontSize="small" />,
      label: 'Video',
      description: 'Start video conversation',
      disabled: isControlsDisabled,
      onClick: onVideoToggle,
    })
  }

  const hasRadialTools = toolOptions.length >= 2

  // Lead control: a radial "+" when there are 2+ tools, a single inline button
  // when there's exactly one, nothing when there are none.
  let leadControl: React.ReactNode = null
  if (hasRadialTools) {
    leadControl = (
      <GameTooltip title="Attach & tools">
        <span>
          <ActionButton
            ref={toolsAnchorRef}
            aria-label="Attach and tools"
            aria-haspopup="menu"
            aria-expanded={toolsOpen}
            onClick={() => setToolsOpen((o) => !o)}
            disabled={isControlsDisabled}
            $active={toolsOpen || attachments.length > 0}
            size="small"
          >
            <Badge
              badgeContent={attachments.length > 0 ? attachments.length : undefined}
              sx={{
                '& .MuiBadge-badge': {
                  backgroundColor: 'var(--game-primary, #00f0ff)',
                  color: 'var(--game-surface-dark, #0a1929)',
                  fontSize: '0.65rem',
                  minWidth: '16px',
                  height: '16px',
                },
              }}
            >
              <AddIcon fontSize="small" />
            </Badge>
          </ActionButton>
        </span>
      </GameTooltip>
    )
  } else if (toolOptions.length === 1) {
    const only = toolOptions[0]
    // Screen readers announce the lone lead control by its aria-label, so give it
    // a verb+noun action ("Attach images") — clearer than the bare noun ("Images")
    // the radial menu uses for its in-wheel bubbles.
    const leadAriaLabel =
      only.id === 'attach-image'
        ? 'Attach images'
        : only.id === 'attach-file'
          ? 'Attach files'
          : only.description || only.label
    leadControl = (
      <GameTooltip title={only.description || only.label}>
        <span>
          <ActionButton
            aria-label={leadAriaLabel}
            onClick={only.onClick}
            disabled={only.disabled}
            $active={only.id === 'attach-image' && attachments.length > 0}
            size="small"
          >
            {only.icon}
          </ActionButton>
        </span>
      </GameTooltip>
    )
  }

  // Voice toggle (mic on/off) — distinct from the push-to-talk voiceSlot.
  const voiceToggleControl = showVoiceControls && onVoiceToggle ? (
    <GameTooltip title={voiceActive ? 'Disable voice' : 'Enable voice'}>
      <ActionButton
        onClick={onVoiceToggle}
        disabled={isControlsDisabled}
        $active={voiceActive}
        size="small"
      >
        {voiceActive ? <MicIcon fontSize="small" /> : <MicOffIcon fontSize="small" />}
      </ActionButton>
    </GameTooltip>
  ) : null

  const hasSecondaryControls = Boolean(voiceToggleControl || modeSlot || voiceSlot)

  const secondaryControls = (
    <>
      {voiceToggleControl}
      {modeSlot}
      {voiceSlot}
    </>
  )

  return (
    <InputContainer ref={containerRef}>
      {/* Attachment bar (when attachments exist) */}
      <AnimatePresence>
        {attachments.length > 0 && (
          <GameAttachmentBar
            attachments={attachments}
            onRemove={onRemoveAttachment}
            onRetry={onRetryAttachment}
            onRestoreText={onRemoveAttachment ? handleRestorePastedText : undefined}
            previewSize={isCompact ? 'sm' : 'md'}
          />
        )}
      </AnimatePresence>

      {/* Slash-command chip row (above the textarea, next to attachments) */}
      {pendingCommands.length > 0 && (
        <Box
          sx={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: 0.75,
            mb: 0.75,
            px: 0.5,
          }}
        >
          {pendingCommands.map((cmd, idx) => (
            <SlashCommandChip
              key={`${cmd.kind}:${cmd.ref}:${idx}`}
              command={cmd}
              onRemove={() => removeCommandAt(idx)}
            />
          ))}
        </Box>
      )}

      <InputWrapper
        $density={density}
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.2 }}
      >
        {/* Lead control: radial "+" (or a single inline button) for attach/tools */}
        {leadControl}

        {/* Text input */}
        <TextInput
          ref={inputRef}
          $density={density}
          value={value}
          aria-label="Message"
          aria-autocomplete="list"
          aria-expanded={Boolean(activeListboxId)}
          aria-controls={activeListboxId}
          aria-activedescendant={activeOptionId}
          onChange={handleInputChange}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
          onFocus={handleInputFocus}
          onBlur={handleInputBlur}
          onClick={(e) => {
            const target = e.target as HTMLTextAreaElement
            const cursorPosition = target.selectionStart || 0
            mentionAutocomplete.handleInputChange(value, cursorPosition)
            slashAutocomplete.handleInputChange(value, cursorPosition)
          }}
          onCompositionStart={() => setIsComposing(true)}
          onCompositionEnd={() => setIsComposing(false)}
          placeholder={attachments.length > 0 ? 'Add a message or press send...' : placeholder}
          disabled={isTextInputDisabled}
          rows={1}
        />

        {/* Secondary controls inline on desktop; moved to their own row when stacked */}
        {!stacked && secondaryControls}

        {/* Primary action: Stop while a response streams, otherwise Send. The
            Stop button shares Send's footprint so the swap doesn't shift layout. */}
        {showStop ? (
          <GameTooltip title="Stop generating (Esc)">
            <span>
              <StopButton
                type="button"
                aria-label="Stop generating"
                onClick={() => onStop?.()}
              >
                <StopIcon sx={{ fontSize: 18 }} />
                {!isCompact && 'Stop'}
              </StopButton>
            </span>
          </GameTooltip>
        ) : (
          <GameTooltip title={isUploadingAttachments ? 'Waiting for uploads...' : isLoading ? 'Waiting for response...' : 'Send message'}>
            <span>
              <SendButton
                aria-label="Send message"
                onClick={handleSend}
                disabled={disabled || isSummarizing || !canSend}
              >
                <SendIcon sx={{ fontSize: 18 }} />
                {!isCompact && 'Send'}
              </SendButton>
            </span>
          </GameTooltip>
        )}
      </InputWrapper>

      {/* Secondary controls on their own row for narrow / compact layouts */}
      {stacked && hasSecondaryControls && (
        <SecondaryControlsRow>{secondaryControls}</SecondaryControlsRow>
      )}

      {/* Radial "tools" menu spun out from the lead "+" trigger */}
      {hasRadialTools && (
        <GameRadialMenu
          open={toolsOpen}
          onClose={() => setToolsOpen(false)}
          anchorEl={toolsAnchorRef.current}
          options={toolOptions}
          radius={stacked ? 104 : 92}
          optionSize={stacked ? 52 : 48}
          labelMode={stacked ? 'always' : 'tooltip'}
        />
      )}

      {/* Hidden file input for image attachments */}
      {showImageAttachButton && (
        <input
          ref={imageInputRef}
          type="file"
          accept={supportedFormats.join(',')}
          multiple
          onChange={handleImageInputChange}
          style={{ display: 'none' }}
        />
      )}

      {/* @mention autocomplete */}
      <MentionAutocomplete
        open={mentionAutocomplete.isOpen}
        suggestions={mentionAutocomplete.suggestions}
        selectedIndex={mentionAutocomplete.selectedIndex}
        query={mentionAutocomplete.mentionQuery}
        isLoading={mentionAutocomplete.isLoading}
        onSelect={mentionAutocomplete.handleSelect}
        position={{
          top: containerRef.current ? -(containerRef.current.offsetHeight + 10) : -60,
          left: 0,
        }}
      />

      {/* / slash-command autocomplete */}
      <SlashCommandAutocomplete
        open={slashAutocomplete.isOpen}
        suggestions={slashAutocomplete.suggestions}
        selectedIndex={slashAutocomplete.selectedIndex}
        query={slashAutocomplete.query}
        isLoading={slashAutocomplete.isLoading}
        onSelect={slashAutocomplete.handleSelect}
        position={{
          top: containerRef.current ? -(containerRef.current.offsetHeight + 10) : -60,
          left: 0,
        }}
      />

      {/* Counters row */}
      <CounterRow sx={isCompact ? { mt: 0.5, px: 0 } : undefined}>
        {/* Token count */}
        {contextFooterSlot ? (
          contextFooterSlot
        ) : tokenCount !== undefined && contextLimit ? (
          <CounterText $warning={tokenWarning}>
            {tokenCount.toLocaleString()}/{contextLimit.toLocaleString()} tokens
          </CounterText>
        ) : (
          <CounterText>
            {contextFooterLoading
              ? 'Estimating context…'
              : tokenCount === undefined && contextLimit === undefined
                ? 'Context estimate unavailable'
                : ''}
          </CounterText>
        )}

        {/* Character count */}
        {maxLength && (
          <CounterText $warning={charWarning}>
            {value.length}/{maxLength}
          </CounterText>
        )}
      </CounterRow>

      {/* Summarizing overlay */}
      <AnimatePresence>
        {isSummarizing && (
          <SummarizingOverlay
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2 }}
          >
            <SummarizingText>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: '4px', mr: 1 }}>
                <PulsingDot $delay={0} />
                <PulsingDot $delay={0.16} />
                <PulsingDot $delay={0.32} />
              </Box>
              Preparing context summary...
            </SummarizingText>
          </SummarizingOverlay>
        )}
      </AnimatePresence>

      {/* File upload modal */}
      {fileService && (
        <FileUploadModal
          open={showFileUpload}
          onClose={() => setShowFileUpload(false)}
          onUpload={handleFileUpload}
          maxFiles={fileService.getMaxFiles()}
          maxSize={fileService.getMaxFileSize()}
          acceptedTypes={fileService.getSupportedFileTypes()}
          disabled={isControlsDisabled}
        />
      )}

      {/* Success notification */}
      <Snackbar
        open={!!uploadSuccess}
        autoHideDuration={3000}
        onClose={() => setUploadSuccess(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert
          severity="success"
          onClose={() => setUploadSuccess(null)}
          sx={{
            bgcolor: 'rgba(0, 200, 83, 0.15)',
            border: '1px solid var(--game-success, #00c853)',
            color: 'var(--game-text-primary)',
          }}
        >
          {uploadSuccess}
        </Alert>
      </Snackbar>

      {/* Error notification */}
      <Snackbar
        open={!!uploadError}
        autoHideDuration={5000}
        onClose={() => setUploadError(null)}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'right' }}
      >
        <Alert
          severity="error"
          onClose={() => setUploadError(null)}
          sx={{
            bgcolor: 'rgba(255, 82, 82, 0.15)',
            border: '1px solid var(--game-error, #ff5252)',
            color: 'var(--game-text-primary)',
          }}
        >
          {uploadError}
        </Alert>
      </Snackbar>
    </InputContainer>
  )
}

export default GameChatInput
