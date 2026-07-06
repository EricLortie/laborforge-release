import React, { useCallback, useMemo, useState } from 'react'
import FileIcon from '@mui/icons-material/AttachFile'
import ToolIcon from '@mui/icons-material/Build'
import RoutingIcon from '@mui/icons-material/CallSplit'
import CancelIcon from '@mui/icons-material/Close'
import ImageIcon from '@mui/icons-material/Image'
import LinkIcon from '@mui/icons-material/Link'
import MicIcon from '@mui/icons-material/Mic'
import PersonIcon from '@mui/icons-material/Person'
import ReasoningIcon from '@mui/icons-material/Psychology'
import RetryIcon from '@mui/icons-material/Refresh'
import SystemIcon from '@mui/icons-material/Settings'
import AgentIcon from '@mui/icons-material/SmartToy'
import ModelIcon from '@mui/icons-material/AutoAwesome'
import ModeIcon from '@mui/icons-material/Tune'
import CheckIcon from '@mui/icons-material/Check'
import ContentCopyIcon from '@mui/icons-material/ContentCopy'
import EditIcon from '@mui/icons-material/Edit'
import {
  Box,
  Chip,
  IconButton,
  Typography,
  styled
} from '@mui/material'
import { motion } from 'framer-motion'
import type { ApprovalRequestArtifact, ContextualArtifact } from '../../types/artifacts'
import { isApprovalRequestArtifact } from '../../types/artifacts'
import type { Message } from '../../types/chat'
import { formatMessageTime } from '../../utils/dateTime'
import { parseSpeakerPrefix } from '../../utils/textUtils'
import MarkdownRenderer from '../chat/MarkdownRenderer'
import { SpeakerBadge } from '../common/EntityBadges'
import { SafeAvatar } from '../common/SafeAvatar'
import { GameApprovalCard } from './GameApprovalCard'
import { GameArtifactCard } from './GameArtifactCard'
import { GameMediaRenderer, type MediaItem } from './GameMediaRenderer'
import { GameMessageFeedback } from './GameMessageFeedback'
import { shouldForwardTransientProp } from '../../utils/styled'
import BoltIcon from '@mui/icons-material/Bolt'
import { GameButton, GameChip, GameTooltip } from '../game'
import { summarizeInstinctCall, TONE_CHIP, type InstinctSummary } from './GameInstinctCard'
import type { ToolUsageDetail } from './GameToolExecutionCard'
/**
 * GameMessageBubble Component
 *
 * Game-themed message bubble for chat interfaces.
 * Supports user, agent, and system message styling with game theme variables.
 */

// =============================================================================
// TYPES
// =============================================================================

export type MessageSender = 'user' | 'agent' | 'system'

export interface GameMessageBubbleProps {
  /** The message to render */
  message: Message
  /** Index in the message list (for animation stagger) */
  index?: number
  /** Agent name for display */
  agentName?: string
  /** Agent avatar URL */
  agentAvatarUrl?: string
  /** User display name override */
  userDisplayName?: string
  /** Whether to show tool usage indicator */
  showToolUsage?: boolean
  /** Callback when tool usage is clicked */
  onToolUsageClick?: (toolDetails: any[]) => void
  /** Callback when reasoning is clicked */
  onReasoningClick?: (reasoning: string) => void
  /** Whether this is a streaming/placeholder message */
  isStreaming?: boolean
  /** Custom typing indicator */
  typingIndicator?: React.ReactNode
  /** Whether the user is a superadmin (shows debug info) */
  isSuperadmin?: boolean
  /** Whether to show inline artifacts */
  showInlineArtifacts?: boolean
  /** Called when an artifact is clicked */
  onArtifactClick?: (artifact: ContextualArtifact) => void
  /** Called when an artifact action is triggered */
  onArtifactAction?: (action: any, artifact: ContextualArtifact) => void
  /** Called when an approval request artifact is decided. */
  onApprovalDecision?: (artifact: ApprovalRequestArtifact, approved: boolean, reason?: string) => void
  /** Ecosystem slug for navigation */
  ecosystemSlug?: string
  /** Called when user wants to retry/resend the last message */
  onRetry?: () => void
  /** Called when user wants to cancel the current streaming */
  onCancel?: () => void
  /**
   * Called to regenerate this response (re-run the last turn). When provided a
   * regenerate button is shown; the list passes it only for the last completed
   * assistant message.
   */
  onRegenerate?: () => void
  /**
   * Called with the edited text when the user saves an inline edit of their own
   * message. When provided, an edit button is shown (user messages only).
   */
  onEdit?: (newText: string) => void
  /** Whether to show RLHF feedback buttons on agent messages */
  showFeedback?: boolean
  /** Callback when RLHF feedback changes */
  onFeedbackChange?: (type: string | null) => void
  /** When true, bubble is rendered with the "deep-link target" highlight. */
  highlighted?: boolean
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const BubbleContainer = styled(motion.div, { shouldForwardProp: shouldForwardTransientProp })<{ $isUser: boolean }>(({ $isUser }) => ({
  display: 'flex',
  flexDirection: 'row',
  gap: '12px',
  marginBottom: '16px',
  alignItems: 'flex-start',
  scrollMarginTop: '16px',
  borderRadius: '10px',
  transition: 'background-color 0.3s ease, box-shadow 0.3s ease',
  '&.message-target': {
    backgroundColor: 'var(--game-primary-glow, rgba(0, 240, 255, 0.08))',
    boxShadow: '0 0 0 2px var(--game-primary-dim, rgba(0, 240, 255, 0.35))',
  },
}))

const AvatarWrapper = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $isUser: boolean; $isSystem: boolean }>(({ $isUser, $isSystem }) => ({
  flexShrink: 0,
  width: 36,
  height: 36,
  borderRadius: '50%',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  background: $isSystem
    ? 'var(--game-warning, #ffc107)'
    : $isUser
    ? 'var(--game-primary, #00f0ff)'
    : 'linear-gradient(135deg, var(--game-primary, #00f0ff) 0%, var(--game-secondary, #7c4dff) 100%)',
  border: `2px solid ${$isSystem ? 'var(--game-warning, #ffc107)' : 'var(--game-primary, #00f0ff)'}`,
  boxShadow: `0 0 12px ${$isSystem ? 'rgba(255, 193, 7, 0.4)' : 'var(--game-primary-glow, rgba(0, 240, 255, 0.3))'}`,
  color: 'var(--game-surface-dark, #0a1929)',
  fontSize: '1rem',
  '& svg': {
    fontSize: '1.2rem',
  },
}))

