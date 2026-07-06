import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState
} from 'react'
import { useMutation } from '@tanstack/react-query'
import {
  createPublicConversation,
  createTenantConversation,
  getConversationDetails,
  getPublicConversationDetails,
  sendConversationMessageStream,
  sendPublicConversationMessageStream,
  truncateConversationFromMessage
} from '../../api'
import { useChatSessionHUD } from '../../hooks/useChatSessionHUD'
import type { ChatSessionHUD } from '../../types/chatSessionHud'
import { conversationStatsFromHUD } from '../../types/chatSessionHud'
import type { MessageAttachment } from '../../hooks/useGameChatAttachments'
import type { ConversationAuditStatus, Message } from '../../types/chat'
import type { SessionEndReason, SessionStatus } from '../../types/streaming'
import { classifyChatError, getChatErrorMessage, getFullErrorInfo } from '../../utils/chatErrorMessages'
import { logger } from '../../utils/logger'
import { SessionEndedEvent, useStreamingChatHandler } from '../StreamingChatHandler'
import type { AgentInfo } from './GameAgentHeader'
import type { CuratorArtifact } from '../../types/mcp'
import type { ToolUsageDetail } from './GameToolExecutionCard'

const log = logger.scope('useGameChat')
const wsLog = logger.scope('ConversationWS')
/**
 * useGameChat Hook
 *
 * State management hook for the game-themed chat system.
 * Handles conversation lifecycle, message state, streaming, and error handling.
 */



// =============================================================================
// TYPES
// =============================================================================

export interface ConversationStats {
  current_tokens?: number
  model_context_limit?: number
  tools_count?: number
  file_count?: number
  context_usage_percentage?: number
}
export interface GameChatConfig {
  /** Agent ID to chat with */
  agentId: number
  /** Agent information for display */
  agent: AgentInfo
  /** Ecosystem ID for API calls */
  ecosystemId?: number
  /** Whether to use public (unauthenticated) endpoints */
  usePublicEndpoint?: boolean
  /** User display name override */
  userDisplayName?: string
  /** Initial conversation ID (for resuming) */
  initialConversationId?: number
  /** Called when conversation ID changes */
  onConversationIdChange?: (id: number | null) => void
  /** Called when a message is ready for analysis (e.g., podcast mode) */
  onMessageForAnalysis?: (content: string, sender: 'user' | 'agent') => void
}

export interface UseGameChatReturn {
  // State
  messages: Message[]
  isLoading: boolean
  isStreaming: boolean
  /** Transient inline artifact (e.g. LLM queue status) shown during the wait. */
  transientArtifact: any | null
  isSummarizing: boolean
  auditStatus: ConversationAuditStatus | null
  error: string | null
  conversationId: number | null
  /** URL-safe slug, set whenever a conversation is created or loaded. */
  conversationSlug: string | null
  conversationStats: ConversationStats | null
  sessionHud: ChatSessionHUD | null
  sessionHudLoading: boolean
  refetchSessionHud: () => Promise<void>

  // Session lifecycle state
  sessionStatus: SessionStatus
  sessionEndReason: SessionEndReason | undefined
  sessionEndMessage: string | undefined

  // Actions
  sendMessage: (
    content: string,
    attachments?: MessageAttachment[],
    extras?: {
      commands?: import('../../api/chatCommands').MessageCommandRef[]
      effort?: import('../../utils/effort').EffortLevel
    },
  ) => Promise<void>
  clearError: () => void
  resetConversation: () => void
  loadConversation: (conversationId: number) => Promise<void>
  /** Add a message from voice input (transcript or agent response) */
  addVoiceMessage: (content: string, sender: 'user' | 'agent') => void
  /** Retry the last user message (useful when agent response gets stuck) */
  retryLastMessage: () => Promise<void>
  /** Edit a user message and resend it (drops that message + everything after, then resubmits the new text) */
  editAndResend: (messageId: number | string, newText: string) => Promise<void>
  /** Cancel current streaming and remove placeholder */
  cancelStreaming: () => void

  // Tool usage dialog state
  toolUsageDetails: ToolUsageDetail[] | null
  setToolUsageDetails: (details: ToolUsageDetail[] | null) => void

  // Reasoning dialog state
  reasoningContent: string | null
  setReasoningContent: (content: string | null) => void

  // Curator artifacts
  curatorArtifacts: CuratorArtifact[]
  addCuratorArtifact: (artifact: CuratorArtifact) => void
  removeCuratorArtifact: (artifactId: string) => void
  clearCuratorArtifacts: () => void
}

// =============================================================================
// HOOK
// =============================================================================

