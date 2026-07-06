import React, { useEffect, useMemo, useRef, useState } from 'react'
import SendIcon from '@mui/icons-material/Send'
import {
  Alert,
  Box,
  CircularProgress,
  IconButton,
  Paper,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { ConversationDetailResponse, ConversationParticipant, Message, sendMessage } from '../../api'
import { GameTextField } from '../game'
import GameChatContainer from '../game-chat/GameChatContainer'
import type { AgentInfo as GameChatAgentInfo } from '../game-chat/GameAgentHeader'
import AgentMessageBubble, { AgentInfo } from './AgentMessageBubble'
import ConversationPhaseIndicator from './ConversationPhaseIndicator'
import OrchestratorDecisionCard, { OrchestratorDecision } from './OrchestratorDecisionCard'
import ParticipantPanel, { ConversationRules, ConversationState, Participant } from './ParticipantPanel'


export interface MultiAgentConversationViewProps {
  conversation: ConversationDetailResponse
  messages: Message[]
  onSendMessage?: (message: string) => void
  loading?: boolean
  error?: string | null
  /** When true, render the composer so the viewer can post into the room. */
  canSend?: boolean
  /** Route slug used to address posts — the /details payload omits `slug`. */
  conversationSlug?: string
}

// Color palette for agents
const AGENT_COLORS = [
  '#1976d2', '#2e7d32', '#ed6c02', '#9c27b0', '#d32f2f',
  '#0288d1', '#f57c00', '#5e35b1', '#00897b', '#c62828'
]

const getAgentColor = (agentId: number): string => {
  return AGENT_COLORS[agentId % AGENT_COLORS.length]
}

const MultiAgentConversationView: React.FC<MultiAgentConversationViewProps> = ({
  conversation,
  messages: initialMessages,
  onSendMessage,
  loading = false,
  error = null,
  canSend = false,
  conversationSlug
}) => {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const messagesEndRef = useRef<HTMLDivElement>(null)

  const [currentPhase, setCurrentPhase] = useState<string | null>(null)

  // Live, mutable transcript. Seeded from the server-loaded window the parent
  // passes in, then appended to from the per-conversation WebSocket and the
  // viewer's own posts. The parent only fetches the initial window, so all
  // real-time arrivals are owned here.
  const [messages, setMessages] = useState<Message[]>(initialMessages)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState<string | null>(null)

  // Re-seed when switching to a different conversation (the array identity from
  // the parent is otherwise stable; we deliberately ignore in-place changes so
  // live arrivals are not clobbered).
  useEffect(() => {
    setMessages(initialMessages)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conversation.id])

  // Live message stream: subscribe to /api/ws/conversations/{id} so messages
  // from other participants (other humans, agents responding asynchronously)
  // append in real time. Mirrors the proven useGameChat subscription, but keeps
  // the raw API Message shape this view renders. Dedupe by backend id and
  // reconcile our optimistic (negative-id) user echo against its persisted row.
  useEffect(() => {
    const convId = conversation.id
    if (!convId) return
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const url = `${proto}//${window.location.host}/api/ws/conversations/${convId}`
    let ws: WebSocket | null = null
    try {
      ws = new WebSocket(url)
    } catch {
      return
    }
    ws.onmessage = (ev) => {
      try {
        const data = JSON.parse(ev.data)
        if (data.type !== 'message' || !data.payload) return
        const p = data.payload as any
        setMessages((prev) => {
          if (prev.some((m) => m.id === p.id)) return prev
          const incoming: Message = {
            id: p.id,
            conversation_id: p.conversation_id ?? convId,
            role: p.role,
            content: p.content,
            created_at: p.created_at || new Date().toISOString(),
            sender: p.sender,
            sender_id: p.sender_id ?? undefined,
            sender_type: p.sender_type,
            source_agent_id: p.source_agent_id ?? undefined,
            metadata: { ...(p.message_metadata || {}), message_id: p.id, live_arrival: true }
          }
          const isUser = p.sender === 'user' || p.role === 'user' || p.sender_type === 'user'
          if (isUser) {
            const tempIdx = prev.findIndex(
              (m) =>
                m.id < 0 &&
                (m.sender === 'user' || m.role === 'user') &&
                (m.content || '').trim() === (p.content || '').trim()
            )
            if (tempIdx >= 0) {
              const next = [...prev]
              next[tempIdx] = { ...next[tempIdx], ...incoming }
              return next
            }
          }
          return [...prev, incoming]
        })
      } catch {
        /* ignore malformed frames */
      }
    }
    ws.onerror = () => {
      /* non-fatal; a route remount (conversation.id change) re-establishes */
    }
    return () => {
      try {
        ws?.close()
      } catch {
        /* noop */
      }
    }
  }, [conversation.id])

  const handleSendMessage = async () => {
    const text = draft.trim()
    if (!text || sending) return
    // The conversation /details payload doesn't carry a slug, so the route
    // param (passed from the page) is the reliable address to post to.
    const convSlug = conversationSlug || (conversation as { slug?: string }).slug
    if (!convSlug) {
      setSendError('This conversation has no address to post to.')
      return
    }
    setSendError(null)
    setSending(true)
    // Optimistic echo with a temporary negative id; the WS replay reconciles it.
    const tempId = -Date.now()
    const optimistic: Message = {
      id: tempId,
      conversation_id: conversation.id,
      role: 'user',
      content: text,
      created_at: new Date().toISOString(),
      sender: 'user',
      sender_type: 'user',
      metadata: { optimistic_self: true }
    }
    setMessages((prev) => [...prev, optimistic])
    setDraft('')
    try {
      // Non-streaming post: creates the user row, runs the group's turn
      // (orchestration), and the backend broadcasts every persisted row to the
      // WS above. We also append the returned reply directly so the room still
      // updates if the WS is unavailable (deduped by id).
      const resp = await sendMessage(convSlug, { role: 'user', content: text })
      const respId = (resp as Message | undefined)?.id
      if (respId != null) {
        setMessages((prev) => (prev.some((m) => m.id === respId) ? prev : [...prev, resp as Message]))
      }
      onSendMessage?.(text)
    } catch (e: any) {
      setSendError(e?.response?.data?.detail || e?.message || 'Failed to send message')
    } finally {
      setSending(false)
    }
  }

  // Extract conversation type and orchestration mode
  const conversationType = conversation.conversation_type || 'user-agent'
  const orchestrationMode = conversation.orchestration_mode || 'supervised'
  const isMultiAgent = ['supervised-group', 'network-group', 'mixed-group', 'agent-agent'].includes(conversationType)

  // Build a map of agent IDs to names from messages
  const agentNameMap = useMemo(() => {
    const map = new Map<number, string>()
    
    // Add the main conversation agent
    if (conversation.agent?.id && conversation.agent?.name) {
      map.set(conversation.agent.id, conversation.agent.name)
    }
    
    // Extract agent names from messages
    messages.forEach((msg) => {
      if (msg.source_agent?.id && msg.source_agent?.name) {
        map.set(msg.source_agent.id, msg.source_agent.name)
      }
      if (msg.target_agent?.id && msg.target_agent?.name) {
        map.set(msg.target_agent.id, msg.target_agent.name)
      }
      // Also check sender_id with sender as name
      if (msg.sender_id && msg.sender && msg.sender !== 'Agent' && msg.sender !== 'agent') {
        if (!map.has(msg.sender_id)) {
          map.set(msg.sender_id, msg.sender)
        }
      }
    })
    
    return map
  }, [conversation.agent, messages])

  // Convert participants to Participant format, enriching with agent names
  const participants: Participant[] = useMemo(() => {
    const mainAgentJobNames =
      (conversation.agent as any)?.job_stack?.map((j: any) => j.job_display_name || j.job_slug).filter(Boolean) || []

    // If we have participants, use them
    if (conversation.participants && conversation.participants.length > 0) {
      return conversation.participants.map((p: any) => {
        // Count messages from this participant
        const messageCount = messages.filter(
          (m) => m.sender_id === p.id || m.source_agent_id === p.id
        ).length

        // Try to get the actual name
        const actualName = p.name || agentNameMap.get(p.id) || `Agent ${p.id}`

        return {
          id: p.id,
          type: p.type || 'agent',
          name: actualName,
          role: p.role || p.persona,
          expertise: p.expertise,
          color: getAgentColor(p.id),
          icon: actualName[0]?.toUpperCase(),
          isActive: false,
          messageCount,
          capabilities: p.id === conversation.agent?.id ? mainAgentJobNames : undefined
        }
      })
    }

    // Fallback: build participants from messages
    const participantMap = new Map<string, Participant>()
    
    // Add main conversation agent
    if (conversation.agent?.id) {
      const key = `agent-${conversation.agent.id}`
      participantMap.set(key, {
        id: conversation.agent.id,
        type: 'agent',
        name: conversation.agent.name || 'Agent',
        role: conversation.agent.persona || conversation.agent.role,
        color: getAgentColor(conversation.agent.id),
        icon: (conversation.agent.name || 'A')[0]?.toUpperCase(),
        isActive: false,
        messageCount: 0,
        capabilities: mainAgentJobNames
      })
    }

    // Build from messages
    messages.forEach((msg) => {
      if (msg.source_agent?.id) {
        const key = `agent-${msg.source_agent.id}`
        if (!participantMap.has(key)) {
          participantMap.set(key, {
            id: msg.source_agent.id,
            type: 'agent',
            name: msg.source_agent.name || agentNameMap.get(msg.source_agent.id) || 'Agent',
            color: getAgentColor(msg.source_agent.id),
            icon: (msg.source_agent.name || 'A')[0]?.toUpperCase(),
            isActive: false,
            messageCount: 0
          })
        }
        const p = participantMap.get(key)!
        p.messageCount = (p.messageCount || 0) + 1
      } else if (msg.sender_id && msg.sender_type === 'agent') {
        const key = `agent-${msg.sender_id}`
        if (!participantMap.has(key)) {
          participantMap.set(key, {
            id: msg.sender_id,
            type: 'agent',
            name: agentNameMap.get(msg.sender_id) || msg.sender || 'Agent',
            color: getAgentColor(msg.sender_id),
            icon: (agentNameMap.get(msg.sender_id) || msg.sender || 'A')[0]?.toUpperCase(),
            isActive: false,
            messageCount: 0
          })
        }
        const p = participantMap.get(key)!
        p.messageCount = (p.messageCount || 0) + 1
      }
    })

    return Array.from(participantMap.values())
  }, [conversation.participants, conversation.agent, messages, agentNameMap])

  // Extract conversation rules from metadata
  const conversationRules: ConversationRules | undefined = useMemo(() => {
    const metadata = conversation.conversation_metadata as any
    return metadata?.conversation_rules || conversation.conversation_rules
  }, [conversation])

  // Determine current state (phase, turn, next speaker)
  const currentState: ConversationState = useMemo(() => {
    // Get latest orchestrator decision from messages
    const latestOrchestratorMsg = [...messages]
      .reverse()
      .find((m) => m.metadata?.agent_metadata?.routing_decision || m.metadata?.routing_decision)

    const agentMetadata = latestOrchestratorMsg?.metadata?.agent_metadata || latestOrchestratorMsg?.metadata || {}

    // Extract next speaker ID
    const nextSpeakerId = agentMetadata.next_speaker || conversation.active_participant_id

    // Find next speaker participant
    const nextSpeaker = nextSpeakerId
      ? participants.find((p) => p.id === nextSpeakerId)
      : undefined

    // Extract phase and turn
    const phase = agentMetadata.phase || currentPhase
    const turnCount = messages.length
    const maxTurns = conversationRules?.max_turns || 20

    return {
      phase,
      turnCount,
      maxTurns,
      nextSpeaker,
      status: conversation.status
    }
  }, [messages, participants, conversation, conversationRules, currentPhase])

  // Update participant active status based on next speaker
  const participantsWithStatus = useMemo(() => {
    return participants.map((p) => ({
      ...p,
      isActive: currentState.nextSpeaker?.id === p.id
    }))
  }, [participants, currentState.nextSpeaker])

  // Group messages by phase
  const messagesByPhase = useMemo(() => {
    const phases: { [key: string]: Message[] } = { '': [] }
    let lastPhase = ''

    messages.forEach((msg) => {
      const msgPhase = msg.metadata?.agent_metadata?.phase || msg.metadata?.phase || ''
      
      if (msgPhase && msgPhase !== lastPhase) {
        lastPhase = msgPhase
        if (!phases[msgPhase]) phases[msgPhase] = []
      }

      phases[lastPhase].push(msg)
    })

    return phases
  }, [messages])

  // Scroll to bottom when new messages arrive
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  // Helper: Check if message is orchestrator decision
  const isOrchestratorMessage = (msg: Message): boolean => {
    return !!(
      msg.sender_type === 'agent' &&
      (msg.metadata?.agent_metadata?.routing_decision ||
        msg.metadata?.routing_decision ||
        msg.sender === 'Orchestrator' ||
        msg.sender === 'orchestrator')
    )
  }

  // Helper: Extract orchestrator decision from message
  const getOrchestratorDecision = (msg: Message): OrchestratorDecision | null => {
    if (!isOrchestratorMessage(msg)) return null

    const agentMetadata = msg.metadata?.agent_metadata || msg.metadata || {}
    const nextSpeakerId = agentMetadata.next_speaker || agentMetadata.next_agent_id

    return {
      nextSpeaker: nextSpeakerId
        ? participants.find((p) => p.id === nextSpeakerId)
        : undefined,
      reasoning: agentMetadata.reasoning || msg.content,
      confidence: agentMetadata.confidence,
      phase: agentMetadata.phase,
      turnCount: messages.indexOf(msg) + 1,
      maxTurns: conversationRules?.max_turns || 20,
      status: agentMetadata.routing_decision || 'routing',
      metadata: agentMetadata
    }
  }

  // Helper: Get agent info for message
  const getAgentInfo = (msg: Message): AgentInfo | undefined => {
    // Priority 1: sender_info from backend (most reliable - already resolved)
    const senderInfo = (msg as any).sender_info
    if (senderInfo?.id && senderInfo?.type === 'agent') {
      const participant = participants.find((p) => p.id === senderInfo.id)
      return {
        id: senderInfo.id,
        name: senderInfo.display_name || senderInfo.name || participant?.name || 'Agent',
        role: participant?.role,
        expertise: participant?.expertise,
        color: participant?.color || getAgentColor(senderInfo.id)
      }
    }
    
    // Priority 2: source_agent (for agent-agent conversations)
    if (msg.source_agent?.id) {
      const participant = participants.find((p) => p.id === msg.source_agent?.id)
      return {
        id: msg.source_agent.id,
        name: msg.source_agent.name || participant?.name || agentNameMap.get(msg.source_agent.id) || 'Agent',
        role: participant?.role,
        expertise: participant?.expertise,
        color: participant?.color || getAgentColor(msg.source_agent.id)
      }
    }
    
    // Priority 3: Check message metadata for agent info
    const metadata = msg.metadata || {}
    if (metadata.source_agent_name) {
      const agentId = metadata.source_agent_id || msg.sender_id
      const participant = agentId ? participants.find((p) => p.id === agentId) : undefined
      return {
        id: agentId || 0,
        name: metadata.source_agent_name,
        role: participant?.role,
        expertise: participant?.expertise,
        color: participant?.color || getAgentColor(agentId || 0)
      }
    }
    
    // Priority 4: sender_id with participant lookup
    if (msg.sender_id) {
      const participant = participants.find((p) => p.id === msg.sender_id)
      return {
        id: msg.sender_id,
        name: participant?.name || agentNameMap.get(msg.sender_id) || msg.sender || 'Agent',
        role: participant?.role,
        expertise: participant?.expertise,
        color: participant?.color || getAgentColor(msg.sender_id)
      }
    }
    
    // Priority 5: System message
    if (msg.sender === 'system' || msg.role === 'system') {
      return {
        id: 0,
        name: 'System',
        role: 'System Message',
        color: '#ff9800'
      }
    }
    
    return undefined
  }

  // Helper: Get target agent info
  const getTargetAgentInfo = (msg: Message): AgentInfo | undefined => {
    if (!msg.target_agent_id) return undefined

    return {
      id: msg.target_agent_id,
      name: msg.target_agent?.name || 'Agent',
      role: participants.find((p) => p.id === msg.target_agent_id)?.role,
      color: getAgentColor(msg.target_agent_id)
    }
  }

  // Resolve a uniform sender descriptor for ANY row — human, system, or agent.
  // getAgentInfo() alone mislabels humans (its sender_id branch is type-blind),
  // so route by sender kind first and only fall through to agent resolution.
  const resolveSender = (msg: Message): AgentInfo | undefined => {
    const isSystem = msg.sender === 'system' || msg.role === 'system' || msg.sender_type === 'system'
    if (isSystem) {
      return { id: 0, name: 'System', role: 'System', color: '#ff9800', icon: 'S' }
    }
    const isHuman = msg.sender === 'user' || msg.role === 'user' || msg.sender_type === 'user'
    if (isHuman) {
      const conv = conversation as any
      const displayName: string =
        (msg as any).sender_info?.display_name ||
        (msg.metadata?.optimistic_self ? 'You' : null) ||
        (msg.sender_id && conv.created_by_user_id === msg.sender_id ? conv.created_by_username : null) ||
        'Member'
      return {
        id: msg.sender_id || 0,
        name: displayName,
        role: 'Human',
        color: '#1565c0',
        icon: (String(displayName)[0] || 'U').toUpperCase()
      }
    }
    return getAgentInfo(msg)
  }

  // Render error state
  if (error) {
    return (
      <Box sx={{ p: 3 }}>
        <Alert severity="error">{error}</Alert>
      </Box>
    )
  }

  // Render loading state
  if (loading && messages.length === 0) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: 400 }}>
        <CircularProgress />
      </Box>
    )
  }

  // Render single-agent conversation through the shared game-chat shell
  if (!isMultiAgent) {
    const agentInfo: GameChatAgentInfo = {
      id: conversation.agent_id,
      slug: String((conversation.agent as any)?.slug || conversation.agent_id),
      name: conversation.agent?.name || 'Agent',
      display_name: (conversation.agent as any)?.display_name || conversation.agent?.name || 'Agent',
      avatar_url: (conversation.agent as any)?.avatar_url,
      public_description: (conversation.agent as any)?.description || (conversation.agent as any)?.persona,
      job_stack: (conversation.agent as any)?.job_stack,
    }

    return (
      <GameChatContainer
        key={`multi-agent-single-${conversation.id}`}
        agentId={conversation.agent_id}
        agent={agentInfo}
        ecosystemId={conversation.ecosystem_id}
        ecosystemSlug={(conversation as any)?.ecosystem?.slug}
        initialConversationId={conversation.id}
        surface="conversation-view"
        presentationMode="text"
        conversationBinding="resumeById"
        featureFlags={{ curator: true, artifacts: true, toolDialogs: true }}
        height="100%"
      />
    )
  }

  // Render multi-agent conversation
  return (
    <Box
      sx={{
        display: 'grid',
        gridTemplateColumns: isMobile ? '1fr' : '1fr 320px',
        height: '100vh',
        overflow: 'hidden',
        gap: isMobile ? 0 : 2
      }}
    >
      {/* Main Content Area */}
      <Box
        sx={{
          display: 'flex',
          flexDirection: 'column',
          overflow: 'hidden',
          minWidth: 0 // Prevent grid blowout
        }}
      >
        {/* Header */}
        <Paper
          sx={{
            p: 2,
            borderBottom: 1,
            borderColor: 'divider',
            borderRadius: 0
          }}
          elevation={0}
        >
          <Typography variant="h5" fontWeight="bold">
            {conversation.display_name || conversation.title}
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, mt: 1, flexWrap: 'wrap' }}>
            <Typography variant="body2" color="text.secondary">
              {conversationType} • {orchestrationMode}
            </Typography>
            {currentState.turnCount !== undefined && currentState.maxTurns !== undefined && (
              <Typography variant="body2" color="text.secondary">
                • Turn {currentState.turnCount}/{currentState.maxTurns}
              </Typography>
            )}
            {currentState.phase && (
              <Typography variant="body2" color="text.secondary">
                • {currentState.phase}
              </Typography>
            )}
          </Box>
        </Paper>

        {/* Messages Timeline */}
        <Box
          sx={{
            flexGrow: 1,
            overflow: 'auto',
            p: 3,
            pl: 4 // Extra space for swim lanes
          }}
        >
          {Object.entries(messagesByPhase).map(([phase, phaseMessages]) => (
            <Box key={phase || 'no-phase'}>
              {/* Phase Indicator */}
              {phase && <ConversationPhaseIndicator phase={phase} />}

              {/* Messages in this phase */}
              {phaseMessages.map((message) => {
                // Check if this is an orchestrator decision
                if (isOrchestratorMessage(message)) {
                  const decision = getOrchestratorDecision(message)
                  if (decision) {
                    return (
                      <OrchestratorDecisionCard
                        key={message.id}
                        decision={decision}
                        timestamp={message.created_at}
                        conversationType={conversationType}
                      />
                    )
                  }
                }

                // Regular agent message
                return (
                  <AgentMessageBubble
                    key={message.id}
                    message={message}
                    senderAgent={resolveSender(message)}
                    targetAgent={getTargetAgentInfo(message)}
                    showSwimLane={true}
                    showMetadata={true}
                  />
                )
              })}
            </Box>
          ))}

          {/* Scroll anchor */}
          <div ref={messagesEndRef} />
        </Box>

        {/* Composer — post into the shared room. Agents respond per the
            conversation's orchestration; their replies arrive over the WS. */}
        <Paper
          sx={{
            p: 2,
            borderTop: 1,
            borderColor: 'divider',
            borderRadius: 0
          }}
          elevation={3}
        >
          {canSend ? (
            <>
              {sendError && (
                <Alert severity="error" sx={{ mb: 1 }} onClose={() => setSendError(null)}>
                  {sendError}
                </Alert>
              )}
              <Box sx={{ display: 'flex', gap: 1, alignItems: 'flex-end' }}>
                <GameTextField
                  fullWidth
                  multiline
                  maxRows={4}
                  placeholder="Message the room…"
                  value={draft}
                  onChange={(e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
                    setDraft(e.target.value)
                  }
                  onKeyDown={(e: React.KeyboardEvent<HTMLDivElement>) => {
                    if (e.key === 'Enter' && !e.shiftKey) {
                      e.preventDefault()
                      void handleSendMessage()
                    }
                  }}
                  disabled={sending}
                />
                <IconButton
                  color="primary"
                  onClick={() => void handleSendMessage()}
                  disabled={sending || !draft.trim()}
                  aria-label="Send message"
                  sx={{ mb: 0.5 }}
                >
                  {sending ? <CircularProgress size={20} /> : <SendIcon />}
                </IconButton>
              </Box>
            </>
          ) : (
            <Typography variant="body2" color="text.secondary" align="center">
              You don&apos;t have permission to post in this conversation.
            </Typography>
          )}
        </Paper>
      </Box>

      {/* Participant Panel (Desktop only, Mobile uses FAB) */}
      {!isMobile && (
        <ParticipantPanel
          participants={participantsWithStatus}
          currentState={currentState}
          conversationRules={conversationRules}
          conversationType={conversationType}
          orchestrationMode={orchestrationMode}
        />
      )}

      {/* Participant Panel (Mobile FAB + Drawer) */}
      {isMobile && (
        <ParticipantPanel
          participants={participantsWithStatus}
          currentState={currentState}
          conversationRules={conversationRules}
          conversationType={conversationType}
          orchestrationMode={orchestrationMode}
        />
      )}
    </Box>
  )
}

export default MultiAgentConversationView