const BubbleContent = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $isUser: boolean; $isSystem: boolean }>(({ $isUser, $isSystem }) => ({
  flex: 1,
  minWidth: 0,
  maxWidth: '100%',
}))

const BubbleHeader = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  marginBottom: '6px',
  flexWrap: 'wrap',
})

const SenderName = styled(Typography, { shouldForwardProp: shouldForwardTransientProp })<{ $isUser: boolean; $isSystem: boolean }>(({ $isUser, $isSystem }) => ({
  fontWeight: 600,
  fontSize: '0.85rem',
  color: $isSystem
    ? 'var(--game-warning, #ffc107)'
    : $isUser
    ? 'var(--game-primary, #00f0ff)'
    : 'var(--game-text-primary, #ffffff)',
  fontFamily: 'var(--game-font-heading)',
  textShadow: $isSystem
    ? '0 0 8px rgba(255, 193, 7, 0.5)'
    : $isUser
    ? '0 0 8px var(--game-primary-glow, rgba(0, 240, 255, 0.3))'
    : 'none',
}))

const MessagePaper = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $isUser: boolean; $isSystem: boolean; $isStreaming: boolean }>(
  ({ $isUser, $isSystem, $isStreaming }) => ({
    padding: '12px 16px',
    borderRadius: '12px',
    position: 'relative',
    overflow: 'hidden',

    // Background based on sender
    background: $isSystem
      ? 'rgba(255, 193, 7, 0.08)'
      : $isUser
      ? 'linear-gradient(135deg, rgba(0, 240, 255, 0.15) 0%, rgba(0, 240, 255, 0.08) 100%)'
      : 'var(--game-surface-medium, rgba(30, 41, 59, 0.8))',

    // Border
    border: `1px solid ${
      $isSystem
        ? 'var(--game-warning, #ffc107)'
        : $isUser
        ? 'var(--game-primary, #00f0ff)'
        : 'var(--game-border-subtle, rgba(0, 240, 255, 0.1))'
    }`,
    borderStyle: $isSystem ? 'dashed' : 'solid',

    // Glow effect for user messages
    ...($isUser && {
      boxShadow: '0 0 20px var(--game-primary-glow, rgba(0, 240, 255, 0.15))',
    }),

    // Streaming indicator
    ...($isStreaming && {
      '&::after': {
        content: '""',
        position: 'absolute',
        bottom: 0,
        left: 0,
        right: 0,
        height: '2px',
        background: 'linear-gradient(90deg, transparent, var(--game-primary, #00f0ff), transparent)',
        animation: 'streamingPulse 1.5s ease-in-out infinite',
      },
    }),

    // Animation keyframes
    '@keyframes streamingPulse': {
      '0%, 100%': {
        opacity: 0.3,
        transform: 'scaleX(0.5)',
      },
      '50%': {
        opacity: 1,
        transform: 'scaleX(1)',
      },
    },

    // Text styling
    color: 'var(--game-text-primary, #ffffff)',
    fontFamily: 'var(--game-font-body)',
    fontSize: '0.9rem',
    lineHeight: 1.6,

    // Markdown content styling overrides for game theme
    '& p': {
      marginBottom: '0.5em',
      '&:last-child': { marginBottom: 0 },
    },
    '& code': {
      backgroundColor: 'rgba(0, 240, 255, 0.1)',
      border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
      borderRadius: '4px',
      padding: '0.1em 0.3em',
      fontFamily: 'monospace',
      fontSize: '0.85em',
    },
    '& pre': {
      backgroundColor: 'var(--game-surface-dark, rgba(10, 25, 41, 0.9))',
      border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
      borderRadius: '8px',
      padding: '12px',
      overflow: 'auto',
      '& code': {
        backgroundColor: 'transparent',
        border: 'none',
        padding: 0,
      },
    },
    '& a': {
      color: 'var(--game-primary, #00f0ff)',
      textDecoration: 'underline',
      '&:hover': {
        color: 'var(--game-primary-light, #66f7ff)',
      },
    },
    '& blockquote': {
      borderLeft: '3px solid var(--game-primary, #00f0ff)',
      paddingLeft: '12px',
      marginLeft: 0,
      color: 'var(--game-text-secondary, #a0aec0)',
      fontStyle: 'italic',
    },
  })
)

const TimestampText = styled(Typography)({
  fontSize: '0.7rem',
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
})

