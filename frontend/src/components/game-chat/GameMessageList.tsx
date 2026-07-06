import React, {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState
} from 'react'
import ScrollDownIcon from '@mui/icons-material/KeyboardArrowDown'
import {
  Box,
  IconButton,
  Typography,
  styled
} from '@mui/material'
import { AnimatePresence, motion } from 'framer-motion'
import type { ContextualArtifact } from '../../types/artifacts'
import type { Message } from '../../types/chat'
import { GameMessageBubble, type GameMessageBubbleProps } from './GameMessageBubble'
import { GameTooltip } from '../game'
/**
 * GameMessageList Component
 *
 * Scrollable message container with game theme styling and smart auto-scroll.
 * Handles scroll behavior to avoid interrupting user reading.
 */

// =============================================================================
// TYPES
// =============================================================================

export interface GameMessageListProps {
  /** Messages to display */
  messages: Message[]
  /** Agent name for display */
  agentName?: string
  /** Agent avatar URL */
  agentAvatarUrl?: string
  /** User display name override */
  userDisplayName?: string
  /** Whether to show tool usage indicators */
  showToolUsage?: boolean
  /** Callback when tool usage is clicked */
  onToolUsageClick?: (toolDetails: any[]) => void
  /** Callback when reasoning is clicked */
  onReasoningClick?: (reasoning: string) => void
  /** Whether the last message is streaming */
  isStreaming?: boolean
  /** Custom typing indicator component */
  typingIndicator?: React.ReactNode
  /** Whether user is a superadmin */
  isSuperadmin?: boolean
  /** Empty state content */
  emptyState?: React.ReactNode
  /** Custom header content */
  header?: React.ReactNode
  /** Additional props to pass to each message bubble */
  messageBubbleProps?: Partial<GameMessageBubbleProps>
  /** Whether to show inline artifacts in messages */
  showInlineArtifacts?: boolean
  /** Called when an artifact is clicked */
  onArtifactClick?: (artifact: ContextualArtifact) => void
  /** Called when an artifact action is triggered */
  onArtifactAction?: (action: any, artifact: ContextualArtifact) => void
  /** Called when an approval-request artifact is decided */
  onApprovalDecision?: GameMessageBubbleProps['onApprovalDecision']
  /** Ecosystem slug for navigation */
  ecosystemSlug?: string
  /** Called when user wants to retry the last message */
  onRetry?: () => void
  /** Called when user wants to cancel streaming */
  onCancel?: () => void
  /** Called to regenerate the last completed assistant response */
  onRegenerate?: () => void
  /** Called when the user saves an inline edit of a message (id + new text) */
  onEditMessage?: (messageId: number | string, newText: string) => void
}

export interface GameMessageListRef {
  /** Scroll to the bottom of the list */
  scrollToBottom: (behavior?: ScrollBehavior) => void
  /** Check if user is near the bottom */
  isNearBottom: () => boolean
  /** Enable auto-scroll */
  enableAutoScroll: () => void
  /** Disable auto-scroll */
  disableAutoScroll: () => void
}

// =============================================================================
// STYLED COMPONENTS
// =============================================================================

const ListContainer = styled(Box)({
  flex: 1,
  minHeight: 0,
  position: 'relative',
  display: 'flex',
  flexDirection: 'column',
})

const ScrollContainer = styled(Box)({
  flex: 1,
  minHeight: 0,
  overflow: 'auto',
  padding: '16px',
  // Custom scrollbar styling
  '&::-webkit-scrollbar': {
    width: '8px',
  },
  '&::-webkit-scrollbar-track': {
    background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.5))',
    borderRadius: '4px',
  },
  '&::-webkit-scrollbar-thumb': {
    background: 'var(--game-border-medium, rgba(0, 240, 255, 0.3))',
    borderRadius: '4px',
    '&:hover': {
      background: 'var(--game-primary, #00f0ff)',
    },
  },
  // Firefox scrollbar
  scrollbarWidth: 'thin',
  scrollbarColor: 'var(--game-border-medium, rgba(0, 240, 255, 0.3)) var(--game-surface-dark, rgba(10, 25, 41, 0.5))',
})

const MessagesWrapper = styled(motion.div)({
  display: 'flex',
  flexDirection: 'column',
  minHeight: '100%',
})

const EmptyStateContainer = styled(Box)({
  flex: 1,
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '32px',
  textAlign: 'center',
})

const EmptyStateText = styled(Typography)({
  color: 'var(--game-text-muted, #64748b)',
  fontFamily: 'var(--game-font-body)',
  fontSize: '0.95rem',
  lineHeight: 1.6,
})

