import React, { useEffect, useState } from 'react'
import { createConversation, getConversationsByAgent, getMessages } from '../api'
import { Message } from '../types/chat'


interface ConversationHandlerProps {
  agentId?: number
  conversationSlug?: string
  useConversations: boolean
  effectiveChatMode: string
  loading: boolean
  autoCreateConversation?: boolean
  onConversationCreated: (conversationSlug: string) => void
  onConversationInitError?: (errorMessage: string) => void
  onMessagesLoaded: (messages: Message[]) => void
  onNewConversation: (isNew: boolean) => void
}

export const useConversationHandler = ({
  agentId,
  conversationSlug,
  useConversations,
  effectiveChatMode,
  loading,
  autoCreateConversation = true,
  onConversationCreated,
  onConversationInitError,
  onMessagesLoaded,
  onNewConversation
}: ConversationHandlerProps) => {
  const [currentConversationSlug, setCurrentConversationSlug] = useState<string | null>(conversationSlug || null)
  const [isNewConversation, setIsNewConversation] = useState(false)
  const [hasLoadedHistory, setHasLoadedHistory] = useState(false)
  const [hasInitializedConversation, setHasInitializedConversation] = useState(false)

  // Load conversation history when conversationSlug changes
  useEffect(() => {
    if (effectiveChatMode === 'agent' && useConversations && currentConversationSlug && !loading && !hasLoadedHistory) {
      const loadConversationHistory = async () => {
        try {

          const conversationMessages = await getMessages(currentConversationSlug)

          // Filter out internal system messages that shouldn't be shown to users
          const visibleMessages = conversationMessages.filter((msg: any) => {
            const metadata = msg.metadata || {}
            // Hide context reset summary messages (internal context management)
            if (metadata.context_reset_summary) {
              return false
            }
            return true
          })

          const formattedMessages = visibleMessages.map((msg: any) => {
            let messageContent = msg.content
            if (typeof messageContent === 'object') {
              if (messageContent && typeof messageContent === 'object' && 'content' in messageContent) {
                messageContent = (messageContent as any).content
              } else if (messageContent && typeof messageContent === 'object') {
                messageContent = JSON.stringify(messageContent)
              }
            }

            const thinkMatch = messageContent.match(/<think>([\s\S]*?)<\/think>/i)
            let finalText = messageContent
            let reasoning = msg.reasoning || ''
            let hasReasoning = !!msg.reasoning

            if (thinkMatch) {
              reasoning = thinkMatch[1].trim()
              finalText = messageContent.replace(thinkMatch[0], '').trim()
            }

            // PRESERVE ALL MESSAGE FIELDS including metadata and tool_usage_details
            // tool_usage_details can be at top level (from API) or in metadata (legacy)
            const toolUsageDetails = (msg as any).tool_usage_details || msg.metadata?.tool_usage_details
            // Extract tool execution log from metadata (preserved during streaming completion)
            const toolExecutionLog = msg.metadata?.toolExecutionLog

            return {
              // Preserve true sender semantics (system/user/agent).
              // Backend message DTOs include `sender`/`sender_info`; do not coerce system prompts into "agent".
              sender:
                msg.sender === 'system' ||
                msg.role === 'system' ||
                msg.sender_info?.type === 'system'
                  ? 'system'
                  : msg.role === 'user' || msg.sender === 'user' || msg.sender_info?.type === 'user'
                    ? 'user'
                    : 'agent',
              text: finalText,
              timestamp: new Date(msg.created_at),
              content_type: 'text',
              reasoning: reasoning,
              hasReasoning: hasReasoning,
              // Preserve metadata with tool_usage_details and toolExecutionLog
              metadata: msg.metadata,
              tool_usage_details: toolUsageDetails,  // From top level or metadata
              has_tool_usage: !!toolUsageDetails && toolUsageDetails.length > 0,  // Proper boolean flag
              toolUsage: msg.metadata?.tool_usage, // Legacy format
              reasoning_details: (msg as any).reasoning_details || msg.metadata?.reasoning_details,
              raw_response: (msg as any).raw_response || msg.metadata?.raw_response,
              debug_context: msg.metadata?.debug_context,
              // Message ID for proper history linking
              id: (msg as any).id,
              // Sender info for dynamic labeling
              sender_info: msg.sender_info || (msg.sender_id && msg.sender_type ? {
                type: msg.sender_type,
                id: msg.sender_id,
                name: msg.sender_type === 'agent' ? msg.agent_name : msg.username,
                display_name: msg.sender_type === 'agent' ? msg.agent_name : 'You'
              } : undefined)
            }
          })

          onMessagesLoaded(formattedMessages)
          setHasLoadedHistory(true)
        } catch (error) {
          console.error('Error loading conversation history:', error)
        }
      }

      loadConversationHistory()
    }
  }, [currentConversationSlug, useConversations, loading, effectiveChatMode, hasLoadedHistory, onMessagesLoaded])

  // Reset history flag when conversation slug changes
  useEffect(() => {
    setHasLoadedHistory(false)
  }, [currentConversationSlug])

  // Reset initialization flag when agent changes
  useEffect(() => {
    setHasInitializedConversation(false)
  }, [agentId])

  // Initialize conversation for agent mode if needed
  useEffect(() => {
    if (!autoCreateConversation) return
    if (effectiveChatMode === 'agent' && useConversations && agentId && !currentConversationSlug && !loading && !hasInitializedConversation) {
      const initializeConversation = async () => {
        try {
          // Resume before creating. Creating a fresh conversation on every
          // page load litters the DB with empty orphan rows AND breaks
          // continuity for asynchronous agents (pull-style external agents
          // reply out-of-band — if each visit binds to a brand-new
          // conversation, their replies land in threads the user can no
          // longer see from the chat page). Reuse the most recent active
          // conversation with this agent; create only when none exists.
          // Explicit "new conversation" actions still create fresh ones.
          //
          // mine:true scopes the lookup to THIS user's own conversations.
          // Without it the by-agent list is ecosystem-wide, so in a
          // multi-member ecosystem resume could bind a member's chat page
          // to another member's most recent thread with the same agent —
          // a privacy leak. "Resume" must only ever resume your own.
          try {
            const existing = await getConversationsByAgent(agentId, { limit: 5, mine: true })
            const resumable = (existing || []).find(
              (c) => c?.slug && (c.status === 'active' || !c.status)
            )
            if (resumable?.slug) {
              console.log('Resuming conversation with slug:', resumable.slug)
              setCurrentConversationSlug(resumable.slug)
              onConversationCreated(resumable.slug)
              setIsNewConversation(false)
              onNewConversation(false)
              setHasInitializedConversation(true)
              return
            }
          } catch (resumeError) {
            // Resume is best-effort — fall through to create.
            console.warn('Could not check for resumable conversations:', resumeError)
          }

          console.log('Initializing conversation for agent:', agentId)
          const newConversation = await createConversation({
            agent_id: agentId,
            title: `Chat with Agent ${agentId}`
          })
          console.log('Created conversation with slug:', newConversation.slug)
          setCurrentConversationSlug(newConversation.slug)
          onConversationCreated(newConversation.slug)
          setIsNewConversation(true)
          onNewConversation(true)
          setHasInitializedConversation(true)
        } catch (error: any) {
          console.error('Error creating conversation:', error)
          const msg =
            error?.response?.data?.detail ||
            error?.message ||
            'Failed to start chat session'
          onConversationInitError?.(String(msg))
          // Prevent noisy retry loops on hard failures (e.g., 400 from backend).
          setHasInitializedConversation(true)
        }
      }
      initializeConversation()
    }
  }, [autoCreateConversation, effectiveChatMode, useConversations, agentId, currentConversationSlug, loading, onConversationCreated, onNewConversation, hasInitializedConversation])

  // Update conversation slug when prop changes
  useEffect(() => {
    if (conversationSlug && conversationSlug !== currentConversationSlug) {
      setCurrentConversationSlug(conversationSlug)
      setIsNewConversation(false)
      onNewConversation(false)
    }
  }, [conversationSlug, currentConversationSlug, onNewConversation])

  return {
    currentConversationSlug,
    isNewConversation,
    setCurrentConversationSlug
  }
}
