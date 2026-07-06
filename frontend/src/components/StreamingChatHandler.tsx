import React, { useCallback, useRef, useState } from 'react'
import { Message } from '../types/chat'
import type { SessionEndReason, StreamErrorCategory, StreamErrorType } from '../types/streaming'
import { classifyStreamError, type StreamErrorClassification } from '../utils/errorHandling'
import { getUIControlBridge, type UICommand } from '../webmcp'


/**
 * Enhanced error information with classification for better UX.
 */
export interface ClassifiedStreamError {
  /** Original error message */
  message: string
  /** Full classification for UX decisions */
  classification: StreamErrorClassification
  /** Retry attempt number (1-indexed, 0 means no retry yet) */
  retryAttempt: number
}

/**
 * Session ended event data from backend.
 */
export interface SessionEndedEvent {
  /** Reason the session ended */
  reason: SessionEndReason
  /** User-friendly message about why session ended */
  message: string
  /** Conversation ID */
  conversationId: number
  /** Error code like 'SESSION_LIMIT_EXCEEDED' */
  code?: string
}

interface StreamingChatHandlerProps {
  onMessageComplete: (message: Message) => void
  onStreamingUpdate: (content: string) => void
  /** Legacy error callback (just error message string) */
  onError: (error: string) => void
  /**
   * Enhanced error callback with classification.
   * When provided, receives classified errors for better UX handling.
   * The legacy onError is still called for backward compatibility.
   */
  onClassifiedError?: (error: ClassifiedStreamError) => void
  /**
   * Callback to request a retry of the last message.
   * If provided and error is auto-retryable, will be called automatically.
   */
  onRetry?: () => Promise<void>
  /**
   * Callback when session ends (timeout, max_turns, agent_ended, etc.)
   * This allows the UI to display appropriate messaging and disable input.
   */
  onSessionEnded?: (event: SessionEndedEvent) => void
  effectiveChatMode: string
  setToolUsage: (usage: any) => void
}