export function useGameChat({
  agentId,
  agent,
  ecosystemId,
  usePublicEndpoint = false,
  userDisplayName,
  initialConversationId,
  onConversationIdChange,
  onMessageForAnalysis,
}: GameChatConfig): UseGameChatReturn {
  // Message state
  const [messages, setMessages] = useState<Message[]>([])
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [conversationId, setConversationId] = useState<number | null>(initialConversationId || null)
  const [conversationSlug, setConversationSlug] = useState<string | null>(null)
  const {
    hud: sessionHud,
    isLoading: sessionHudLoading,
    refetch: refetchSessionHud,
    invalidateOnSend: invalidateSessionHudOnSend,
  } = useChatSessionHUD({
    conversationId,
    ecosystemId,
    usePublicEndpoint,
  })
  const conversationStats = useMemo(
    () => conversationStatsFromHUD(sessionHud),
    [sessionHud],
  )
  const [isSummarizing, setIsSummarizing] = useState(false)
  const [auditStatus, setAuditStatus] = useState<ConversationAuditStatus | null>(
    usePublicEndpoint
      ? {
          enabled: true,
          status: 'active',
          resource_refs: {
            auditor: { id: 'auditor', slug: 'auditor', urlPath: '/discover/agent/auditor', profile_url: '/discover/agent/auditor', displayName: 'Auditor' },
            guard: { id: 'guard', slug: 'guard', urlPath: '/discover/agent/guard', profile_url: '/discover/agent/guard', displayName: 'Guard' },
          },
        }
      : null
  )

  // Session lifecycle state
  const [sessionStatus, setSessionStatus] = useState<SessionStatus>('active')
  const [sessionEndReason, setSessionEndReason] = useState<SessionEndReason | undefined>(undefined)
  const [sessionEndMessage, setSessionEndMessage] = useState<string | undefined>(undefined)

  // Dialog state
  const [toolUsageDetails, setToolUsageDetails] = useState<ToolUsageDetail[] | null>(null)
  const [reasoningContent, setReasoningContent] = useState<string | null>(null)

  // Curator artifacts state
  const [curatorArtifacts, setCuratorArtifacts] = useState<CuratorArtifact[]>([])

  // Tool usage state for streaming handler
  const [currentToolUsage, setCurrentToolUsage] = useState<any>(null)

  // Refs
  const conversationIdRef = useRef<number | null>(conversationId)
  const activeStreamAbortRef = useRef<AbortController | null>(null)

  // Keep ref in sync
  useEffect(() => {
    conversationIdRef.current = conversationId
  }, [conversationId])

  // Streaming handler
  const {
    streamingMessage,
    isStreaming,
    transientArtifact,
    handleStreamingResponse,
    startStreaming,
    stopStreaming,
  } = useStreamingChatHandler({
    onMessageComplete: (message: Message) => {
      // Replace the streaming/placeholder message with the completed message
      setMessages(prev => {
        if (prev.length > 0) {
          const lastMessage = prev[prev.length - 1]
          // Check for either placeholder OR streaming flag - streaming updates clear placeholder
          // but set streaming: true, so we need to check both to avoid duplicates
          if (lastMessage.sender === 'agent' &&
              (lastMessage.metadata?.placeholder || lastMessage.metadata?.streaming)) {
            return [...prev.slice(0, -1), message]
          }
        }
        return [...prev, message]
      })

      setIsLoading(false)

      // Notify parent for analysis
      if (message.text && message.text.trim()) {
        onMessageForAnalysis?.(message.text, 'agent')
      }

      // Reload HUD after agent turn completes
      if (conversationIdRef.current) {
        void refetchSessionHud()
      }
    },
    onStreamingUpdate: (content: string) => {
      // Update the placeholder message with streaming content
      setMessages(prev => {
        if (prev.length === 0) return prev

        const lastMessage = prev[prev.length - 1]
        if (lastMessage.sender === 'agent') {
          const hasContent = content.trim().length > 0
          return [
            ...prev.slice(0, -1),
            {
              ...lastMessage,
              text: content,
              metadata: {
                ...lastMessage.metadata,
                placeholder: !hasContent,
                streaming: true,
              },
            },
          ]
        }
        return prev
      })
    },
    onError: (errorMessage: string) => {
      // Empty strings classify as `unknown` -> generic "Something went wrong" even when
      // the model already returned text (silent tail frame / parsing glitch). Prefer an explicit message.
      const normalizedError =
        (errorMessage && String(errorMessage).trim()) ||
        "Stream ended unexpectedly (no error details from server)."

      // Keep the detached error state around so retry/reset actions stay
      // connected to real state, but we also emit an inline agent-shaped
      // error bubble below. The container hides the top banner when an
      // inline error bubble is present, so the user sees ONE error in the
      // natural position where the agent's reply would have been.
      setError(normalizedError)
      setIsLoading(false)

      if (
        normalizedError.toLowerCase().includes('rate limit') ||
        normalizedError.includes('429')
      ) {
        void refetchSessionHud()
      }

      const isAuthenticatedSurface = !usePublicEndpoint
      const classified = classifyChatError(normalizedError)
      const inlineText =
        getChatErrorMessage(normalizedError, {
          isAuthenticated: isAuthenticatedSurface,
        }) || 'Something went wrong. Please try again.'
      const fullInfo = getFullErrorInfo(normalizedError, {
        isAuthenticated: isAuthenticatedSurface,
      })

      setMessages(prev => {
        if (prev.length === 0) return prev
        const lastMessage = prev[prev.length - 1]
        const wasPlaceholder = lastMessage.sender === 'agent' &&
          (lastMessage.metadata?.placeholder || lastMessage.metadata?.streaming)
        // A previous onError on the same turn already converted the
        // placeholder into an error bubble. A second onError (e.g. the
        // server emits a wall-clock timeout AND a stream-close-error for
        // the same turn) must REPLACE that bubble, not append a sibling.
        // Observed during the 2026-06-03 chat tour as a triple-stack
        // ("took too long" + "Something went wrong" + a server-side
        // failure ref) on Sōseki of the Threshold's turn.
        const wasExistingErrorBubble = lastMessage.sender === 'agent' &&
          lastMessage.metadata?.error === true &&
          lastMessage.metadata?.source === 'streaming_error'

        // Preserve any partial text the agent already streamed so the
        // user can see how far the response got before the failure.
        // For the existing-error-bubble path, the partial was already
        // baked into its text — strip the error suffix back out so the
        // new render doesn't double-suffix.
        const existingPartial = (() => {
          if (!wasExistingErrorBubble) return ''
          if (typeof lastMessage.text !== 'string') return ''
          if (!lastMessage.metadata?.had_partial) return ''
          // The error bubble's text format is `<partial>\n\n— <inlineText>`.
          const sep = '\n\n— '
          const idx = lastMessage.text.lastIndexOf(sep)
          return idx >= 0 ? lastMessage.text.slice(0, idx) : ''
        })()
        const preservedPartial = existingPartial ||
          (wasPlaceholder && typeof lastMessage.text === 'string' && lastMessage.text.trim()
            ? lastMessage.text
            : '')

        const errorBubble: Message = {
          sender: 'agent',
          text: preservedPartial
            ? `${preservedPartial}\n\n— ${inlineText}`
            : inlineText,
          timestamp: new Date(),
          content_type: 'text',
          metadata: {
            error: true,
            source: 'streaming_error',
            // Authenticated surfaces get richer detail for support / debugging.
            error_detail: isAuthenticatedSurface
              ? fullInfo.technicalDetails || classified.technicalDetails || null
              : null,
            had_partial: !!preservedPartial,
          },
        }

        return wasPlaceholder || wasExistingErrorBubble
          ? [...prev.slice(0, -1), errorBubble]
          : [...prev, errorBubble]
      })
    },
    onSessionEnded: (event: SessionEndedEvent) => {
      // Update session state when session ends during streaming
      setSessionStatus(
        event.reason === 'resolved' ? 'completed' :
        event.reason === 'transferred' ? 'transferred' :
        event.reason === 'timeout' ? 'expired' : 'terminated'
      )
      setSessionEndReason(event.reason)
      setSessionEndMessage(event.message)
      setIsLoading(false)
      // Remove the placeholder/streaming message on session end if incomplete
      if (event.reason !== 'resolved') {
        setMessages(prev => {
          if (prev.length === 0) return prev
          const lastMessage = prev[prev.length - 1]
          if (lastMessage.sender === 'agent' &&
              (lastMessage.metadata?.placeholder || lastMessage.metadata?.streaming) &&
              !lastMessage.text?.trim()) {
            return prev.slice(0, -1)
          }
          return prev
        })
      }
    },
    effectiveChatMode: 'agent',
    setToolUsage: setCurrentToolUsage,
  })

  // Create conversation mutation
  const createConversation = useMutation({
    mutationFn: async () => {
      if (usePublicEndpoint) {
        const response = await createPublicConversation(agentId, {
          source: 'game_chat',
          source_url: window.location.pathname,
          source_component: 'GameChatContainer',
          modality: 'text',
          surface: 'game_chat_container',
          audience: 'public',
          transport: 'http+sse',
        })
        return response.data
      } else {
        const response = await createTenantConversation({
          agent_id: agentId,
          ecosystem_id: ecosystemId,
          context: {
            source: 'chat_page',
            source_url: window.location.pathname,
            source_component: 'GameChatContainer',
            modality: 'text',
            surface: 'game_chat_container',
            audience: 'authenticated',
            transport: 'http+sse',
          },
        })
        return response.data
      }
    },
    onSuccess: (data) => {
      const newConversationId = data.conversation_id || data.id
      setConversationId(newConversationId)
      // The DTO carries `slug` (URL-safe id); the slash-command catalog
      // endpoint resolves by slug, not by integer id.
      const newSlug = (data as any).slug ?? (data as any).conversation_slug ?? null
      if (newSlug) setConversationSlug(newSlug)
      if (usePublicEndpoint) {
        setAuditStatus((prev) => prev ?? {
          enabled: true,
          status: 'active',
          resource_refs: {
            auditor: { id: 'auditor', slug: 'auditor', urlPath: '/discover/agent/auditor', profile_url: '/discover/agent/auditor', displayName: 'Auditor' },
            guard: { id: 'guard', slug: 'guard', urlPath: '/discover/agent/guard', profile_url: '/discover/agent/guard', displayName: 'Guard' },
          },
        })
      }
      onConversationIdChange?.(newConversationId)
    },
    onError: (err: any) => {
      const detail = err.response?.data?.detail || 'Failed to start conversation'
      if (detail.includes('rate limit') || err.response?.status === 429) {
        setError('Rate limit reached. Please try again later.')
        void refetchSessionHud()
      } else {
        setError(detail)
      }
    },
  })

  // Eager-create the conversation on mount when an agent is known but no
  // conversation exists yet — so the slash-command catalog (which is
  // conversation-scoped) can populate before the user's first message.
  //
  // This is the v2 of #505 (which was reverted in #507 due to a runaway
  // loop). The loop was rooted in #508's slug-vs-id 404 cascade, not in
  // the eager fire itself, but as belt-and-suspenders we add a *one-shot
  // ref* that ensures this effect physically cannot fire twice per hook
  // instance — even if downstream code resets state somehow. The ref is
  // reset in resetConversation() so "New Chat" still eagerly creates a
  // fresh conversation.
  const eagerCreateAttemptedRef = useRef(false)
  useEffect(() => {
    if (eagerCreateAttemptedRef.current) return
    if (initialConversationId) return
    if (conversationId !== null) return
    if (!agentId) return
    if (!createConversation.isIdle) return
    eagerCreateAttemptedRef.current = true
    createConversation.mutate()
  }, [agentId, conversationId, initialConversationId, createConversation.isIdle, createConversation.mutate])

  // Load conversation stats via session HUD hook (refetch on conversationId change)

  // Subscribe to the bug-report opening-stream SSE and append the streamed
  // assistant message to the transcript. Mirrors the shape the executor
  // emits so the existing UI can render it without a parallel code path.
  const subscribeToOpeningStream = useCallback(
    async (convId: number): Promise<void> => {
      const url = `/api/public/conversations/${convId}/opening-stream`
      const response = await fetch(url, { credentials: 'include' })
      if (!response.ok || !response.body) {
        throw new Error(`opening-stream failed: ${response.status}`)
      }

      // Add a placeholder assistant message and stream into it.
      setMessages((prev) => [
        ...prev,
        ({
          sender: 'agent',
          text: '',
          timestamp: new Date().toISOString(),
          content_type: 'text',
          metadata: { bug_report_opening: true, streaming: true },
        } as unknown) as Message,
      ])

      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      const appendToPlaceholder = (delta: string) => {
        setMessages((prev) => {
          if (prev.length === 0) return prev
          const next = [...prev]
          const last = { ...next[next.length - 1] }
          last.text = (last.text || '') + delta
          next[next.length - 1] = last
          return next
        })
      }

      try {
        while (true) {
          const { value, done } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const parts = buffer.split('\n\n')
          buffer = parts.pop() || ''
          for (const part of parts) {
            const line = part.trim()
            if (!line.startsWith('data:')) continue
            const payload = line.slice(5).trim()
            if (!payload) continue
            try {
              const evt = JSON.parse(payload)
              if (typeof evt?.delta === 'string') {
                appendToPlaceholder(evt.delta)
              } else if (typeof evt?.content === 'string' && evt.type === 'content') {
                appendToPlaceholder(evt.content)
              } else if (evt?.type === 'opening_already_complete') {
                setMessages((prev) => prev.slice(0, -1)) // remove placeholder
              } else if (evt?.type === 'error') {
                setError(evt.error || 'Opening failed')
              }
            } catch {
              // skip malformed chunk
            }
          }
        }
      } finally {
        setMessages((prev) => {
          if (prev.length === 0) return prev
          const next = [...prev]
          const last = { ...next[next.length - 1] }
          if (last.metadata) {
            last.metadata = { ...last.metadata, streaming: false }
          }
          next[next.length - 1] = last
          return next
        })
      }
    },
    []
  )

  // Load existing conversation
  const loadConversation = useCallback(async (convId: number) => {
    try {
      setIsLoading(true)
      setError(null)

      const conversationData: any = usePublicEndpoint
        ? await getPublicConversationDetails(convId)
        : await getConversationDetails(convId as any, { ecosystemId })
      const loadedSlug = conversationData?.slug ?? conversationData?.conversation_slug ?? null
      if (loadedSlug) setConversationSlug(loadedSlug)
      setAuditStatus(
        conversationData?.conversation_metadata?.audit ||
          (usePublicEndpoint
            ? {
                enabled: true,
                status: 'active',
                resource_refs: {
                  auditor: { id: 'auditor', slug: 'auditor', urlPath: '/discover/agent/auditor', profile_url: '/discover/agent/auditor', displayName: 'Auditor' },
                  guard: { id: 'guard', slug: 'guard', urlPath: '/discover/agent/guard', profile_url: '/discover/agent/guard', displayName: 'Guard' },
                },
              }
            : null)
      )

      // Load session status from conversation data
      if (conversationData.session_status) {
        setSessionStatus(conversationData.session_status as SessionStatus)
        setSessionEndReason(conversationData.ended_reason as SessionEndReason | undefined)
        setSessionEndMessage(conversationData.end_summary)
      } else {
        // Default to active if no session_status field
        setSessionStatus('active')
        setSessionEndReason(undefined)
        setSessionEndMessage(undefined)
      }

      if (conversationData.messages && conversationData.messages.length > 0) {
        const allMessages = conversationData.messages

        // Pre-hydrate curator artifacts from hidden curator context messages.
        const hydratedCuratorArtifacts: CuratorArtifact[] = []
        allMessages.forEach((msg: any) => {
          const metadata = msg.metadata || msg.message_metadata || {}
          const displayHints = msg.display_hints || {}
          const isHiddenCuratorContext =
            displayHints.hide_in_transcript === true || metadata.curator_context === true

          if (!isHiddenCuratorContext) {
            return
          }

          const rawArtifacts = Array.isArray(msg.artifacts)
            ? msg.artifacts
            : msg.artifacts
            ? [msg.artifacts]
            : []
          rawArtifacts.forEach((artifact: any) => {
            hydratedCuratorArtifacts.push({
              artifact_id: artifact.artifact_id || artifact.id || `ctx-${Date.now()}-${Math.random().toString(36).slice(2, 11)}`,
              display_type: artifact.display_type || artifact.type || 'related_topic',
              title: artifact.title || 'Context artifact',
              content: artifact.content || artifact.description || '',
              data: artifact,
              relevance_score: artifact.priority ?? artifact.relevance_score ?? 0.8,
              timestamp: artifact.timestamp || msg.created_at || new Date().toISOString(),
              source: artifact.source || 'curator',
            })
          })
        })
        if (hydratedCuratorArtifacts.length > 0) {
          setCuratorArtifacts(hydratedCuratorArtifacts)
        }

        // Filter out internal + hidden transcript messages.
        const visibleMessages = allMessages.filter((msg: any) => {
          const metadata = msg.metadata || msg.message_metadata || {}
          const displayHints = msg.display_hints || {}
          return !metadata.context_reset_summary && displayHints.hide_in_transcript !== true
        })

        // Transform to Message format
        const transformedMessages: Message[] = visibleMessages.map((msg: any) => ({
          sender:
            msg.sender === 'system' || msg.role === 'system' || msg.sender_info?.type === 'system'
              ? 'system'
              : msg.role === 'user' || msg.sender === 'user' || msg.sender_info?.type === 'user'
              ? 'user'
              : 'agent',
          text: msg.content,
          timestamp: msg.created_at,
          content_type: 'text',
          metadata: msg.metadata || msg.message_metadata,
          tool_usage_details: msg.tool_usage_details || msg.metadata?.tool_usage_details,
          reasoning: msg.metadata?.reasoning,
          reasoning_details: msg.metadata?.reasoning_details,
          sender_info: msg.sender_info,
          artifacts: msg.artifacts,
          display_hints: msg.display_hints,
          cost_usd: msg.cost_usd,
          cost_status: msg.cost_status,
        }))

        setMessages(transformedMessages)
      }

      setConversationId(convId)
      onConversationIdChange?.(convId)

      // If this is a bug-report intake conversation with a pending assistant
      // opening, subscribe to the opening-stream SSE so the assistant's
      // greeting streams into the transcript. Guarded: only for public
      // endpoint and only when the server marked opening_pending.
      if (usePublicEndpoint && (conversationData as any)?.opening_pending) {
        try {
          await subscribeToOpeningStream(convId)
        } catch (e) {
          log.warn('Bug-report opening stream failed', e)
        }
      }

      // HUD refetches when conversationId updates via hook
    } catch (err: any) {
      if (err.response?.status === 404) {
        setError('Conversation not found')
        setConversationId(null)
        onConversationIdChange?.(null)
      } else {
        setError('Failed to load conversation')
      }
    } finally {
      setIsLoading(false)
    }
  }, [ecosystemId, onConversationIdChange, usePublicEndpoint, subscribeToOpeningStream])

  // Send message
  const sendMessage = useCallback(async (
    content: string,
    attachments?: MessageAttachment[],
    extras?: {
      commands?: import('../../api/chatCommands').MessageCommandRef[]
      effort?: import('../../utils/effort').EffortLevel
    },
  ) => {
    // Allow empty content if we have attachments or commands
    const hasCommands = !!extras?.commands && extras.commands.length > 0
    if (!content.trim() && (!attachments || attachments.length === 0) && !hasCommands) return

    // Ensure we have a conversation
    let currentConversationId = conversationIdRef.current

    if (!currentConversationId) {
      try {
        const result = await createConversation.mutateAsync()
        currentConversationId = result.conversation_id || result.id
      } catch {
        return // Error handled by mutation
      }
    }

    if (!currentConversationId) {
      setError('Failed to create conversation')
      return
    }

    setIsLoading(true)
    setError(null)
    startStreaming()

    // Add user message
    const userMessage: Message = {
      sender: 'user',
      text: content,
      timestamp: new Date(),
      content_type: 'text',
      metadata: attachments && attachments.length > 0 ? { attachments } : undefined,
    }

    // Add placeholder for agent response
    const placeholderMessage: Message = {
      sender: 'agent',
      text: '',
      timestamp: new Date(),
      metadata: { placeholder: true },
    }

    setMessages(prev => [...prev, userMessage, placeholderMessage])

    invalidateSessionHudOnSend()

    // Notify parent for analysis
    onMessageForAnalysis?.(content, 'user')

    try {
      const requestBody: any = {
        content,
        content_type: 'text',
        role: 'user',
      }

      // Build metadata
      const metadata: Record<string, any> = {}
      if (userDisplayName) {
        metadata.user_display_name = userDisplayName
      }
      if (attachments && attachments.length > 0) {
        metadata.attachments = attachments
      }
      if (extras?.commands && extras.commands.length > 0) {
        // Validated server-side via CommandIntentService; the original
        // client list is preserved for audit.
        metadata.commands = extras.commands
      }
      // Effort ("brain ladder") level for this reply — only sent when non-default
      // so `mid` stays byte-identical to today's requests.
      if (extras?.effort && extras.effort !== 'mid') {
        metadata.effort = extras.effort
      }
      if (Object.keys(metadata).length > 0) {
        requestBody.metadata = metadata
      }
      requestBody.metadata = {
        ...(requestBody.metadata || {}),
        telemetry: {
          modality: 'text',
          surface: 'game_chat_container',
          audience: usePublicEndpoint ? 'public' : 'authenticated',
          transport: 'sse',
        },
      }

      const streamAbortController = new AbortController()
      activeStreamAbortRef.current = streamAbortController

      const onChunk = (chunk: any) => {
        if (chunk && typeof chunk === 'object' && (chunk.type === 'content' || chunk.type === 'message')) {
          handleStreamingResponse(chunk)
          return
        }
        handleStreamingResponse({ type: 'content', content: chunk })
      }
      const onErr = (err: string) => handleStreamingResponse({ type: 'error', error: err })
      const onDone = () => handleStreamingResponse({ type: 'end' })
      const onTool = (toolUsage: any) => handleStreamingResponse({ type: 'tool_usage', ...toolUsage })

      const onMeta = (metadata: any) => {
        // Handle summarization lifecycle
        if (metadata?.type === 'summarization_started') {
          setIsSummarizing(true)
        } else if (metadata?.type === 'summarization_completed' || metadata?.type === 'summarization_failed') {
          setIsSummarizing(false)
        } else if (metadata?.type === 'streaming_complete') {
          setIsSummarizing(false)
          void refetchSessionHud()
        } else if (metadata?.type === 'audit_status') {
          setAuditStatus(metadata?.audit || null)
        }

        // Handle tool_executing events
        if (metadata.type === 'tool_executing') {
          setMessages(prev => {
            if (prev.length === 0) return prev
            const lastMessage = prev[prev.length - 1]
            if (lastMessage.sender === 'agent') {
              return [
                ...prev.slice(0, -1),
                {
                  ...lastMessage,
                  metadata: {
                    ...lastMessage.metadata,
                    streaming: true,
                    toolExecuting: {
                      tool_name: metadata.tool_name,
                      tool_input: metadata.tool_input,
                      started_at: Date.now(),
                      message: metadata.message || `Executing ${metadata.tool_name}...`,
                    },
                  },
                },
              ]
            }
            return prev
          })
        }

        // Forward to streaming handler
        handleStreamingResponse(metadata)
      }

      if (usePublicEndpoint) {
        await sendPublicConversationMessageStream(
          currentConversationId,
          requestBody,
          onChunk,
          onErr,
          onDone,
          onTool,
          onMeta,
          { signal: streamAbortController.signal }
        )
      } else {
        await sendConversationMessageStream(
          String(currentConversationId),
          requestBody,
          onChunk,
          onErr,
          onDone,
          onTool,
          onMeta,
          { ecosystemId, signal: streamAbortController.signal }
        )
      }
    } catch (err: any) {
      log.error('Error sending message:', err)
      setError('Failed to send message')
      setIsLoading(false)
      setIsSummarizing(false)
    } finally {
      activeStreamAbortRef.current = null
    }
  }, [
    createConversation,
    ecosystemId,
    handleStreamingResponse,
    onMessageForAnalysis,
    startStreaming,
    usePublicEndpoint,
    userDisplayName,
  ])

  // Clear error
  const clearError = useCallback(() => {
    setError(null)
  }, [])

  // Reset conversation
  const resetConversation = useCallback(() => {
    setMessages([])
    setConversationId(null)
    setConversationSlug(null)
    setError(null)
    setIsSummarizing(false)
    setAuditStatus(
      usePublicEndpoint
        ? {
            enabled: true,
            status: 'active',
            resource_refs: {
              auditor: { id: 'auditor', slug: 'auditor', urlPath: '/discover/agent/auditor', profile_url: '/discover/agent/auditor', displayName: 'Auditor' },
              guard: { id: 'guard', slug: 'guard', urlPath: '/discover/agent/guard', profile_url: '/discover/agent/guard', displayName: 'Guard' },
            },
          }
        : null
    )
    setSessionStatus('active')
    setSessionEndReason(undefined)
    setSessionEndMessage(undefined)
    setCuratorArtifacts([])
    // Re-arm the eager-create one-shot guard + the mutation itself, so the
    // fresh chat eagerly creates its own conversation.
    eagerCreateAttemptedRef.current = false
    createConversation.reset()
    onConversationIdChange?.(null)
  }, [onConversationIdChange, usePublicEndpoint, createConversation])

  // Add a voice message (from transcript or agent response)
  const addVoiceMessage = useCallback((content: string, sender: 'user' | 'agent') => {
    if (!content.trim()) return

    const message: Message = {
      sender,
      text: content,
      timestamp: new Date(),
      content_type: 'text',
      metadata: { source: 'voice' },
    }

    setMessages(prev => [...prev, message])

    // Notify parent for analysis
    onMessageForAnalysis?.(content, sender)
  }, [onMessageForAnalysis])

  // Cancel current streaming. Keeps whatever streamed so far as a stopped
  // partial (via stopStreaming, which also swallows the interrupted-fetch
  // error) rather than throwing the response away, matching ChatGPT/Claude.
  const cancelStreaming = useCallback(() => {
    activeStreamAbortRef.current?.abort()
    activeStreamAbortRef.current = null
    setIsLoading(false)
    setIsSummarizing(false)
    // Finalize the partial as a stopped message. abort() above is async, so
    // this runs first and marks the turn handled before the AbortError lands.
    const keptPartial = stopStreaming()
    if (!keptPartial) {
      // Nothing streamed yet — drop the bare placeholder. (When a partial WAS
      // kept, stopStreaming already replaced the placeholder with it.)
      setMessages(prev => {
        if (prev.length === 0) return prev
        const lastMessage = prev[prev.length - 1]
        if (lastMessage.sender === 'agent' &&
            (lastMessage.metadata?.placeholder || lastMessage.metadata?.streaming)) {
          return prev.slice(0, -1)
        }
        return prev
      })
    }
  }, [stopStreaming])

  // Retry the last user message
  // Drop the persisted conversation tail starting at `message` (inclusive) so
  // edit/regenerate replace history server-side instead of leaving orphaned
  // rows that reappear on reload. No-op when the message has no server id yet
  // (purely optimistic) or when there's no conversation. Best-effort.
  const truncatePersistedTail = useCallback(async (message?: Message | null) => {
    const conversationId = conversationIdRef.current
    if (!conversationId || !message) return
    const serverId =
      typeof message.id === 'number'
        ? message.id
        : typeof message.metadata?.message_id === 'number'
          ? message.metadata.message_id
          : undefined
    if (serverId === undefined) return
    try {
      await truncateConversationFromMessage(String(conversationId), serverId, true)
    } catch (err) {
      console.warn('Failed to truncate persisted conversation tail:', err)
    }
  }, [])

  const retryLastMessage = useCallback(async () => {
    // Find the last user message
    let lastUserMessage: Message | null = null
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].sender === 'user') {
        lastUserMessage = messages[i]
        break
      }
    }

    if (!lastUserMessage || !lastUserMessage.text) {
      setError('No message to retry')
      return
    }

    // Cancel any current streaming first
    cancelStreaming()

    // Drop the persisted tail (the last user turn + its reply) so the resend
    // doesn't duplicate history on reload. Best-effort: only when the message
    // has a server id, and a failure here shouldn't block the retry.
    await truncatePersistedTail(lastUserMessage)

    // Remove the failed agent response placeholder if present
    setMessages(prev => {
      // Find the last user message index and remove everything after it
      for (let i = prev.length - 1; i >= 0; i--) {
        if (prev[i].sender === 'user') {
          return prev.slice(0, i) // Remove the user message too, sendMessage will re-add it
        }
      }
      return prev
    })

    // Resend the message
    await sendMessage(lastUserMessage.text)
  }, [messages, cancelStreaming, sendMessage, truncatePersistedTail])

  // Edit a user message and resend it: drop that message + everything after it,
  // then resubmit the edited text. Mirrors retryLastMessage but targets a
  // specific message by id and sends new text (ChatGPT / Claude edit behaviour).
  const editAndResend = useCallback(async (messageId: number | string, newText: string) => {
    const trimmed = newText.trim()
    if (!trimmed) return

    // Cancel any current streaming first
    cancelStreaming()

    // Drop the persisted edited message + everything after it so the edit
    // replaces history instead of appending a duplicate tail on reload.
    const editedMessage = messages.find(m => m.id === messageId)
    await truncatePersistedTail(editedMessage)

    // Remove the edited message and everything after it; sendMessage re-adds
    // the (edited) user message.
    setMessages(prev => {
      const idx = prev.findIndex(m => m.id === messageId)
      if (idx === -1) return prev
      return prev.slice(0, idx)
    })

    await sendMessage(trimmed)
  }, [messages, cancelStreaming, sendMessage, truncatePersistedTail])

  // Add a curator artifact
  const addCuratorArtifact = useCallback((artifact: CuratorArtifact) => {
    setCuratorArtifacts(prev => {
      // Avoid duplicates by ID
      if (prev.some(a => a.artifact_id === artifact.artifact_id)) {
        return prev.map(a => a.artifact_id === artifact.artifact_id ? artifact : a)
      }
      return [...prev, artifact]
    })
  }, [])

  // Remove a curator artifact
  const removeCuratorArtifact = useCallback((artifactId: string) => {
    setCuratorArtifacts(prev => prev.filter(a => a.artifact_id !== artifactId))
  }, [])

  // Clear all curator artifacts
  const clearCuratorArtifacts = useCallback(() => {
    setCuratorArtifacts([])
  }, [])

  // Extract artifacts from incoming messages
  useEffect(() => {
    if (messages.length === 0) return

    const lastMessage = messages[messages.length - 1]

    // Extract artifacts from message payload (preferred), fallback to metadata.
    const topLevelArtifacts = Array.isArray(lastMessage.artifacts)
      ? lastMessage.artifacts
      : lastMessage.artifacts
      ? [lastMessage.artifacts]
      : []
    const metadataArtifacts = lastMessage.metadata?.artifacts
      ? (Array.isArray(lastMessage.metadata.artifacts)
          ? lastMessage.metadata.artifacts
          : [lastMessage.metadata.artifacts])
      : []
    const messageArtifacts = [...topLevelArtifacts, ...metadataArtifacts]
    if (messageArtifacts.length > 0) {

      messageArtifacts.forEach((artifact: any) => {
        const displayType = artifact.display_type || artifact.type
        if (displayType && (artifact.data || artifact.content || artifact.title)) {
          const curatorArtifact: CuratorArtifact = {
            artifact_id: artifact.artifact_id || artifact.id || `artifact-${Date.now()}-${Math.random().toString(36).slice(2, 11)}`,
            display_type: displayType,
            title: artifact.title || artifact.name || `${displayType} artifact`,
            content: artifact.content || artifact.description || '',
            data: artifact.data || artifact.content || artifact,
            relevance_score: artifact.relevance_score ?? artifact.relevance ?? 0.8,
            timestamp: artifact.timestamp || new Date().toISOString(),
            source: artifact.source || 'message',
          }
          addCuratorArtifact(curatorArtifact)
        }
      })
    }

    // Extract contextual_artifacts
    if (lastMessage.metadata?.contextual_artifacts) {
      const contextualArtifacts = Array.isArray(lastMessage.metadata.contextual_artifacts)
        ? lastMessage.metadata.contextual_artifacts
        : [lastMessage.metadata.contextual_artifacts]

      contextualArtifacts.forEach((artifact: any) => {
        const displayType = artifact.display_type || artifact.type
        if (!displayType) return
        const curatorArtifact: CuratorArtifact = {
          artifact_id: artifact.artifact_id || artifact.id || `ctx-${Date.now()}-${Math.random().toString(36).slice(2, 11)}`,
          display_type: displayType,
          title: artifact.title || artifact.data?.name || artifact.data?.title || `${displayType}`,
          content: artifact.content || artifact.description || artifact.data?.description || '',
          data: artifact.data || artifact,
          relevance_score: artifact.relevance_score ?? artifact.relevance ?? 0.8,
          timestamp: artifact.timestamp || new Date().toISOString(),
          source: artifact.source || 'context',
        }
        addCuratorArtifact(curatorArtifact)
      })
    }
  }, [messages, addCuratorArtifact])

  // Auto-create conversation if needed
  useEffect(() => {
    if (!conversationId && !createConversation.isPending && !error) {
      // Don't auto-create, let the first message trigger it
    }
  }, [conversationId, createConversation.isPending, error])

  // Load initial conversation if provided.
  //
  // NOTE: conversationId state is *initialized* to initialConversationId
  // (useState above), so a guard of `initialConversationId && !conversationId`
  // is always false and resume surfaces (ConversationChatPage et al.) rendered
  // the empty-state launchpad for conversations full of messages. Guard on a
  // ref of the last-hydrated id instead so each provided conversation loads
  // exactly once (remounts via the container `key` reset the ref naturally).
  const hydratedInitialConversationRef = useRef<number | null>(null)
  useEffect(() => {
    if (
      initialConversationId &&
      hydratedInitialConversationRef.current !== initialConversationId
    ) {
      hydratedInitialConversationRef.current = initialConversationId
      loadConversation(initialConversationId)
    }
  }, [initialConversationId, loadConversation])

  // Live message stream: subscribe to /api/ws/conversations/{id} so messages
  // from other senders (other humans, other subscribed agents in a social room)
  // appear in real time without refresh. The existing SSE streaming in
  // sendMessage() continues to handle this client's own turn; this WS is
  // purely for passive arrivals from elsewhere. Messages are deduped by the
  // backend id, which we stash in metadata on arrival.
  //
  // Public surfaces (discover chat, public sidebars) MUST NOT subscribe here:
  // the server still publishes each saved row to WS for multi-worker fanout,
  // but this same tab already rendered the user line optimistically and the
  // assistant via SSE. Re-appending those rows produces duplicate bubbles
  // (especially when the assistant bubble is last, so user-dedupe heuristics
  // miss). Cross-tab / other-participant sync for public 1:1 chat is rare;
  // tenant chat (usePublicEndpoint=false) keeps WS enabled.
  useEffect(() => {
    if (!conversationId) return
    if (usePublicEndpoint) return
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const url = `${proto}//${window.location.host}/api/ws/conversations/${conversationId}`
    let ws: WebSocket | null = null
    let cancelled = false
    try {
      ws = new WebSocket(url)
    } catch (e) {
      wsLog.debug('connect failed', e)
      return
    }
    ws.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data)
        if (!data.payload) return
        // Live curator artifacts: the out-of-band Curator task persists a
        // hidden CuratorContext message after this turn already streamed, and
        // broadcasts it on its own event type. Route the artifacts straight to
        // the context/curator panel (deduped by artifact_id in
        // addCuratorArtifact) — never into the transcript.
        if (data.type === 'curator_context') {
          const arts = Array.isArray(data.payload.artifacts) ? data.payload.artifacts : []
          arts.forEach((artifact: any) => {
            const displayType = artifact.display_type || artifact.type
            if (!displayType) return
            const curatorArtifact: CuratorArtifact = {
              artifact_id: artifact.artifact_id || artifact.id || `ws-ctx-${Date.now()}-${Math.random().toString(36).slice(2, 11)}`,
              display_type: displayType,
              title: artifact.title || `${displayType}`,
              content: artifact.content || artifact.description || '',
              data: artifact.data || artifact,
              relevance_score: artifact.priority ?? artifact.relevance_score ?? 0.8,
              timestamp: data.payload.created_at || new Date().toISOString(),
              source: 'curator_ws',
            }
            addCuratorArtifact(curatorArtifact)
          })
          return
        }
        if (data.type !== 'message') return
        const p = data.payload as {
          id: number
          sender: string
          sender_type: string
          source_agent_id?: number | null
          content: string
          role: string
          created_at?: string
          message_metadata?: Record<string, any>
        }
        setMessages(prev => {
          // Dedupe by backend id (metadata from hydration / streaming_complete, or top-level id)
          if (
            prev.some(
              m =>
                (m.metadata as any)?.message_id === p.id ||
                m.id === p.id
            )
          ) {
            return prev
          }

          const nowMs = Date.now()
          const windowMs = 5000
          const legacyGuestSystemEcho =
            usePublicEndpoint &&
            p.sender === 'system' &&
            p.role === 'system' &&
            (p.message_metadata?.no_human_actor || p.message_metadata?.automated_turn)

          const isPersistedUserRow =
            p.role === 'user' ||
            p.sender === 'user' ||
            legacyGuestSystemEcho

          // After SSE streaming, the last bubble is often the agent — so a naive
          // "last message is user" check misses the DB replay of this client's user row.
          if (isPersistedUserRow) {
            for (let i = prev.length - 1; i >= 0; i--) {
              const m = prev[i]
              if (m.sender !== 'user' || m.text !== p.content || !m.timestamp) continue
              const age = nowMs - new Date(m.timestamp).getTime()
              if (age > windowMs) break
              const existingId = (m.metadata as any)?.message_id
              if (existingId === p.id) return prev
              if (existingId != null && existingId !== p.id) continue
              const upgraded = [...prev]
              upgraded[i] = {
                ...m,
                metadata: { ...(m.metadata || {}), message_id: p.id },
              }
              return upgraded
            }
          }

          const isPersistedAgentRow =
            p.sender === 'agent' ||
            p.role === 'assistant' ||
            p.sender_type === 'agent'

          // Merge WS replay into the streamed assistant bubble (same turn, full text).
          if (isPersistedAgentRow && p.content && String(p.content).length >= 40) {
            for (let i = prev.length - 1; i >= 0; i--) {
              const m = prev[i]
              if (m.sender !== 'agent' || m.text !== p.content || !m.timestamp) continue
              const age = nowMs - new Date(m.timestamp).getTime()
              if (age > windowMs) break
              const existingId = (m.metadata as any)?.message_id ?? m.id
              if (existingId === p.id) return prev
              if (existingId != null) continue
              const upgraded = [...prev]
              upgraded[i] = {
                ...m,
                id: p.id,
                metadata: { ...(m.metadata || {}), message_id: p.id, source_agent_id: p.source_agent_id },
              }
              return upgraded
            }
          }

          return [
            ...prev,
            {
              sender: p.sender,
              text: p.content,
              timestamp: p.created_at ? new Date(p.created_at) : new Date(),
              content_type: 'text',
              metadata: {
                ...(p.message_metadata || {}),
                message_id: p.id,
                source_agent_id: p.source_agent_id,
                live_arrival: true,
              },
            },
          ]
        })
      } catch (err) {
        wsLog.debug('parse error', err)
      }
    }
    ws.onerror = (e) => {
      wsLog.debug('error', e)
    }
    ws.onclose = () => {
      if (cancelled) return
      // A reconnect strategy could go here; for MVP we rely on route remount
      // (conversationId changes) to re-establish.
    }
    return () => {
      cancelled = true
      try { ws && ws.close() } catch { /* noop */ }
    }
  }, [conversationId, usePublicEndpoint])

  return {
    // State
    messages,
    isLoading,
    isStreaming,
    transientArtifact,
    isSummarizing,
    auditStatus,
    error,
    conversationId,
    conversationSlug,
    conversationStats,
    sessionHud,
    sessionHudLoading,
    refetchSessionHud,

    // Session lifecycle state
    sessionStatus,
    sessionEndReason,
    sessionEndMessage,

    // Actions
    sendMessage,
    clearError,
    resetConversation,
    loadConversation,
    addVoiceMessage,
    retryLastMessage,
    editAndResend,
    cancelStreaming,

    // Dialog state
    toolUsageDetails,
    setToolUsageDetails,
    reasoningContent,
    setReasoningContent,

    // Curator artifacts
    curatorArtifacts,
    addCuratorArtifact,
    removeCuratorArtifact,
    clearCuratorArtifacts,
  }
}

export default useGameChat