const ScrollToBottomButton = styled(motion.button)({
  position: 'absolute',
  bottom: '16px',
  right: '24px',
  width: '40px',
  height: '40px',
  borderRadius: '50%',
  border: '1px solid var(--game-primary, #00f0ff)',
  background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
  color: 'var(--game-primary, #00f0ff)',
  cursor: 'pointer',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  boxShadow: '0 0 20px var(--game-primary-glow, rgba(0, 240, 255, 0.3))',
  transition: 'all 0.2s ease',
  zIndex: 10,
  '&:hover': {
    background: 'var(--game-primary, #00f0ff)',
    color: 'var(--game-surface-dark, #0a1929)',
    transform: 'scale(1.1)',
  },
  '&:focus': {
    outline: 'none',
    boxShadow: '0 0 0 2px var(--game-primary, #00f0ff), 0 0 20px var(--game-primary-glow, rgba(0, 240, 255, 0.3))',
  },
})

const NewMessagesBadge = styled(motion.span)({
  position: 'absolute',
  top: '-8px',
  right: '-8px',
  minWidth: '20px',
  height: '20px',
  borderRadius: '10px',
  background: 'var(--game-warning, #ffc107)',
  color: 'var(--game-surface-dark, #0a1929)',
  fontSize: '0.7rem',
  fontWeight: 700,
  fontFamily: 'var(--game-font-body)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  padding: '0 6px',
})

// =============================================================================
// COMPONENT
// =============================================================================