export const useStreamingChatHandler = ({
  onMessageComplete,
  onStreamingUpdate,
  onError,
  onClassifiedError,
  onRetry,
  onSessionEnded,
  effectiveChatMode,
  setToolUsage
}: StreamingChatHandlerProps) => {
  const [streamingMessage, setStreamingMessage] = useState('')
  const [streamingHasReasoning, setStreamingHasReasoning] = useState(false)
  const [isStreaming, setIsStreaming] = useState(false)
  const [currentRetryAttempt, setCurrentRetryAttempt] = useState(0)
  const [isAutoRetrying, setIsAutoRetrying] = useState(false)
  // Transient inline artifact emitted mid-turn (e.g. the LLM queue-status
  // status_brief). Shown in the "Thinking…" area during the wait and cleared
  // as soon as real content arrives or the turn ends.
  const [transientArtifact, setTransientArtifact] = useState<any | null>(null)

  const streamingMessageRef = useRef('')
  const streamingReasoningRef = useRef('')
  const streamingToolUsageRef = useRef<any[]>([])
  const streamingRawResponseRef = useRef('')
  const streamingDebugContextRef = useRef<any>(null)
  const streamingRoutingMetadataRef = useRef<any>(null)
  const streamingToolExecutingRef = useRef<any>(null) // Track tool execution state
  // Pay-gate events received during streaming. Each entry is the
  // structured payload from the backend (request_id, amount_cents,
  // currency_code, description, basis, basis_detail, placeholder_only).
  // Surfaced on the final message via ``payment_gates`` so
  // MessageRenderer / GameMessageBubble can render PaymentGateCards
  // alongside the message content.
  const streamingPaymentGatesRef = useRef<any[]>([])
  const completionHandledRef = useRef(false)
  // True when the backend signalled status=awaiting_external_agent: a
  // pull-style external agent (e.g. the Local Coding Agent) received the
  // user's message and will reply out-of-band via the conversation
  // WebSocket. The turn's stream then closes with NO content by design —
  // the empty-close guards must finish cleanly instead of raising
  // "no response received".
  const awaitingExternalAgentRef = useRef(false)
  const handledUICommandKeysRef = useRef<Set<string>>(new Set())
  const extractUICommand = useCallback((toolOutput: unknown): UICommand | null => {
    if (toolOutput && typeof toolOutput === 'object' && '_ui_command' in toolOutput) {
      return toolOutput as UICommand
    }

    if (typeof toolOutput === 'string') {
      const trimmed = toolOutput.trim()
      if (!trimmed) return null
      try {
        const parsed = JSON.parse(trimmed)
        if (parsed && typeof parsed === 'object' && parsed._ui_command === true) {
          return parsed as UICommand
        }
      } catch {
        return null
      }
    }

    return null
  }, [])

  const retryAttemptRef = useRef(0)
  const autoRetryTimeoutRef = useRef<NodeJS.Timeout | null>(null)
  const streamingTimeoutRef = useRef<NodeJS.Timeout | null>(null)
  const lastContentTimeRef = useRef<number>(0)

  // Streaming watchdog: fires if 60 seconds elapse with no forward-progress
  // signal from the agent. "Forward progress" = any of {content tokens,
  // reasoning tokens, tool start, tool end}. Resetting on every progress
  // signal — not just content — is critical: a healthy multi-tool turn can
  // easily spend 60s in tool execution before its first content event, and
  // before this widened reset (2026-06-03) the watchdog would cry wolf on
  // every such turn.
  //
  // KNOWN LIMITATION: when the watchdog DOES fire, it surfaces an error and
  // clears the UI state but does NOT abort the underlying SSE connection
  // (the abort plumbing lives in the caller and isn't reachable from here).
  // That means a content event arriving after a watchdog firing can resume
  // streaming into a fresh accumulator, and the user sees the error toast
  // disappear when the response eventually completes. A proper fix needs
  // an AbortController threaded through from the message-send call site.
  // 60s was too tight: deepseek-style reasoning models routinely spend
  // 60-90s on tool-heavy turns before their first content event. The
  // friction tour on 2026-06-03 caught this firing on Sōseki, Faith and
  // Quilter while the server-side stream was still actively producing —
  // and the message ultimately landed in the DB after the UI declared
  // "request failed." 90s + reset-on-routing-metadata is the calibration
  // that matches observed server-side latencies without going so long
  // that a truly-dead stream just hangs forever. F2/F6 in the friction
  // audit.
  const STREAMING_TIMEOUT_MS = 90000

  // Helper to reset/start the streaming timeout
  const resetStreamingTimeout = useCallback(() => {
    if (streamingTimeoutRef.current) {
      clearTimeout(streamingTimeoutRef.current)
    }
    lastContentTimeRef.current = Date.now()
    streamingTimeoutRef.current = setTimeout(() => {
      // NON-DESTRUCTIVE watchdog. When forward progress stalls we deliberately
      // do NOT tear down the streaming UI or post an error message. The previous
      // behaviour replaced the live "Thinking…" indicator (with its elapsed
      // counter + cancel/retry controls) with a static "the agent has been quiet"
      // bubble — which made a still-running turn look failed. Per the limitation
      // documented above, this watchdog cannot abort the SSE, and content
      // frequently arrives after the threshold, so declaring failure here is
      // actively misleading. Keep the live status (counter + cancel/retry)
      // visible; the user retains explicit control via those affordances, and a
      // genuine terminal event (done/error/close) still clears state normally.
      if (isStreaming) {
        console.warn(
          `[StreamingChatHandler] No forward progress for ${
            STREAMING_TIMEOUT_MS / 1000
          }s — keeping the live status indicator (counter + cancel/retry); not declaring failure`
        )
      }
    }, STREAMING_TIMEOUT_MS)
  }, [isStreaming])

  // Helper to clear the streaming timeout
  const clearStreamingTimeout = useCallback(() => {
    if (streamingTimeoutRef.current) {
      clearTimeout(streamingTimeoutRef.current)
      streamingTimeoutRef.current = null
    }
  }, [])

  const handleStreamingResponse = useCallback((data: any) => {
    // Handle both 'content' and 'message' types (backend sends 'message')
    // Support delta chunks (is_delta: true) for token-by-token streaming
    if ((data.type === 'content' || data.type === 'message') && data.content !== undefined && data.content !== null) {
      // Reset streaming timeout - we received content
      resetStreamingTimeout()
      // Real content has begun — clear any transient status artifact so it does
      // not linger over the response.
      setTransientArtifact(null)

      // For delta chunks, content is already just the new tokens
      // For full chunks, content is the full message (legacy behavior)
      // Default to delta if is_delta is not explicitly false (for backward compatibility)
      // This ensures streaming works even if backend doesn't set the flag
      const isDelta = data.is_delta !== false  // Default to true if undefined/null
      
      // Debug logging (only in development, and only for errors)
      if (process.env.NODE_ENV === 'development' && !isDelta && data.content) {
        // Only log non-delta chunks to reduce spam
        console.debug(`[STREAMING] Full chunk: ${typeof data.content === 'string' ? data.content.length : 'N/A'} chars`)
      }
      
      // Ensure content is always a string - handle objects, arrays, etc.
      let contentStr: string
      if (typeof data.content === 'string') {
        contentStr = data.content
      } else if (typeof data.content === 'object') {
        // If content is an object, try to extract a meaningful string
        console.warn('[STREAMING] Received object as content:', data.content)
        // Try to stringify it, or extract a message/content field
        if (data.content.content && typeof data.content.content === 'string') {
          contentStr = data.content.content
        } else if (data.content.message && typeof data.content.message === 'string') {
          contentStr = data.content.message
        } else {
          contentStr = JSON.stringify(data.content)
        }
      } else {
        contentStr = String(data.content || '')
      }
      
      if (isDelta) {
        // Delta chunk: accumulate the new tokens
        setStreamingMessage(prev => {
          const prevStr = typeof prev === 'string' ? prev : String(prev || '')
          return prevStr + contentStr
        })
        const currentStr = typeof streamingMessageRef.current === 'string' ? streamingMessageRef.current : String(streamingMessageRef.current || '')
        streamingMessageRef.current = currentStr + contentStr
        onStreamingUpdate(streamingMessageRef.current)
      } else {
        // Full chunk (legacy): replace accumulated content
        // This handles backward compatibility with non-delta streaming
        setStreamingMessage(contentStr)
        streamingMessageRef.current = contentStr
        onStreamingUpdate(streamingMessageRef.current)
      }
    } else if (data.type === 'reasoning' && data.reasoning) {
      // Reasoning tokens count as forward progress — the agent is actively
      // thinking even if visible content hasn't started yet.
      resetStreamingTimeout()
      setStreamingHasReasoning(true)
      streamingReasoningRef.current = streamingReasoningRef.current + data.reasoning
    } else if (data.type === 'raw_response' && data.raw_response) {
      // Store raw response for debugging (superadmin only)
      if (effectiveChatMode === 'agent') {
        streamingRawResponseRef.current = data.raw_response
      }
    } else if (data.type === 'debug_context') {
      if (effectiveChatMode === 'agent') {
        // Store debug context for raw response dialog
        streamingDebugContextRef.current = data
      }
    } else if (data.type === 'status' && data.status === 'awaiting_external_agent') {
      // Pull-style external agent turn: the user message is persisted and
      // the agent replies out-of-band (send_conversation_reply → conversation
      // WebSocket). Remember the signal so the imminent empty stream close is
      // treated as a clean finish, not a failure.
      awaitingExternalAgentRef.current = true
      resetStreamingTimeout()
    } else if (data.type === 'artifact' && data.artifact) {
      // Transient inline artifact (e.g. the LLM queue-status status_brief).
      // Surface it during the wait; it's cleared when content arrives or the
      // turn ends. Counts as forward progress for the watchdog.
      setTransientArtifact(data.artifact)
      resetStreamingTimeout()
    } else if (data.type === 'routing_metadata') {
      // Routing metadata = the server is actively selecting / handing off
      // to a downstream agent. That counts as forward progress for the
      // watchdog — without this reset, a turn that spends 60s on a
      // downstream agent before its first content event would falsely
      // declare the client-side timeout.
      resetStreamingTimeout()
      if (effectiveChatMode === 'agent' && data.routed_agent) {
        // Store routing metadata for message attribution
        streamingRoutingMetadataRef.current = data.routed_agent
      }
    } else if (data.type === 'payment_gate') {
      // Pay-gate card data. Buffer for the final message; the
      // PaymentGateCard component reads it from the message
      // ``payment_gates`` array and renders inline. In v1's
      // placeholder_only mode this is purely informational ("would
      // have cost X"); the Continue/Cancel buttons are no-ops.
      if (data && typeof data === 'object') {
        streamingPaymentGatesRef.current = [
          ...streamingPaymentGatesRef.current,
          data,
        ]
      }
    } else if (data.type === 'tool_executing') {
      // Tool start counts as forward progress regardless of chat mode.
      resetStreamingTimeout()
      if (effectiveChatMode === 'agent' && data.tool_name) {
        // Store tool executing state for placeholder display
        streamingToolExecutingRef.current = {
          tool_name: data.tool_name,
          tool_input: data.tool_input,
          started_at: Date.now(),
          message: data.message || `Executing ${data.tool_name}...`
        }
      }
    } else if (data.type === 'tool_usage_details') {
      // Tool completion counts as forward progress regardless of chat mode.
      resetStreamingTimeout()
      if (effectiveChatMode === 'agent' && data.tool_name) {
        // Log when tool_usage_details event is received (for debugging)
        console.log('[StreamingChatHandler] Received tool_usage_details event:', {
          tool_name: data.tool_name,
          status: data.status,
          has_tool_output: !!data.tool_output
        })
        
        // Don't clear tool executing state immediately - keep placeholder visible
        // until actual content starts streaming to provide visual feedback
        // The placeholder will be replaced when content arrives
        
        // Include both successful and error tool usage (filter out only invalid formats)
        // Error status tools are valuable for debugging and understanding what went wrong
        const isValidStatus = data.status === 'completed' || data.status === 'error'
        const hasInvalidFormat = data.tool_output?.includes('Invalid Format')

        if (isValidStatus && !hasInvalidFormat) {
          // Check for duplicates based on tool_name and tool_input (properly compare objects)
          const isDuplicate = streamingToolUsageRef.current.some(existing =>
            existing.tool_name === data.tool_name &&
            JSON.stringify(existing.tool_input) === JSON.stringify(data.tool_input)
          )

          if (!isDuplicate) {
            const uiCommand = extractUICommand(data.tool_output)
            if (uiCommand) {
              const eventKey = `${data.tool_name}:${JSON.stringify(data.tool_input || {})}:${JSON.stringify(uiCommand)}`
              if (!handledUICommandKeysRef.current.has(eventKey)) {
                handledUICommandKeysRef.current.add(eventKey)
                void (async () => {
                  const bridge = getUIControlBridge()
                  const commandResult = await bridge.executeCommand(uiCommand)
                  data.ui_command_result = commandResult
                })()
              }
            }
            streamingToolUsageRef.current.push(data)
            // Log only once per unique tool usage (not on every render)
            if (!window.__loggedToolUsage?.has(`${data.tool_name}_${JSON.stringify(data.tool_input)}`)) {
              if (!window.__loggedToolUsage) window.__loggedToolUsage = new Set()
              window.__loggedToolUsage.add(`${data.tool_name}_${JSON.stringify(data.tool_input)}`)
              console.log('[StreamingChatHandler] Added tool usage:', data.tool_name, 'status:', data.status, 'Total:', streamingToolUsageRef.current.length)
            }
          }
        }
      }
    } else if (data.type === 'tool_usage') {
      // Tool summary counts as forward progress.
      resetStreamingTimeout()
      if (effectiveChatMode === 'agent' && data.tool && data.status) {
        setToolUsage({
          tool: data.tool,
          status: data.status,
          result: data.result,
          meta: data.meta
        })

        if (data.status === 'completed' || data.status === 'error') {
          setTimeout(() => setToolUsage(null), 5000)
        }
      }
    } else if (data.type === 'streaming_complete') {
      if (completionHandledRef.current) {
        return
      }
      completionHandledRef.current = true
      // Clear the streaming timeout - response completed normally
      clearStreamingTimeout()

      // Update the message with the database ID if available
      if (data.message_id && data.success) {
        // The message will be updated with the database ID by the parent component
        console.log('[StreamingChatHandler] streaming_complete received with message_id:', data.message_id)
      }
      
      // Complete the streaming process
      // Ensure text is always a string
      const finalText = typeof streamingMessageRef.current === 'string' 
        ? streamingMessageRef.current 
        : String(streamingMessageRef.current || '')
      
      // CRITICAL: Clone tool_usage_details array to prevent mutation issues
      // We clone BEFORE clearing the refs to ensure data is preserved
      const toolUsageDetailsCopy = streamingToolUsageRef.current.length > 0
        ? [...streamingToolUsageRef.current]  // Create new array copy
        : undefined

      const paymentGatesCopy = streamingPaymentGatesRef.current.length > 0
        ? [...streamingPaymentGatesRef.current]
        : undefined

      const reasoningAccum = (streamingReasoningRef.current || '').trim()
      const hasSubstance =
        finalText.trim().length > 0 ||
        !!toolUsageDetailsCopy?.length ||
        !!paymentGatesCopy?.length ||
        streamingHasReasoning ||
        reasoningAccum.length > 0

      if (data.success !== false && !hasSubstance && !data.message_id) {
        completionHandledRef.current = false
        clearStreamingTimeout()
        setIsStreaming(false)
        setStreamingMessage('')
        setStreamingHasReasoning(false)
        streamingMessageRef.current = ''
        streamingReasoningRef.current = ''
        streamingToolUsageRef.current = []
        streamingPaymentGatesRef.current = []
        streamingRawResponseRef.current = ''
        streamingRoutingMetadataRef.current = null
        streamingToolExecutingRef.current = null
        onError(
          'No response was received before the stream closed. If this happens right after a stack rebuild, wait for the database to finish starting, then try again.'
        )
        return
      }
      
      const mid =
        typeof data.message_id === 'number' && Number.isFinite(data.message_id)
          ? data.message_id
          : undefined
      const finalMessage: Message = {
        sender: 'agent',
        text: finalText,
        timestamp: new Date(),
        reasoning: streamingReasoningRef.current || undefined,
        hasReasoning: streamingHasReasoning,
        tool_usage_details: toolUsageDetailsCopy,
        has_tool_usage: !!toolUsageDetailsCopy && toolUsageDetailsCopy.length > 0,
        payment_gates: paymentGatesCopy,
        raw_response: streamingRawResponseRef.current || undefined,
        debug_context: streamingDebugContextRef.current || undefined,
        id: mid,
        // Stash DB id in metadata so WS dedupe (useGameChat) matches the streamed bubble.
        metadata: mid != null ? { message_id: mid } : undefined,
        isAudioPending: true,
        // Do NOT include toolExecuting in final message - indicator should disappear when streaming ends
      }
      
      // Always log final message (even without ID) to debug tool_usage_details
      console.log('[StreamingChatHandler] Final message created:', {
        message_id: finalMessage.id || 'NO_ID',
        tool_usage_details_count: toolUsageDetailsCopy?.length || 0,
        has_tool_usage: finalMessage.has_tool_usage,
        tool_usage_details: toolUsageDetailsCopy,
        tool_names: toolUsageDetailsCopy?.map(t => t.tool_name) || [],
        text_length: finalText.length
      })
      
      // Replace the last placeholder agent bubble if present
      onMessageComplete(finalMessage)
      
      // Clear refs AFTER onMessageComplete to ensure data is passed
      setStreamingMessage('')
      setStreamingHasReasoning(false)
      setIsStreaming(false)
      streamingMessageRef.current = ''
      streamingReasoningRef.current = ''
      streamingToolUsageRef.current = []
      streamingPaymentGatesRef.current = []
      streamingRawResponseRef.current = ''
      streamingRoutingMetadataRef.current = null
      streamingToolExecutingRef.current = null  // Now safe to clear since we cloned it
    } else if (data.type === 'end') {
      if (completionHandledRef.current) {
        return
      }
      completionHandledRef.current = true
      // Legacy end event - handled by streaming_complete
      // Log final state only in development and only if there's an issue
      if (process.env.NODE_ENV === 'development' && !streamingMessageRef.current) {
        console.warn('[STREAMING] No content accumulated:', {
          streamingMessageRef: streamingMessageRef.current,
          streamingReasoningRef: streamingReasoningRef.current,
          streamingToolUsageRef: streamingToolUsageRef.current.length
        })
      }
      
      // Ensure text is always a string
      const finalText = typeof streamingMessageRef.current === 'string' 
        ? streamingMessageRef.current 
        : String(streamingMessageRef.current || '')
      
      // Clone tool_usage_details array to prevent mutation issues (same as streaming_complete)
      const toolUsageDetailsCopy = streamingToolUsageRef.current.length > 0
        ? [...streamingToolUsageRef.current]
        : undefined
      const paymentGatesCopy = streamingPaymentGatesRef.current.length > 0
        ? [...streamingPaymentGatesRef.current]
        : undefined
      const routingMetadataCopy = streamingRoutingMetadataRef.current
        ? { ...streamingRoutingMetadataRef.current }
        : undefined

      const reasoningAccum = (streamingReasoningRef.current || '').trim()
      const hasSubstance =
        finalText.trim().length > 0 ||
        !!toolUsageDetailsCopy?.length ||
        !!paymentGatesCopy?.length ||
        streamingHasReasoning ||
        reasoningAccum.length > 0

      if (!hasSubstance) {
        const wasAwaitingExternal = awaitingExternalAgentRef.current
        awaitingExternalAgentRef.current = false
        completionHandledRef.current = false
        clearStreamingTimeout()
        setIsStreaming(false)
        setStreamingMessage('')
        setStreamingHasReasoning(false)
        streamingMessageRef.current = ''
        streamingReasoningRef.current = ''
        streamingToolUsageRef.current = []
        streamingPaymentGatesRef.current = []
        streamingRawResponseRef.current = ''
        streamingRoutingMetadataRef.current = null
        streamingToolExecutingRef.current = null
        if (wasAwaitingExternal) {
          // awaiting_external_agent turn: the empty close is the designed
          // outcome — the user's message was delivered and the agent's reply
          // arrives later via the conversation WebSocket. Without this note
          // the optimistic "Thinking..." placeholder ChatWindow added on send
          // spins forever (there is no completion event to resolve it).
          // Replace it with an honest delivered/awaiting note. The note is
          // UI-only (not persisted): on reload the DB truth wins, and the
          // agent's real reply appends after it via the WebSocket.
          onMessageComplete({
            sender: 'agent',
            text: 'Delivered. This agent replies asynchronously — the response will appear here when it arrives.',
            timestamp: new Date(),
            metadata: {
              awaiting_external_agent: true,
              ephemeral_status: true,
            },
          } as Message)
          return
        }
        onError(
          'No response was received before the stream closed. If this happens right after a stack rebuild, wait for the database to finish starting, then try again.'
        )
        return
      }
      
      const finalMessage: Message = {
        sender: 'agent',
        text: finalText,
        timestamp: new Date(),
        reasoning: streamingReasoningRef.current || undefined,
        hasReasoning: streamingHasReasoning,
        tool_usage_details: toolUsageDetailsCopy,
        has_tool_usage: !!toolUsageDetailsCopy && toolUsageDetailsCopy.length > 0,
        payment_gates: paymentGatesCopy,
        raw_response: streamingRawResponseRef.current || undefined,
        debug_context: streamingDebugContextRef.current || undefined,
        // Include routing metadata but NOT toolExecuting - indicator should disappear when streaming ends
        metadata: routingMetadataCopy ? { routed_agent: routingMetadataCopy } : undefined
      }
      
      // Debug logging only for errors
      if (process.env.NODE_ENV === 'development' && !finalMessage.text) {
        console.warn('[STREAMING] Final message has no text content')
      }
      
      onMessageComplete(finalMessage)
      
      // Clear refs AFTER onMessageComplete to ensure data is passed
      setStreamingMessage('')
      setStreamingHasReasoning(false)
      setIsStreaming(false)
      streamingMessageRef.current = ''
      streamingReasoningRef.current = ''
      streamingToolUsageRef.current = []
      streamingPaymentGatesRef.current = []
      streamingRawResponseRef.current = ''
      streamingRoutingMetadataRef.current = null
      streamingToolExecutingRef.current = null
    } else if (data.type === 'session_ended') {
      // Session has been ended by the system (timeout, max_turns, agent action, etc.)
      // Stop streaming and notify the UI
      setIsStreaming(false)
      setIsAutoRetrying(false)

      if (onSessionEnded) {
        onSessionEnded({
          reason: data.reason || 'unknown',
          message: data.message || 'This conversation session has ended.',
          conversationId: data.conversation_id,
          code: data.code,
        })
      }

      // Log for debugging
      if (process.env.NODE_ENV === 'development') {
        console.log('[StreamingChatHandler] Session ended:', {
          reason: data.reason,
          code: data.code,
          conversationId: data.conversation_id,
        })
      }
    } else if (data.type === 'error') {
      if (completionHandledRef.current) {
        return
      }
      completionHandledRef.current = true
      // Clear the streaming timeout - error terminates streaming
      clearStreamingTimeout()

      const errorMessage = data.error || 'An error occurred during streaming'

      // Classify the error using enriched metadata from backend
      const classification = classifyStreamError(errorMessage, {
        category: data.category as StreamErrorCategory,
        error_type: data.error_type as StreamErrorType,
        retryable: data.retryable,
        retry_after: data.retry_after,
        user_action: data.user_action,
      })

      const currentAttempt = retryAttemptRef.current

      // Check if we should auto-retry
      if (
        classification.autoRetry &&
        currentAttempt < classification.maxAutoRetries &&
        onRetry
      ) {
        retryAttemptRef.current = currentAttempt + 1
        setCurrentRetryAttempt(currentAttempt + 1)
        setIsAutoRetrying(true)

        // Calculate delay (use backend suggestion or default exponential backoff)
        const delay = classification.retryAfter
          ? classification.retryAfter * 1000
          : Math.min(1000 * Math.pow(2, currentAttempt), 10000)

        console.log(
          `[StreamingChatHandler] Auto-retrying (attempt ${currentAttempt + 1}/${classification.maxAutoRetries}) in ${delay}ms:`,
          classification.category
        )

        // Clear any existing timeout
        if (autoRetryTimeoutRef.current) {
          clearTimeout(autoRetryTimeoutRef.current)
        }

        autoRetryTimeoutRef.current = setTimeout(async () => {
          setIsAutoRetrying(false)
          try {
            await onRetry()
          } catch (retryError) {
            console.error('[StreamingChatHandler] Auto-retry failed:', retryError)
            // If retry fails, fall through to error handling
            onError(errorMessage)
            if (onClassifiedError) {
              onClassifiedError({
                message: errorMessage,
                classification,
                retryAttempt: retryAttemptRef.current,
              })
            }
          }
        }, delay)

        return // Don't call error handlers yet, we're retrying
      }

      // Reset retry counter after exhausting retries or non-retryable error
      retryAttemptRef.current = 0
      setCurrentRetryAttempt(0)
      setIsStreaming(false)
      setIsAutoRetrying(false)
      setStreamingMessage('')
      setStreamingHasReasoning(false)
      streamingMessageRef.current = ''
      streamingReasoningRef.current = ''
      streamingRawResponseRef.current = ''
      streamingRoutingMetadataRef.current = null
      streamingToolExecutingRef.current = null

      // Call legacy error handler for backward compatibility
      onError(errorMessage)

      // Call enhanced error handler if provided
      if (onClassifiedError) {
        onClassifiedError({
          message: errorMessage,
          classification,
          retryAttempt: currentAttempt,
        })
      }

      // Log classification for debugging
      if (process.env.NODE_ENV === 'development') {
        console.log('[StreamingChatHandler] Error classified:', {
          message: errorMessage.substring(0, 100),
          category: classification.category,
          retryable: classification.retryable,
          autoRetry: classification.autoRetry,
          displayMode: classification.displayMode,
          attempt: currentAttempt,
        })
      }
    }
  }, [onMessageComplete, onStreamingUpdate, onError, onClassifiedError, onRetry, onSessionEnded, effectiveChatMode, setToolUsage, resetStreamingTimeout, clearStreamingTimeout, extractUICommand])

  /**
   * User-initiated stop. Finalizes whatever streamed so far as a completed
   * message flagged `metadata.stopped` (so the UI can show a "Stopped" state +
   * Retry) instead of discarding it, and marks the turn handled so the
   * AbortError the interrupted fetch is about to deliver as an `error` event is
   * swallowed (the error branch early-returns on completionHandledRef) — a
   * deliberate stop must not surface "the request was interrupted, please try
   * again" or trip auto-retry. Returns true when a partial was preserved, so
   * the caller knows whether it still needs to drop the bare placeholder.
   */
  const stopStreaming = useCallback((): boolean => {
    if (completionHandledRef.current) return false
    completionHandledRef.current = true
    clearStreamingTimeout()

    const finalText = (
      typeof streamingMessageRef.current === 'string'
        ? streamingMessageRef.current
        : String(streamingMessageRef.current || '')
    ).trim()
    const toolUsageDetailsCopy =
      streamingToolUsageRef.current.length > 0 ? [...streamingToolUsageRef.current] : undefined
    const reasoningAccum = (streamingReasoningRef.current || '').trim()
    const hasSubstance =
      finalText.length > 0 || !!toolUsageDetailsCopy?.length || streamingHasReasoning || reasoningAccum.length > 0

    if (hasSubstance) {
      onMessageComplete({
        sender: 'agent',
        text: finalText,
        timestamp: new Date(),
        reasoning: streamingReasoningRef.current || undefined,
        hasReasoning: streamingHasReasoning,
        tool_usage_details: toolUsageDetailsCopy,
        has_tool_usage: !!toolUsageDetailsCopy && toolUsageDetailsCopy.length > 0,
        // Marks the bubble as an interrupted partial; the message list reveals
        // a Retry affordance and a "Stopped" hint for stopped messages.
        metadata: { stopped: true },
      } as Message)
    }

    setIsStreaming(false)
    setStreamingMessage('')
    setStreamingHasReasoning(false)
    streamingMessageRef.current = ''
    streamingReasoningRef.current = ''
    streamingToolUsageRef.current = []
    streamingPaymentGatesRef.current = []
    streamingRawResponseRef.current = ''
    streamingRoutingMetadataRef.current = null
    streamingToolExecutingRef.current = null
    return hasSubstance
  }, [clearStreamingTimeout, onMessageComplete, streamingHasReasoning])

  const startStreaming = useCallback(() => {
    setIsStreaming(true)
    setStreamingMessage('')
    setStreamingHasReasoning(false)
    setCurrentRetryAttempt(0)
    setIsAutoRetrying(false)
    setTransientArtifact(null)
    completionHandledRef.current = false
    awaitingExternalAgentRef.current = false
    handledUICommandKeysRef.current = new Set()
    streamingMessageRef.current = ''
    streamingReasoningRef.current = ''
    retryAttemptRef.current = 0
    // Clear any pending auto-retry
    if (autoRetryTimeoutRef.current) {
      clearTimeout(autoRetryTimeoutRef.current)
      autoRetryTimeoutRef.current = null
    }
    // Start streaming timeout - will trigger error if no content received
    resetStreamingTimeout()
  }, [resetStreamingTimeout])

  // Cleanup on unmount
  React.useEffect(() => {
    return () => {
      if (autoRetryTimeoutRef.current) {
        clearTimeout(autoRetryTimeoutRef.current)
      }
      if (streamingTimeoutRef.current) {
        clearTimeout(streamingTimeoutRef.current)
      }
    }
  }, [])

  return {
    streamingMessage,
    streamingHasReasoning,
    isStreaming,
    isAutoRetrying,
    currentRetryAttempt,
    transientArtifact,
    handleStreamingResponse,
    startStreaming,
    stopStreaming
  }
} 