const MetadataChip = styled(Chip)({
  height: '20px',
  fontSize: '0.65rem',
  fontWeight: 500,
  backgroundColor: 'rgba(0, 240, 255, 0.1)',
  color: 'var(--game-text-secondary, #a0aec0)',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.15))',
  '& .MuiChip-icon': {
    color: 'var(--game-primary, #00f0ff)',
    fontSize: '0.9rem',
  },
  '& .MuiChip-label': {
    paddingLeft: '4px',
    paddingRight: '6px',
  },
})

const ToolExecutingIndicator = styled(Box)({
  display: 'flex',
  alignItems: 'center',
  gap: '8px',
  padding: '8px 12px',
  marginTop: '8px',
  borderRadius: '8px',
  backgroundColor: 'rgba(0, 240, 255, 0.05)',
  border: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
})

const ToolDot = styled(Box, { shouldForwardProp: shouldForwardTransientProp })<{ $delay: number }>(({ $delay }) => ({
  width: '6px',
  height: '6px',
  borderRadius: '50%',
  backgroundColor: 'var(--game-primary, #00f0ff)',
  animation: 'toolDotPulse 1.4s ease-in-out infinite',
  animationDelay: `${$delay}s`,
  '@keyframes toolDotPulse': {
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
// ANIMATION VARIANTS
// =============================================================================

const bubbleVariants = {
  hidden: {
    opacity: 0,
    y: 10,
    scale: 0.98,
  },
  visible: (index: number) => ({
    opacity: 1,
    y: 0,
    scale: 1,
    transition: {
      duration: 0.2,
      delay: Math.min(index * 0.03, 0.3), // Cap delay for long lists
      ease: [0.4, 0, 0.2, 1],
    },
  }),
}

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

function getSenderInfo(message: Message, agentName?: string, userDisplayName?: string) {
  const sender = message.sender as MessageSender
  const isUser = sender === 'user'
  const isSystem = sender === 'system'

  // Shared public transcript: API provides per-message sender label (multi-agent); do not use thread primary agent.
  // Skip the generic word "Agent" so the bubble can resolve a real name (parsed prefix, etc.).
  if (message.metadata?.shared_transcript === true) {
    const sl = message.metadata?.shared_sender_label
    if (typeof sl === 'string' && sl.trim() && !/^agent$/i.test(sl.trim())) {
      if (isUser) {
        return { name: sl.trim(), isUser: true, isSystem: false }
      }
      if (isSystem) {
        return { name: sl.trim(), isUser: false, isSystem: true }
      }
      return { name: sl.trim(), isUser: false, isSystem: false }
    }
  }

  // Check for routed agent
  if (!isUser && message.metadata?.routed_agent) {
    return {
      name: message.metadata.routed_agent.agent_name || 'Assistant',
      isUser: false,
      isSystem: false,
    }
  }

  // Use sender_info if available
  if (message.sender_info) {
    return {
      name: message.sender_info.display_name || message.sender_info.name || 'Unknown',
      isUser,
      isSystem: message.sender_info.type === 'system',
    }
  }

  // Fallback
  if (isUser) {
    return { name: userDisplayName || 'You', isUser: true, isSystem: false }
  } else if (isSystem) {
    return { name: 'System', isUser: false, isSystem: true }
  } else {
    return { name: agentName || 'Assistant', isUser: false, isSystem: false }
  }
}

/**
 * Chat header should show a person's name, not the role word "Agent".
 * Prefer [Speaker]: prefix, then non-generic labels; avoid thread title on shared transcripts.
 */
function resolveMessageSenderDisplayName(
  message: Message,
  senderName: string,
  isUser: boolean,
  isSystem: boolean,
  parsedSpeaker: string | undefined,
  agentName?: string
): string {
  if (isUser || isSystem) {
    return senderName
  }

  const raw = String(senderName || '').trim()
  const isGenericRole = /^agent$/i.test(raw)

  if (parsedSpeaker?.trim()) {
    return parsedSpeaker.trim()
  }

  if (raw && !isGenericRole) {
    return raw
  }

  const sl = message.metadata?.shared_sender_label
  if (typeof sl === 'string' && sl.trim() && !/^agent$/i.test(sl.trim())) {
    return sl.trim()
  }

  if (!message.metadata?.shared_transcript && agentName?.trim()) {
    return agentName.trim()
  }

  if (message.metadata?.shared_transcript) {
    return 'Assistant'
  }

  return agentName?.trim() || 'Assistant'
}

function formatTimestamp(timestamp: Date | string | number | undefined): string {
  if (!timestamp) return ''
  // Live chat bubble — short HH:MM in browser locale. Uses the canonical
  // formatter so every chat surface keeps the same shape; if the platform
  // changes its mind on hour:minute vs hour:minute:second, only one place
  // changes.
  if (typeof timestamp === 'number') {
    return formatMessageTime(new Date(timestamp), 'chat')
  }
  return formatMessageTime(timestamp, 'chat')
}

// Style @mentions in text
function styleMentions(text: string): string {
  return text.replace(/@([a-zA-Z0-9_-]+)/g, '**@$1**')
}

// Shorten a model id for a compact chip: drop provider prefixes
// ("openrouter/anthropic/claude-sonnet-4" -> "claude-sonnet-4").
function shortModelName(model: string): string {
  const raw = String(model || '').trim()
  if (!raw) return ''
  return raw.split('/').pop() || raw
}

// =============================================================================
// COMPONENT
// =============================================================================

export function GameMessageBubble({
  message,
  index = 0,
  agentName,
  agentAvatarUrl,
  userDisplayName,
  showToolUsage = true,
  onToolUsageClick,
  onReasoningClick,
  isStreaming = false,
  typingIndicator,
  isSuperadmin = false,
  showInlineArtifacts = false,
  onArtifactClick,
  onArtifactAction,
  onApprovalDecision,
  ecosystemSlug,
  onRetry,
  onCancel,
  onRegenerate,
  onEdit,
  showFeedback = true,
  onFeedbackChange,
  highlighted = false,
}: GameMessageBubbleProps) {
  const messageText = typeof message.text === 'string' ? message.text : String(message.text || '')
  const { speaker: parsedSpeaker, cleanText: cleanedText } = parseSpeakerPrefix(messageText)

  const senderInfo = getSenderInfo(message, agentName, userDisplayName)
  const { name: senderName, isUser, isSystem } = senderInfo
  const displaySenderName = resolveMessageSenderDisplayName(
    message,
    senderName,
    isUser,
    isSystem,
    parsedSpeaker,
    agentName
  )

  // Provenance: which model / operating mode produced this assistant turn
  // (research: "label the model on every assistant message"). Defensively
  // sourced — renders nothing when unknown, so it's purely additive.
  const isAssistant = !isUser && !isSystem
  const modelLabel = isAssistant
    ? shortModelName(
        (message.metadata as any)?.model_used ||
          (message.metadata as any)?.model ||
          ''
      )
    : ''
  const modeLabel = isAssistant
    ? String((message.metadata as any)?.operating_mode || '').trim()
    : ''

  // Check for tool usage
  const hasToolUsage = !!(
    message.toolUsage ||
    (message.tool_usage_details && Array.isArray(message.tool_usage_details) && message.tool_usage_details.length > 0)
  )

  // Instinct (reflex) calls — surfaced as glanceable verdict chips inline so
  // the outcome reads at a glance without opening the tool dialog.
  const instinctSummaries: InstinctSummary[] = Array.isArray(message.tool_usage_details)
    ? (message.tool_usage_details
        .map((t) => summarizeInstinctCall(t as ToolUsageDetail))
        .filter(Boolean) as InstinctSummary[])
    : []

  // Check for reasoning
  const hasReasoning = !!(message.hasReasoning || message.reasoning || message.reasoning_details)

  // Check for voice message
  const isVoiceMessage =
    message.metadata?.is_voice_message ||
    message.metadata?.content_type === 'voice' ||
    message.content_type === 'voice' ||
    message.content_type === 'audio'

  // Check for routing
  const hasRouting = !isUser && message.metadata?.routed_agent

  // Check for tool executing state
  const isToolExecuting = message.metadata?.toolExecuting

  const displayText = isUser && cleanedText ? styleMentions(cleanedText) : cleanedText

  // Check if this is a placeholder
  const isPlaceholder = message.metadata?.placeholder && !messageText.trim()

  // Extract media items from message
  const mediaItems = useMemo((): MediaItem[] => {
    const items: MediaItem[] = []

    // Check for attachments in message metadata
    if (message.metadata?.attachments) {
      const attachments = Array.isArray(message.metadata.attachments)
        ? message.metadata.attachments
        : [message.metadata.attachments]

      attachments.forEach((attachment: any, idx: number) => {
        if (attachment.url || attachment.content) {
          items.push({
            id: attachment.id || `attachment-${idx}`,
            type: detectMediaType(attachment.mimeType || attachment.mime_type || attachment.type),
            url: attachment.url,
            name: attachment.name || attachment.filename || `Attachment ${idx + 1}`,
            mimeType: attachment.mimeType || attachment.mime_type || attachment.type,
            size: attachment.size,
            content: attachment.content,
            thumbnail: attachment.thumbnail,
          })
        }
      })
    }

    // Check for images in metadata
    if (message.metadata?.images) {
      const images = Array.isArray(message.metadata.images)
        ? message.metadata.images
        : [message.metadata.images]

      images.forEach((image: any, idx: number) => {
        items.push({
          id: image.id || `image-${idx}`,
          type: 'image',
          url: typeof image === 'string' ? image : image.url,
          name: image.name || image.alt || `Image ${idx + 1}`,
          mimeType: image.mimeType || 'image/png',
          thumbnail: image.thumbnail,
          dimensions: image.dimensions,
        })
      })
    }

    // Check for files in metadata
    if (message.metadata?.files) {
      const files = Array.isArray(message.metadata.files)
        ? message.metadata.files
        : [message.metadata.files]

      files.forEach((file: any, idx: number) => {
        items.push({
          id: file.id || `file-${idx}`,
          type: detectMediaType(file.mimeType || file.mime_type || file.type, file.name),
          url: file.url,
          name: file.name || file.filename || `File ${idx + 1}`,
          mimeType: file.mimeType || file.mime_type || file.type,
          size: file.size,
          content: file.content,
        })
      })
    }

    return items
  }, [message.metadata])

  // Extract inline artifacts from message
  const inlineArtifacts = useMemo((): ContextualArtifact[] => {
    if (!showInlineArtifacts) return []

    const artifacts: ContextualArtifact[] = []

    // Check for artifacts in message metadata
    if (message.metadata?.artifacts) {
      const msgArtifacts = Array.isArray(message.metadata.artifacts)
        ? message.metadata.artifacts
        : [message.metadata.artifacts]

      msgArtifacts.forEach((artifact: any) => {
        // Accept both the legacy `{type, ...}` shape and the canonical
        // `{display_type, ...}` shape (used by the shared-transcript mapper).
        const displayType = artifact.display_type || artifact.type
        if (displayType && artifact.data) {
          artifacts.push({
            artifact_id: artifact.artifact_id || artifact.id || `artifact-${Date.now()}-${Math.random()}`,
            display_type: displayType,
            title: artifact.title || '',
            description: artifact.description,
            data: artifact.data,
            relevance_score: artifact.relevance_score ?? artifact.relevance ?? 0.8,
            source_type: artifact.source_type ?? artifact.source ?? 'message',
            timestamp: artifact.timestamp || new Date().toISOString(),
          } as ContextualArtifact)
        }
      })
    }

    // Check for contextual_artifacts field
    if (message.metadata?.contextual_artifacts) {
      artifacts.push(...message.metadata.contextual_artifacts)
    }

    return artifacts
  }, [message.metadata, showInlineArtifacts])

  // Helper to detect media type from mime type or filename
  function detectMediaType(mimeType?: string, filename?: string): MediaItem['type'] {
    if (mimeType) {
      if (mimeType.startsWith('image/')) return 'image'
      if (mimeType.startsWith('video/')) return 'video'
      if (mimeType.startsWith('audio/')) return 'audio'
      if (mimeType === 'application/pdf') return 'pdf'
      if (mimeType === 'application/json') return 'json'
      if (mimeType === 'text/csv' || mimeType === 'application/csv') return 'csv'
      if (mimeType.includes('zip') || mimeType.includes('tar') || mimeType.includes('gzip')) return 'archive'
      if (mimeType.startsWith('text/') || mimeType.includes('javascript') || mimeType.includes('typescript')) return 'code'
    }

    if (filename) {
      const ext = filename.split('.').pop()?.toLowerCase()
      if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp'].includes(ext || '')) return 'image'
      if (['mp4', 'webm', 'mov', 'avi'].includes(ext || '')) return 'video'
      if (['mp3', 'wav', 'ogg', 'flac', 'm4a'].includes(ext || '')) return 'audio'
      if (ext === 'pdf') return 'pdf'
      if (ext === 'json') return 'json'
      if (ext === 'csv') return 'csv'
      if (['zip', 'tar', 'gz', 'rar', '7z'].includes(ext || '')) return 'archive'
      if (['js', 'ts', 'jsx', 'tsx', 'py', 'rb', 'go', 'rs', 'java', 'c', 'cpp', 'h', 'css', 'scss', 'html', 'xml', 'yaml', 'yml', 'md', 'sh', 'bash'].includes(ext || '')) return 'code'
    }

    return 'document'
  }

  // Get avatar icon
  const getAvatarContent = () => {
    if (isSystem) return <SystemIcon />
    if (isUser) return <PersonIcon />
    if (agentAvatarUrl) {
      return (
        <SafeAvatar
          src={agentAvatarUrl}
          alt={agentName}
          sx={{ width: 32, height: 32, border: 'none', boxShadow: 'none' }}
        >
          <AgentIcon />
        </SafeAvatar>
      )
    }
    return <AgentIcon />
  }

  // Check if this message can receive feedback (agent messages with IDs)
  const canShowFeedback = showFeedback && !isUser && !isSystem && message.id && !isStreaming && !isPlaceholder

  const messageAnchorId = message.id != null ? `m-${message.id}` : undefined

  const handleCopyLink = useCallback(async () => {
    if (!messageAnchorId || typeof window === 'undefined') return
    const url = `${window.location.origin}${window.location.pathname}${window.location.search}#${messageAnchorId}`
    try {
      await navigator.clipboard.writeText(url)
    } catch {
      // Fallback: update location hash so the user can copy from the address bar.
      window.location.hash = messageAnchorId
    }
  }, [messageAnchorId])

  // Copy the message *text* (not just a link) — the affordance users expect from
  // ChatGPT / Claude / LibreChat. Copies the cleaned content (speaker prefix
  // stripped, no mention styling).
  const [copiedText, setCopiedText] = useState(false)
  const handleCopyText = useCallback(async () => {
    if (!cleanedText) return
    try {
      await navigator.clipboard.writeText(cleanedText)
      setCopiedText(true)
      window.setTimeout(() => setCopiedText(false), 1500)
    } catch {
      /* clipboard unavailable — no-op */
    }
  }, [cleanedText])

  // Inline edit of a user message (edit & resend).
  const [isEditing, setIsEditing] = useState(false)
  const [editText, setEditText] = useState('')
  const handleStartEdit = useCallback(() => {
    setEditText(cleanedText)
    setIsEditing(true)
  }, [cleanedText])
  const handleCancelEdit = useCallback(() => setIsEditing(false), [])
  const handleSaveEdit = useCallback(() => {
    const trimmed = editText.trim()
    if (trimmed && onEdit) onEdit(trimmed)
    setIsEditing(false)
  }, [editText, onEdit])

  return (
    <BubbleContainer
      $isUser={isUser}
      id={messageAnchorId}
      data-message-id={message.id ?? undefined}
      className={`game-message-bubble${highlighted ? ' message-target' : ''}`}
      variants={bubbleVariants}
      initial="hidden"
      animate="visible"
      custom={index}
    >
      {/* Avatar */}
      <AvatarWrapper $isUser={isUser} $isSystem={isSystem}>
        {getAvatarContent()}
      </AvatarWrapper>

      {/* Content */}
      <BubbleContent $isUser={isUser} $isSystem={isSystem}>
        {/* Header with name, badges, and timestamp */}
        <BubbleHeader>
          <SenderName $isUser={isUser} $isSystem={isSystem}>
            {displaySenderName}
          </SenderName>

          {/* Speaker badge only when header shows a different name than the [Speaker]: tag */}
          {!isUser &&
            parsedSpeaker &&
            displaySenderName.trim().toLowerCase() !== parsedSpeaker.trim().toLowerCase() && (
              <SpeakerBadge speaker={parsedSpeaker} size="small" />
            )}

          {/* Routing badge */}
          {hasRouting && (
            <MetadataChip
              icon={<RoutingIcon />}
              label={`@${message.metadata?.routed_agent?.agent_slug ?? 'unknown'}`}
              size="small"
            />
          )}

          {/* Voice message badge */}
          {isVoiceMessage && (
            <MetadataChip
              icon={<MicIcon />}
              label="Voice"
              size="small"
            />
          )}

          {/* Model attribution — which model wrote this reply */}
          {modelLabel && (
            <GameTooltip title={`Model: ${modelLabel}`}>
              <MetadataChip
                icon={<ModelIcon />}
                label={modelLabel}
                size="small"
                data-testid="message-model-chip"
              />
            </GameTooltip>
          )}

          {/* Active operating mode for this turn */}
          {modeLabel && (
            <MetadataChip
              icon={<ModeIcon />}
              label={modeLabel}
              size="small"
              data-testid="message-mode-chip"
            />
          )}

          {/* Instinct verdicts — glanceable, click to open full tool detail */}
          {showToolUsage && instinctSummaries.map((s, i) => (
            <GameChip
              key={`instinct-${i}`}
              icon={<BoltIcon sx={{ fontSize: '0.85rem' }} />}
              label={`${s.kind}: ${s.label}`}
              color={TONE_CHIP[s.tone]}
              variant="soft"
              size="sm"
              onClick={() => {
                if (message.tool_usage_details) {
                  onToolUsageClick?.(message.tool_usage_details)
                }
              }}
              sx={{ cursor: 'pointer' }}
              data-testid="message-instinct-chip"
            />
          ))}

          {/* Tool usage indicator */}
          {showToolUsage && hasToolUsage && (
            <GameTooltip title="View tool usage">
              <IconButton
                size="small"
                onClick={() => {
                  if (message.tool_usage_details) {
                    onToolUsageClick?.(message.tool_usage_details)
                  }
                }}
                sx={{
                  padding: '2px',
                  color: 'var(--game-primary, #00f0ff)',
                  '&:hover': {
                    backgroundColor: 'rgba(0, 240, 255, 0.1)',
                  },
                }}
              >
                <ToolIcon sx={{ fontSize: '1rem' }} />
              </IconButton>
            </GameTooltip>
          )}

          {/* Reasoning indicator */}
          {hasReasoning && onReasoningClick && (
            <GameTooltip title="View reasoning">
              <IconButton
                size="small"
                onClick={() => onReasoningClick(message.reasoning || message.reasoning_details || '')}
                sx={{
                  padding: '2px',
                  color: 'var(--game-secondary, #7c4dff)',
                  '&:hover': {
                    backgroundColor: 'rgba(124, 77, 255, 0.1)',
                  },
                }}
              >
                <ReasoningIcon sx={{ fontSize: '1rem' }} />
              </IconButton>
            </GameTooltip>
          )}

          {/* Timestamp */}
          {message.timestamp && (
            <TimestampText>
              {formatTimestamp(message.timestamp)}
            </TimestampText>
          )}

          {/* Per-message cost (agent turns; ~ prefix when estimated) */}
          {!isUser && message.cost_usd != null && message.cost_status !== 'unknown' && (
            <GameTooltip
              title={
                message.cost_status === 'known'
                  ? 'Metered cost for this turn'
                  : 'Estimated cost (catalog pricing)'
              }
            >
              <TimestampText>
                {(message.cost_status === 'known' ? '' : '~') +
                  (message.cost_usd >= 0.01
                    ? `$${message.cost_usd.toFixed(2)}`
                    : `$${message.cost_usd.toPrecision(2)}`)}
              </TimestampText>
            </GameTooltip>
          )}

          {/* Edit & resend (user messages) */}
          {onEdit && !isEditing && (
            <GameTooltip title="Edit & resend">
              <IconButton
                size="small"
                onClick={handleStartEdit}
                aria-label="Edit message"
                data-agent-id={`edit-message-${message.id}`}
                data-agent-action="edit-message"
                sx={{
                  p: 0.25,
                  color: 'var(--game-text-muted)',
                  opacity: 0,
                  transition: 'opacity 0.15s ease, color 0.15s ease',
                  '.game-message-bubble:hover &, &:focus-visible': {
                    opacity: 1,
                  },
                  '&:hover': { color: 'var(--game-primary)' },
                }}
              >
                <EditIcon sx={{ fontSize: '0.95rem' }} />
              </IconButton>
            </GameTooltip>
          )}

          {/* Copy message text */}
          {cleanedText && (
            <GameTooltip title={copiedText ? 'Copied!' : 'Copy message'}>
              <IconButton
                size="small"
                onClick={handleCopyText}
                aria-label="Copy message text"
                data-agent-id={`copy-message-text-${message.id}`}
                data-agent-action="copy-message-text"
                sx={{
                  p: 0.25,
                  color: copiedText ? 'var(--game-success, #00c853)' : 'var(--game-text-muted)',
                  opacity: 0,
                  transition: 'opacity 0.15s ease, color 0.15s ease',
                  '.game-message-bubble:hover &, &:focus-visible': {
                    opacity: 1,
                  },
                  '&:hover': { color: 'var(--game-primary)' },
                }}
              >
                {copiedText ? (
                  <CheckIcon sx={{ fontSize: '0.95rem' }} />
                ) : (
                  <ContentCopyIcon sx={{ fontSize: '0.95rem' }} />
                )}
              </IconButton>
            </GameTooltip>
          )}

          {/* Copy link to this message */}
          {messageAnchorId && (
            <GameTooltip title="Copy link to this message">
              <IconButton
                size="small"
                onClick={handleCopyLink}
                aria-label="Copy link to this message"
                data-agent-id={`copy-message-link-${message.id}`}
                data-agent-action="copy-message-link"
                sx={{
                  p: 0.25,
                  color: 'var(--game-text-muted)',
                  opacity: 0,
                  transition: 'opacity 0.15s ease, color 0.15s ease',
                  '.game-message-bubble:hover &, &:focus-visible': {
                    opacity: 1,
                  },
                  '&:hover': { color: 'var(--game-primary)' },
                }}
              >
                <LinkIcon sx={{ fontSize: '0.95rem' }} />
              </IconButton>
            </GameTooltip>
          )}

          {/* Regenerate this response (re-run the last turn) */}
          {onRegenerate && (
            <GameTooltip title="Regenerate response">
              <IconButton
                size="small"
                onClick={onRegenerate}
                aria-label="Regenerate response"
                data-agent-id={`regenerate-message-${message.id}`}
                data-agent-action="regenerate-message"
                sx={{
                  p: 0.25,
                  color: 'var(--game-text-muted)',
                  opacity: 0,
                  transition: 'opacity 0.15s ease, color 0.15s ease',
                  '.game-message-bubble:hover &, &:focus-visible': {
                    opacity: 1,
                  },
                  '&:hover': { color: 'var(--game-primary)' },
                }}
              >
                <RetryIcon sx={{ fontSize: '0.95rem' }} />
              </IconButton>
            </GameTooltip>
          )}
        </BubbleHeader>

        {/* Message content */}
        <MessagePaper $isUser={isUser} $isSystem={isSystem} $isStreaming={isStreaming && !isPlaceholder}>
          {/* Inline edit mode (user messages) — replaces the rendered content */}
          {isEditing ? (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
              <textarea
                value={editText}
                onChange={(e) => setEditText(e.target.value)}
                autoFocus
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    handleSaveEdit()
                  } else if (e.key === 'Escape') {
                    e.preventDefault()
                    handleCancelEdit()
                  }
                }}
                style={{
                  width: '100%',
                  minHeight: 64,
                  resize: 'vertical',
                  background: 'var(--game-surface-dark)',
                  color: 'var(--game-text-primary)',
                  border: '1px solid var(--game-border-subtle)',
                  borderRadius: 8,
                  padding: 8,
                  fontFamily: 'var(--game-font-body)',
                  fontSize: '0.95rem',
                  boxSizing: 'border-box',
                }}
              />
              <Box sx={{ display: 'flex', gap: 1, justifyContent: 'flex-end' }}>
                <GameButton size="sm" variant="ghost" onClick={handleCancelEdit}>
                  Cancel
                </GameButton>
                <GameButton
                  size="sm"
                  variant="primary"
                  onClick={handleSaveEdit}
                  disabled={!editText.trim()}
                >
                  Save &amp; submit
                </GameButton>
              </Box>
            </Box>
          ) : isPlaceholder ? (
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, py: 0.5 }}>
              {typingIndicator || (
                <>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <ToolDot $delay={0} />
                    <ToolDot $delay={0.16} />
                    <ToolDot $delay={0.32} />
                  </Box>
                  <Typography
                    variant="caption"
                    sx={{
                      color: 'var(--game-text-muted, #64748b)',
                      fontFamily: 'var(--game-font-body)',
                      fontStyle: 'italic',
                    }}
                  >
                    Thinking...
                  </Typography>
                </>
              )}
              {(onCancel || onRetry) && (
                <Box sx={{ ml: 'auto', display: 'flex', gap: 0.5 }}>
                  {onCancel && (
                    <GameTooltip title="Cancel">
                      <IconButton
                        size="small"
                        onClick={onCancel}
                        sx={{
                          padding: '4px',
                          color: 'var(--game-text-muted, #64748b)',
                          '&:hover': {
                            color: 'var(--game-error, #ff5252)',
                            backgroundColor: 'rgba(255, 82, 82, 0.1)',
                          },
                        }}
                      >
                        <CancelIcon sx={{ fontSize: '1rem' }} />
                      </IconButton>
                    </GameTooltip>
                  )}
                  {onRetry && (
                    <GameTooltip title="Retry">
                      <IconButton
                        size="small"
                        onClick={onRetry}
                        sx={{
                          padding: '4px',
                          color: 'var(--game-text-muted, #64748b)',
                          '&:hover': {
                            color: 'var(--game-primary, #00f0ff)',
                            backgroundColor: 'rgba(0, 240, 255, 0.1)',
                          },
                        }}
                      >
                        <RetryIcon sx={{ fontSize: '1rem' }} />
                      </IconButton>
                    </GameTooltip>
                  )}
                </Box>
              )}
            </Box>
          ) : isToolExecuting && !displayText ? (
            /* Tool executing state */
            <ToolExecutingIndicator>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                <ToolDot $delay={0} />
                <ToolDot $delay={0.16} />
                <ToolDot $delay={0.32} />
              </Box>
              <Typography
                variant="caption"
                sx={{
                  color: 'var(--game-text-secondary, #a0aec0)',
                  fontFamily: 'var(--game-font-body)',
                  animation: 'textPulse 2s ease-in-out infinite',
                  '@keyframes textPulse': {
                    '0%, 100%': { opacity: 0.7 },
                    '50%': { opacity: 1 },
                  },
                }}
              >
                {isToolExecuting.message || `Executing ${isToolExecuting.tool_name}...`}
              </Typography>
            </ToolExecutingIndicator>
          ) : (
            /* Regular message content */
            <>
              {displayText && (
                <MarkdownRenderer
                  content={displayText}
                  source={isUser ? 'user' : 'llm'}
                />
              )}

              {message.metadata?.error && message.metadata?.error_detail && (
                <Typography
                  component="pre"
                  variant="caption"
                  sx={{
                    mt: displayText ? 1.5 : 0,
                    display: 'block',
                    whiteSpace: 'pre-wrap',
                    wordBreak: 'break-word',
                    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
                    color: 'var(--game-text-muted, #94a3b8)',
                    opacity: 0.95,
                  }}
                >
                  {String(message.metadata.error_detail)}
                </Typography>
              )}

              {/* Inline retry affordance for errored assistant turns.
                  The top error banner is suppressed when an inline error
                  bubble is present (GameChatContainer.tsx:1094); without
                  this button, an errored turn has no retry control at
                  all and the user has to either resend the message or
                  refresh. F4 in the 2026-06-03 chat-frontend friction
                  audit. */}
              {message.metadata?.error && onRetry && (
                <Box sx={{ mt: 1, display: 'flex', justifyContent: 'flex-end' }}>
                  <GameTooltip title="Retry this turn">
                    <IconButton
                      size="small"
                      onClick={onRetry}
                      sx={{
                        padding: '4px',
                        color: 'var(--game-text-muted, #64748b)',
                        '&:hover': {
                          color: 'var(--game-primary, #00f0ff)',
                          backgroundColor: 'rgba(0, 240, 255, 0.1)',
                        },
                      }}
                    >
                      <RetryIcon sx={{ fontSize: '1rem' }} />
                    </IconButton>
                  </GameTooltip>
                </Box>
              )}

              {/* Media items */}
              {mediaItems.length > 0 && (
                <Box sx={{ mt: displayText ? 2 : 0 }}>
                  <GameMediaRenderer
                    items={mediaItems}
                    layout={mediaItems.length === 1 ? 'inline' : mediaItems.length <= 4 ? 'grid' : 'list'}
                    allowDownload
                    onClick={(item) => {
                      if (item.url) {
                        window.open(item.url, '_blank')
                      }
                    }}
                  />
                </Box>
              )}

              {/* Inline artifacts */}
              {showInlineArtifacts && inlineArtifacts.length > 0 && (
                <Box
                  sx={{
                    mt: displayText || mediaItems.length > 0 ? 2 : 0,
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 1,
                  }}
                >
                  {inlineArtifacts.map((artifact) => {
                    // Approval requests get the dedicated card with explicit
                    // approve/deny actions — generic GameArtifactCard cannot
                    // render the urgency banner, expiry countdown, or decision
                    // surface needed for trust-critical interactions.
                    if (isApprovalRequestArtifact(artifact as any)) {
                      const approval = artifact as unknown as ApprovalRequestArtifact
                      return (
                        <GameApprovalCard
                          key={artifact.artifact_id}
                          artifact={approval}
                          onDecision={
                            onApprovalDecision
                              ? (approved, reason) => onApprovalDecision(approval, approved, reason)
                              : undefined
                          }
                        />
                      )
                    }
                    return (
                      <GameArtifactCard
                        key={artifact.artifact_id}
                        artifact={artifact}
                        variant="inline"
                        onClick={() => onArtifactClick?.(artifact)}
                        onAction={(action) => onArtifactAction?.(action, artifact)}
                        ecosystemSlug={ecosystemSlug}
                      />
                    )
                  })}
                </Box>
              )}

              {/* Tool executing indicator when we have content */}
              {isToolExecuting && displayText && (
                <ToolExecutingIndicator>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                    <ToolDot $delay={0} />
                    <ToolDot $delay={0.16} />
                    <ToolDot $delay={0.32} />
                  </Box>
                  <Typography
                    variant="caption"
                    sx={{
                      color: 'var(--game-text-secondary, #a0aec0)',
                      fontFamily: 'var(--game-font-body)',
                    }}
                  >
                    {isToolExecuting.message || `Executing ${isToolExecuting.tool_name}...`}
                  </Typography>
                </ToolExecutingIndicator>
              )}
            </>
          )}
        </MessagePaper>

        {/* RLHF Feedback buttons for agent messages */}
        {canShowFeedback && (
          <GameMessageFeedback
            messageId={message.id as number}
            onFeedbackChange={onFeedbackChange}
          />
        )}
      </BubbleContent>
    </BubbleContainer>
  )
}

export default GameMessageBubble