export const GameMessageList = forwardRef<GameMessageListRef, GameMessageListProps>(function GameMessageList(
  {
    messages,
    agentName,
    agentAvatarUrl,
    userDisplayName,
    showToolUsage = true,
    onToolUsageClick,
    onReasoningClick,
    isStreaming = false,
    typingIndicator,
    isSuperadmin = false,
    emptyState,
    header,
    messageBubbleProps,
    showInlineArtifacts = false,
    onArtifactClick,
    onArtifactAction,
    onApprovalDecision,
    ecosystemSlug,
    onRetry,
    onCancel,
    onRegenerate,
    onEditMessage,
  },
  ref
) {
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  const messagesEndRef = useRef<HTMLDivElement>(null)
  const autoScrollEnabledRef = useRef(true)
  const prevMessagesLengthRef = useRef(0)
  const pendingAutoScrollRef = useRef<number | null>(null)

  const [showScrollButton, setShowScrollButton] = useState(false)
  const [newMessageCount, setNewMessageCount] = useState(0)
  const [highlightedMessageId, setHighlightedMessageId] = useState<number | string | null>(null)
  const highlightTimeoutRef = useRef<number | null>(null)

  // Check if near bottom
  const isNearBottom = useCallback(() => {
    const container = scrollContainerRef.current
    if (!container) return true
    const threshold = 150
    return container.scrollHeight - container.scrollTop - container.clientHeight < threshold
  }, [])

  // Scroll to bottom
  const scrollToBottom = useCallback((behavior: ScrollBehavior = 'auto') => {
    const container = scrollContainerRef.current
    if (!container) return
    container.scrollTo({ top: container.scrollHeight, behavior })
  }, [])

  // Cancel pending auto-scroll
  const cancelPendingAutoScroll = useCallback(() => {
    if (pendingAutoScrollRef.current != null) {
      window.clearTimeout(pendingAutoScrollRef.current)
      pendingAutoScrollRef.current = null
    }
  }, [])

  // Schedule auto-scroll
  const scheduleAutoScrollToBottom = useCallback(
    (behavior: ScrollBehavior = 'auto') => {
      cancelPendingAutoScroll()
      pendingAutoScrollRef.current = window.setTimeout(() => {
        pendingAutoScrollRef.current = null
        if (!autoScrollEnabledRef.current) return
        scrollToBottom(behavior)
        setNewMessageCount(0)
      }, 0)
    },
    [cancelPendingAutoScroll, scrollToBottom]
  )

  // Enable auto-scroll
  const enableAutoScroll = useCallback(() => {
    autoScrollEnabledRef.current = true
    setNewMessageCount(0)
  }, [])

  // Disable auto-scroll
  const disableAutoScroll = useCallback(() => {
    autoScrollEnabledRef.current = false
    cancelPendingAutoScroll()
  }, [cancelPendingAutoScroll])

  // Expose methods via ref
  useImperativeHandle(
    ref,
    () => ({
      scrollToBottom,
      isNearBottom,
      enableAutoScroll,
      disableAutoScroll,
    }),
    [scrollToBottom, isNearBottom, enableAutoScroll, disableAutoScroll]
  )

  // Handle scroll events to disable auto-scroll when user scrolls up
  useEffect(() => {
    const container = scrollContainerRef.current
    if (!container) return

    const handleWheel = (ev: WheelEvent) => {
      if (ev.deltaY < 0) {
        autoScrollEnabledRef.current = false
        cancelPendingAutoScroll()
      }
    }

    const handleTouchStart = () => {
      autoScrollEnabledRef.current = false
      cancelPendingAutoScroll()
    }

    const handleScroll = () => {
      const nearBottom = isNearBottom()
      setShowScrollButton(!nearBottom)

      if (!nearBottom) {
        autoScrollEnabledRef.current = false
      } else {
        autoScrollEnabledRef.current = true
        setNewMessageCount(0)
      }
    }

    container.addEventListener('wheel', handleWheel, { passive: true })
    container.addEventListener('touchstart', handleTouchStart, { passive: true })
    container.addEventListener('scroll', handleScroll, { passive: true })

    // Initialize
    handleScroll()

    return () => {
      container.removeEventListener('wheel', handleWheel)
      container.removeEventListener('touchstart', handleTouchStart)
      container.removeEventListener('scroll', handleScroll)
    }
  }, [isNearBottom, cancelPendingAutoScroll])

  // Auto-scroll when new messages arrive
  useEffect(() => {
    const currentLength = messages.length
    const prevLength = prevMessagesLengthRef.current

    // If the page arrived with a #m-<id> deep link, the first render of the
    // message list would otherwise trigger a scroll-to-bottom that we'd then
    // have to undo. Skip the initial auto-scroll in that case so the deep-link
    // effect below owns scroll position from the start.
    const hasHashDeepLink =
      prevLength === 0 &&
      typeof window !== 'undefined' &&
      window.location.hash.startsWith('#m-')

    if (hasHashDeepLink) {
      autoScrollEnabledRef.current = false
    } else if (currentLength > prevLength && currentLength > 0) {
      if (autoScrollEnabledRef.current) {
        scheduleAutoScrollToBottom('auto')
      } else {
        // User has scrolled away - increment new message count
        setNewMessageCount((prev) => prev + (currentLength - prevLength))
      }
    }

    prevMessagesLengthRef.current = currentLength
  }, [messages, scheduleAutoScrollToBottom])

  // Deep-link: scroll to and highlight a message referenced by #m-<id>.
  // Runs when messages finish loading and when the hash changes (so in-page
  // hash updates from the copy-link button also work). Disables auto-scroll
  // so the new-message effect above doesn't fight us and yank to bottom.
  useEffect(() => {
    if (messages.length === 0) return

    const scrollToHashTarget = () => {
      // Re-read the ref each call — the ScrollContainer is conditionally
      // rendered in the empty-state branch vs populated branch, so the ref
      // target changes when the first batch of messages arrives.
      const container = scrollContainerRef.current
      if (!container) return false
      const hash = typeof window !== 'undefined' ? window.location.hash : ''
      if (!hash || !hash.startsWith('#m-')) return false
      const targetId = hash.slice(1)
      // Search the whole document — bubble ids are globally unique and the
      // container's descendant tree may not yet include the target if
      // framer-motion hasn't finalized its render.
      const el = document.getElementById(targetId)
      if (!el) return false

      // Stop auto-scroll-to-bottom from overriding us (defensive — the auto-scroll
      // effect already skips initial scroll-to-bottom when a #m- hash is present).
      autoScrollEnabledRef.current = false
      cancelPendingAutoScroll()

      // `scrollIntoView({behavior: 'smooth'})` is unreliable on overflow:auto
      // containers inside flex layouts (silently no-ops in some Chrome/MUI
      // combinations). Compute the exact scrollTop and set it on the known
      // scroll container. 16px gutter mirrors the bubble's scrollMarginTop.
      const containerRect = container.getBoundingClientRect()
      const elRect = el.getBoundingClientRect()
      const targetOffset = elRect.top - containerRect.top + container.scrollTop
      container.scrollTop = Math.max(0, targetOffset - 16)
      // Numeric message IDs are the common case; fall back to string.
      const asNum = Number(targetId.slice(2))
      setHighlightedMessageId(Number.isFinite(asNum) ? asNum : targetId.slice(2))
      if (highlightTimeoutRef.current != null) {
        window.clearTimeout(highlightTimeoutRef.current)
      }
      highlightTimeoutRef.current = window.setTimeout(() => {
        setHighlightedMessageId(null)
        highlightTimeoutRef.current = null
      }, 3200)
      return true
    }

    // Poll until we successfully scroll (handles the race where framer-motion
    // stagger animation is still painting and target rect isn't final yet) or
    // we've tried long enough. rAF + timeout combo handles both the "DOM not
    // committed yet" case and the "content still animating in" case.
    let attempts = 0
    let scheduledTimeout: number | null = null
    const tryScroll = () => {
      scheduledTimeout = null
      if (scrollToHashTarget()) return
      if (++attempts >= 8) return
      scheduledTimeout = window.setTimeout(tryScroll, 100)
    }
    // Kick off on the next tick so the commit has fully flushed.
    scheduledTimeout = window.setTimeout(tryScroll, 0)

    const onHashChange = () => {
      scrollToHashTarget()
    }
    window.addEventListener('hashchange', onHashChange)

    return () => {
      if (scheduledTimeout) window.clearTimeout(scheduledTimeout)
      window.removeEventListener('hashchange', onHashChange)
    }
  }, [messages, cancelPendingAutoScroll])

  // Handle scroll to bottom button click
  const handleScrollToBottomClick = () => {
    enableAutoScroll()
    scrollToBottom('smooth')
  }

  // Render empty state
  if (messages.length === 0) {
    return (
      <ListContainer>
        {header}
        <ScrollContainer ref={scrollContainerRef}>
          <EmptyStateContainer>
            {emptyState || (
              <EmptyStateText>
                No messages yet. Start a conversation!
              </EmptyStateText>
            )}
          </EmptyStateContainer>
        </ScrollContainer>
      </ListContainer>
    )
  }

  return (
    <ListContainer>
      {header}
      <ScrollContainer ref={scrollContainerRef}>
        <MessagesWrapper
          initial="hidden"
          animate="visible"
          variants={{
            visible: {
              transition: {
                staggerChildren: 0.03,
                delayChildren: 0.05,
              },
            },
          }}
        >
          {messages.map((message, index) => {
            const isLastMessage = index === messages.length - 1
            const isStreamingMessage = isLastMessage && isStreaming && message.sender !== 'user'
            // Show retry/cancel for placeholder/streaming messages AND inline
            // error bubbles (so users can retry a failed turn from the spot
            // where the response would have been, without a separate banner).
            const showRetryCancel = isLastMessage && message.sender === 'agent' &&
              (message.metadata?.placeholder || message.metadata?.streaming || message.metadata?.error)

            // A user-stopped partial keeps its streamed text and offers Retry
            // (resend), but NOT Cancel — there's nothing in flight to cancel.
            const isStopped =
              isLastMessage && message.sender === 'agent' && !!message.metadata?.stopped

            // Regenerate shows on the last COMPLETED assistant message — never
            // while streaming or on a placeholder/error/stopped bubble (those use
            // the retry affordance above). Reuses the same resend logic.
            const canRegenerate =
              isLastMessage &&
              !isStreaming &&
              message.sender === 'agent' &&
              message.id != null &&
              !message.metadata?.placeholder &&
              !message.metadata?.streaming &&
              !message.metadata?.error &&
              !message.metadata?.stopped

            const isHighlighted =
              highlightedMessageId != null && message.id === highlightedMessageId
            return (
              <GameMessageBubble
                key={message.id || `msg-${index}-${message.timestamp}`}
                message={message}
                index={index}
                highlighted={isHighlighted}
                agentName={agentName}
                agentAvatarUrl={agentAvatarUrl}
                userDisplayName={userDisplayName}
                showToolUsage={showToolUsage}
                onToolUsageClick={onToolUsageClick}
                onReasoningClick={onReasoningClick}
                isStreaming={isStreamingMessage}
                typingIndicator={typingIndicator}
                isSuperadmin={isSuperadmin}
                showInlineArtifacts={showInlineArtifacts}
                onArtifactClick={onArtifactClick}
                onArtifactAction={onArtifactAction}
                onApprovalDecision={onApprovalDecision}
                ecosystemSlug={ecosystemSlug}
                onRetry={showRetryCancel || isStopped ? onRetry : undefined}
                onCancel={showRetryCancel ? onCancel : undefined}
                onRegenerate={canRegenerate ? onRegenerate : undefined}
                onEdit={
                  onEditMessage && message.sender === 'user' && message.id != null
                    ? (newText) => onEditMessage(message.id!, newText)
                    : undefined
                }
                {...messageBubbleProps}
              />
            )
          })}
          <div ref={messagesEndRef} />
        </MessagesWrapper>
      </ScrollContainer>

      {/* Scroll to bottom button */}
      <AnimatePresence>
        {showScrollButton && (
          <ScrollToBottomButton
            onClick={handleScrollToBottomClick}
            initial={{ opacity: 0, scale: 0.8, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.8, y: 20 }}
            transition={{ duration: 0.2 }}
            aria-label="Scroll to bottom"
          >
            <ScrollDownIcon />
            {newMessageCount > 0 && (
              <NewMessagesBadge
                initial={{ scale: 0 }}
                animate={{ scale: 1 }}
                transition={{ type: 'spring', stiffness: 500, damping: 25 }}
              >
                {newMessageCount > 99 ? '99+' : newMessageCount}
              </NewMessagesBadge>
            )}
          </ScrollToBottomButton>
        )}
      </AnimatePresence>
    </ListContainer>
  )
})

export default GameMessageList
