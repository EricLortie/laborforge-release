import React, { useCallback, useEffect, useMemo, useState } from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import {
  Box,
  Stack,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { useMutation } from '@tanstack/react-query'
import { createPublicConversation } from '../../api'
import { usePublicSidebarChat } from '../../contexts/PublicSidebarChatContext'
import {
  useContentAgents,
  type ContentAgentEntry,
  type ContentAgentPayload,
  type ContentAgentRole,
} from '../../hooks/useContentAgents'
import { useGuestSession } from '../../hooks/useGuestSession'
import VoiceChatBubble from '../chat-bubble/VoiceChatBubble'
import { SafeAvatar } from '../common/SafeAvatar'
import { GameAlert, GameButton, GameCard } from '../game'
import { GameChatContainer } from '../game-chat'
import { GameErrorAlert } from '../game-chat/GameErrorAlert'
import { useSession } from '../SessionManager'

// Target picker values mirror the server's role discriminator —
// `'author' | 'primary' | 'admin'`. Defined upstream so the type and
// the runtime values stay in sync.
type ChatTarget = ContentAgentRole

// Local alias so existing code that referenced `PublicAgent` keeps
// reading; the canonical type is the hook's response item.
type PublicAgent = ContentAgentPayload

interface ConversationResponse {
  conversation_id: number
  agent_id: number
  agent_name: string
  ecosystem_id: number
  ws_url?: string
}

export interface AuthorAgentInfo {
  id: number
  slug: string
  name: string
  display_name?: string | null
  avatar_url?: string | null
  chat_policy?: string | null
  chat_enabled?: boolean
  can_chat?: boolean
  chat_unavailable_reason?: string | null
}

export interface ContentSummary {
  title: string
  one_liner?: string | null
  summary: string
}

export interface PublicContentChatSidebarProps {
  ecosystemSlug: string
  contentId: number
  contentTitle: string
  authorAgent?: AuthorAgentInfo | null
  contentSummary?: ContentSummary | null
}

export function PublicContentChatSidebar({ ecosystemSlug, contentId, contentTitle, authorAgent, contentSummary }: PublicContentChatSidebarProps) {
  const theme = useTheme()
  // Threshold matches PublicContentViewPage's grid breakpoint: xs/sm show the
  // compact "open global chat" card, md+ unlock the full sidebar (agent
  // selector + text chat + voice). Was `down('lg')`, which left landscape
  // tablets and small laptops in mobile-only mode despite having room.
  const isMobile = useMediaQuery(theme.breakpoints.down('md'))
  const { openChat: openGlobalChat } = usePublicSidebarChat()
  const { isAuthenticated, user } = useSession()
  const { displayName: guestDisplayName, shortId: guestShortId, trackConversation } = useGuestSession()

  // `target` defaults are now driven entirely by what the server
  // returns — `results[0]` is the highest-priority chattable agent for
  // this content. Until the query resolves we lean on the initial
  // `authorAgent` prop as a hint so the picker doesn't flicker.
  const [target, setTarget] = useState<ChatTarget>(authorAgent?.can_chat ? 'author' : 'primary')
  const [hasManualTargetSelection, setHasManualTargetSelection] = useState(false)

  const [conversationId, setConversationId] = useState<number | null>(null)
  const [conversationEcosystemId, setConversationEcosystemId] = useState<number | null>(null)
  // Prevent auto-init from spamming retries after an error (which can trigger rate limits + flicker)
  const [error, setError] = useState<string | null>(null)
  const [rateLimitWarning, setRateLimitWarning] = useState<string | null>(null)

  // Single server-canonical query for the ordered agent list. Replaces
  // the previous 4-query waterfall + auto-select effect. The server
  // returns roles in `author > primary > admin` order with dedup
  // applied and visibility filters honored.
  const { data: contentAgents } = useContentAgents(contentId)

  const agentByRole = useMemo(() => {
    const map: Partial<Record<ChatTarget, ContentAgentEntry>> = {}
    for (const entry of contentAgents?.results ?? []) {
      // The server already dedups; if we see a role twice (shouldn't
      // happen) keep the first.
      if (!map[entry.role]) {
        map[entry.role] = entry
      }
    }
    return map
  }, [contentAgents])

  const selectedAgent: PublicAgent | undefined = agentByRole[target]?.agent

  // Once the server response lands, snap `target` to whichever role is
  // actually first in the results list if the user hasn't manually
  // picked. This is the only place that mutates `target` from data —
  // there's no per-query waterfall flicker anymore.
  useEffect(() => {
    if (hasManualTargetSelection) return
    const firstRole = contentAgents?.results?.[0]?.role
    if (firstRole && firstRole !== target) {
      setTarget(firstRole)
    }
  }, [contentAgents, hasManualTargetSelection, target])

  const selectedAgentName = selectedAgent?.display_name || selectedAgent?.name || 'Agent'
  const userDisplayName = isAuthenticated ? (user?.first_name || user?.username || 'You') : guestDisplayName
  const viewerKey = isAuthenticated
    ? `u:${user?.id || 'unknown'}`
    : `g:${guestShortId || 'anon'}`

  const storageKey = useMemo(() => {
    const agentId = selectedAgent?.id
    if (!agentId) return null
    return `lf_public_content_sidebar_chat:${viewerKey}:${ecosystemSlug}:${contentId}:${agentId}`
  }, [selectedAgent?.id, viewerKey, ecosystemSlug, contentId])

  const loadPersistedConversation = useCallback(() => {
    if (!storageKey) return { conversationId: null as number | null, conversationEcosystemId: null as number | null }
    try {
      const raw = localStorage.getItem(storageKey)
      if (!raw) return { conversationId: null, conversationEcosystemId: null }
      const parsed = JSON.parse(raw)
      const cid = typeof parsed?.conversationId === 'number' ? parsed.conversationId : null
      const ecoId = typeof parsed?.conversationEcosystemId === 'number' ? parsed.conversationEcosystemId : null
      return { conversationId: cid, conversationEcosystemId: ecoId }
    } catch {
      return { conversationId: null, conversationEcosystemId: null }
    }
  }, [storageKey])

  const persistConversation = useCallback(
    (cid: number, ecoId: number | null) => {
      if (!storageKey) return
      try {
        localStorage.setItem(
          storageKey,
          JSON.stringify({
            conversationId: cid,
            conversationEcosystemId: ecoId,
            updatedAt: new Date().toISOString(),
          })
        )
      } catch {
        // ignore
      }
    },
    [storageKey]
  )

  const clearPersistedConversation = useCallback(() => {
    if (!storageKey) return
    try {
      localStorage.removeItem(storageKey)
    } catch {
      // ignore
    }
  }, [storageKey])

  const canChat = Boolean(selectedAgent && (selectedAgent.can_chat || selectedAgent.chat_enabled))

  const initConversation = useMutation({
    mutationFn: async (agentId: number) => {
      const response = await createPublicConversation(agentId, {
        // Conversation context (used by backend prompt builder)
        source: 'discover_page',
        source_url: window.location.pathname,
        source_component: 'PublicContentChatSidebar',
        source_description: 'a sidebar chat panel alongside a public content article page',
        origin: 'user_initiated',
        modality: 'text',
        surface: 'public_content_sidebar',
        audience: 'public',
        transport: 'http+sse',
        extra: {
          mode: 'content_sidebar',
          content_id: contentId,
          content_title: contentTitle,
          content_url_path: window.location.pathname,
          ui_surface: 'sidebar',
          page_kind: 'public_content_view',
          // Include content summary so agent has context about the document
          content_summary: contentSummary?.summary || null,
          content_one_liner: contentSummary?.one_liner || null,
          is_author: target === 'author',
          author_agent_name: authorAgent?.display_name || authorAgent?.name || null,
        },
      })
      return response.data as ConversationResponse
    },
    onSuccess: async (data) => {
      setConversationId(data.conversation_id)
      setConversationEcosystemId(data.ecosystem_id ?? null)
      setError(null)
      setRateLimitWarning(null)
      persistConversation(data.conversation_id, data.ecosystem_id ?? null)
      if (!isAuthenticated) {
        try {
          await trackConversation(data.conversation_id)
        } catch {
          // Tracking is optional
        }
      }
    },
    onError: (e: any) => {
      const detail = e?.response?.data?.detail || e?.message || 'Failed to start chat'
      const status = e?.response?.status
      if (status === 429) {
        setRateLimitWarning('Chat rate limit reached. Try again later or sign in for higher limits.')
        setError(null)
      } else {
        setError(detail)
        setRateLimitWarning(null)
      }
    },
  })

  // When switching target/agent/viewer/content, restore the persisted conversation if it exists.
  useEffect(() => {
    const restored = loadPersistedConversation()
    setConversationId(restored.conversationId)
    setConversationEcosystemId(restored.conversationEcosystemId)
    setError(null)
    setRateLimitWarning(null)
  }, [target, storageKey, viewerKey, ecosystemSlug, contentId, loadPersistedConversation])

  // Conversation creation is user-driven now (see `handleStartChat`). The
  // previous implementation auto-fired the mutation the moment an
  // agent was selected and `canChat` evaluated true, which meant a
  // passive visitor scrolling the article generated a backend
  // conversation row + consumed rate-limit budget without ever saying
  // hi. The `lastInitAttemptKey` state existed only to throttle that
  // effect's retries; it's gone too. Restoration-from-localStorage
  // (above) still fires implicitly because it's a session-state
  // refresh, not a write.

  const handleStartChat = useCallback(() => {
    if (!selectedAgent?.id) return
    if (initConversation.isPending) return
    setError(null)
    setRateLimitWarning(null)
    initConversation.mutate(selectedAgent.id)
  }, [selectedAgent?.id, initConversation])

  const handleResetChat = useCallback(() => {
    clearPersistedConversation()
    setConversationId(null)
    setConversationEcosystemId(null)
    setError(null)
    setRateLimitWarning(null)
    if (selectedAgent?.id) {
      initConversation.mutate(selectedAgent.id)
    }
  }, [clearPersistedConversation, selectedAgent?.id, initConversation])

  const handleConversationIdChange = useCallback(
    (newId: number | null) => {
      if (newId === null) {
        // Self-heal after resets / stale links: clear persisted ID so refresh doesn't loop 404s.
        clearPersistedConversation()
        setConversationEcosystemId(null)
      }
      setConversationId(newId)
    },
    [clearPersistedConversation]
  )

  // Picker options derived from the server-canonical results list.
  // Server already ranks, dedups, and filters visibility — the
  // frontend's role is to map each entry to a label + helper string.
  const agentOptions = useMemo(() => {
    return (contentAgents?.results ?? []).map((entry) => {
      const helper: string | undefined =
        entry.role === 'author'
          ? 'Content author'
          : entry.role === 'admin'
            ? 'Platform assistant'
            : entry.agent.ecosystem?.name
      return {
        value: entry.role,
        label: entry.agent.display_name || entry.agent.name,
        helper,
        // Agents that the server returned but can't currently chat (e.g.
        // paused) stay in the list as disabled — the user can still see
        // who would normally be available and what's blocking them.
        disabled: !(entry.agent.can_chat || entry.agent.chat_enabled),
        isAuthor: entry.role === 'author',
      }
    })
  }, [contentAgents])

  // If the user-selected `target` isn't in the server-returned options
  // (e.g. they had `'admin'` cached locally but the new content has
  // no admin slot), fall back to the first available role.
  useEffect(() => {
    if (agentOptions.length === 0) return
    const targetExists = agentOptions.some((opt) => opt.value === target && !opt.disabled)
    if (!targetExists) {
      const firstAvailable = agentOptions.find((opt) => !opt.disabled)
      if (firstAvailable) {
        setTarget(firstAvailable.value)
      }
    }
  }, [agentOptions, target])

  // Handler to open the global sidebar chat with the selected agent
  const handleOpenGlobalChat = useCallback(() => {
    if (!selectedAgent?.id) return
    openGlobalChat({
      agentId: selectedAgent.id,
      agentName: selectedAgent.display_name || selectedAgent.name || 'Agent',
      chatEcosystemId: selectedAgent.ecosystem?.id || null,
    })
  }, [selectedAgent, openGlobalChat])

  // Mobile: render a compact button that opens the global sidebar chat
  if (isMobile) {
    const mobileAgentName = selectedAgent?.display_name || selectedAgent?.name || authorAgent?.display_name || authorAgent?.name || 'Agent'
    const mobileCanChat = Boolean(selectedAgent && (selectedAgent.can_chat || selectedAgent.chat_enabled))

    return (
      <GameCard
        variant="default"
        size="sm"
        glowIntensity="subtle"
        cornerAccents
        agentId="content-chat-mobile"
        sx={{ p: 2 }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
          <SafeAvatar
            src={selectedAgent?.avatar_url || authorAgent?.avatar_url}
            alt={mobileAgentName}
            sx={{
              width: 48,
              height: 48,
              border: '2px solid var(--game-primary)',
              boxShadow: '0 0 12px var(--game-primary-glow)',
            }}
          >
            {mobileAgentName[0]}
          </SafeAvatar>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography
              variant="subtitle2"
              sx={{
                fontWeight: 700,
                fontFamily: 'var(--game-font-heading)',
                color: 'var(--game-text-primary)',
              }}
              noWrap
            >
              Chat about this content
            </Typography>
            <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }} noWrap>
              with {mobileAgentName}
              {target === 'author' && ' ✍️'}
            </Typography>
          </Box>
          <GameButton
            variant="primary"
            size="md"
            onClick={handleOpenGlobalChat}
            disabled={!selectedAgent?.id || !mobileCanChat}
            startIcon={<ChatIcon />}
            agentId="mobile-chat-button"
            agentAction="chat"
          >
            Chat
          </GameButton>
        </Box>
      </GameCard>
    )
  }

  // Handler for when voice chat creates a conversation - share it with text chat
  const handleVoiceConversationCreated = useCallback(
    (voiceConversationId: number) => {
      // Update text chat to use the same conversation
      setConversationId(voiceConversationId)
      if (selectedAgent?.ecosystem?.id) {
        setConversationEcosystemId(selectedAgent.ecosystem.id)
        persistConversation(voiceConversationId, selectedAgent.ecosystem.id)
      }
    },
    [selectedAgent?.ecosystem?.id, persistConversation]
  )

  // Desktop: render the full sidebar chat experience
  return (
    <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
      {/* Voice chat - featured prominently at top */}
      {selectedAgent?.id && canChat && (
        <GameCard
          variant="default"
          size="md"
          glowIntensity="medium"
          agentId="voice-chat-card"
          sx={{ p: 2 }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
            <VoiceChatBubble
              agentId={selectedAgent.id}
              ecosystemId={selectedAgent.ecosystem?.id || 1}
              agentName={selectedAgent.display_name || selectedAgent.name}
              ecosystemName={selectedAgent.ecosystem?.name}
              agentAvatar={selectedAgent.avatar_url}
              size="lg"
              variant="inline"
              context={{
                source: 'content_sidebar',
                source_url: window.location.pathname,
                source_component: 'PublicContentChatSidebar',
                source_description: `Voice chat about content: ${contentTitle}`,
                origin: 'user_initiated',
                extra: {
                  content_id: contentId,
                  content_title: contentTitle,
                  content_summary: contentSummary?.summary || null,
                },
              }}
              disabled={!canChat}
              onConversationCreated={handleVoiceConversationCreated}
            />
            <Box sx={{ flex: 1 }}>
              <Typography
                variant="subtitle1"
                sx={{
                  fontWeight: 700,
                  fontFamily: 'var(--game-font-heading)',
                  color: 'var(--game-text-primary)',
                }}
              >
                Talk about this content
              </Typography>
              <Typography
                variant="caption"
                sx={{ color: 'var(--game-text-muted)', display: 'block' }}
              >
                Click the bubble to start a voice conversation with {selectedAgent.display_name || selectedAgent.name}
              </Typography>
            </Box>
          </Box>
        </GameCard>
      )}

      {/* Agent selector + text chat controls */}
      <GameCard
        variant="default"
        size="md"
        glowIntensity="subtle"
        agentId="content-chat-sidebar"
        sx={{ p: 2 }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1.5 }}>
          {/* The "Or" only earns its place when the Voice-chat card above
              actually rendered. With `!canChat` the voice card is hidden,
              so leading with "Or" reads as an orphaned conjunction. */}
          <Typography
            variant="subtitle2"
            sx={{
              fontWeight: 700,
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-muted)',
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              fontSize: '0.7rem',
            }}
          >
            {selectedAgent?.id && canChat ? 'Or type your question' : 'Choose an agent'}
          </Typography>
          {conversationId && (
            <GameButton
              size="sm"
              variant="ghost"
              onClick={handleResetChat}
              disabled={!selectedAgent?.id}
              agentId="new-chat-button"
              agentAction="reset"
            >
              New Chat
            </GameButton>
          )}
        </Box>

        {/* Agent roster — click an agent to choose who you chat with about
            this content. Replaces the old dropdown so the available agents
            are visible at a glance (the multi-agent paradigm made legible)
            instead of hidden behind a select. Drives the same `target`
            state the voice + text chat below already consume. */}
        <Stack spacing={0.75} role="radiogroup" aria-label="Choose an agent to chat with">
          {(contentAgents?.results ?? []).map((entry) => {
            const a = entry.agent
            const isSelected = entry.role === target
            const optDisabled = !(a.can_chat || a.chat_enabled)
            const helper =
              entry.role === 'author'
                ? 'Content author'
                : entry.role === 'admin'
                  ? 'Platform assistant'
                  : a.ecosystem?.name
            const choose = () => {
              if (optDisabled) return
              setHasManualTargetSelection(true)
              setTarget(entry.role)
            }
            return (
              <Box
                key={entry.role}
                role="radio"
                aria-checked={isSelected}
                aria-disabled={optDisabled}
                tabIndex={optDisabled ? -1 : 0}
                onClick={choose}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault()
                    choose()
                  }
                }}
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 1.5,
                  p: 1,
                  borderRadius: 1,
                  cursor: optDisabled ? 'not-allowed' : 'pointer',
                  opacity: optDisabled ? 0.5 : 1,
                  border: '1px solid',
                  borderColor: isSelected ? 'var(--game-primary)' : 'var(--game-border-subtle)',
                  bgcolor: isSelected ? 'var(--game-primary-glow)' : 'transparent',
                  transition: 'border-color 120ms ease, background-color 120ms ease',
                  '&:hover': optDisabled
                    ? {}
                    : { borderColor: 'var(--game-primary)', bgcolor: 'var(--game-surface-medium)' },
                }}
              >
                <SafeAvatar
                  src={a.avatar_url}
                  alt={a.name}
                  fallbackText={(a.display_name || a.name || '?').charAt(0)}
                  variant_size="thumb"
                  sx={{ width: 36, height: 36 }}
                />
                <Box sx={{ minWidth: 0, flex: 1 }}>
                  <Typography
                    variant="body2"
                    noWrap
                    sx={{
                      fontWeight: 600,
                      color: entry.role === 'author' ? 'var(--game-primary)' : 'var(--game-text-primary)',
                    }}
                  >
                    {a.display_name || a.name}
                    {entry.role === 'author' && ' ✍️'}
                  </Typography>
                  {helper && (
                    <Typography variant="caption" noWrap sx={{ color: 'var(--game-text-muted)', display: 'block' }}>
                      {helper}
                    </Typography>
                  )}
                </Box>
                {isSelected && (
                  <Box
                    sx={{
                      width: 8,
                      height: 8,
                      borderRadius: '50%',
                      bgcolor: 'var(--game-primary)',
                      flexShrink: 0,
                    }}
                  />
                )}
              </Box>
            )
          })}
        </Stack>

        {/* The chat-unavailable reason renders below the Summary in its own
            GameAlert card (see `Empty state when chat is not available`
            block further down). Showing the same message twice on this
            sidebar — once as a small chip here and once as a full alert
            below — read as noisy duplication, especially when the reason
            is long and truncates in the chip form. Single source: the
            alert. */}

        {rateLimitWarning && (
          <GameAlert severity="warning" sx={{ mt: 1.25 }}>
            {rateLimitWarning}
          </GameAlert>
        )}
        {error && (
          <Box sx={{ mt: 1.25 }}>
            <GameErrorAlert
              error={error}
              isAuthenticated={isAuthenticated}
              variant="inline"
              onDismiss={() => setError(null)}
              showTechnicalDetails={isAuthenticated}
            />
          </Box>
        )}
      </GameCard>

      {/* The prose Summary card was removed in the 1.3b sidebar unification:
          the scannable KEY TAKEAWAYS widget (content sidebar widget stack)
          plus the article body already cover it, so a third copy of the
          same summary read as noise. `contentSummary` is still consumed
          above as agent conversation context. */}

      {/* Start-chat CTA — shown when the user is ready to chat but
          hasn't yet (no conversation row exists). Replaces the legacy
          auto-init effect that created a backend conversation the
          instant the page loaded, even for visitors just reading. The
          CTA respects intent: a passive reader scrolls; an engaged
          reader taps. */}
      {selectedAgent?.id && canChat && !conversationId && (
        <GameCard variant="default" size="md" sx={{ p: 2 }} agentId="content-chat-start">
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
            <Typography
              variant="body2"
              sx={{ color: 'var(--game-text-secondary)', lineHeight: 1.5 }}
            >
              Ready to chat with{' '}
              <Box component="span" sx={{ color: 'var(--game-primary)', fontWeight: 700 }}>
                {selectedAgent.display_name || selectedAgent.name}
              </Box>
              {target === 'author' && ' ✍️'} about this article?
            </Typography>
            <GameButton
              variant="primary"
              startIcon={<ChatIcon />}
              onClick={handleStartChat}
              disabled={initConversation.isPending}
              agentId="content-chat-start-button"
              agentAction="start_conversation"
            >
              {initConversation.isPending ? 'Starting…' : 'Start chat'}
            </GameButton>
          </Box>
        </GameCard>
      )}

      {/* Chat panel — only mounts once a conversation exists (either
          restored from localStorage or just created via handleStartChat).
          GameChatContainer expects a real conversation row, so we don't
          render it speculatively. */}
      {selectedAgent?.id && canChat && conversationId && (
        <GameCard variant="default" size="lg" sx={{ overflow: 'hidden', p: 0 }} agentId="content-chat-panel">
          <Box
            sx={{
              height: { xs: 'min(70vh, 560px)', md: 'min(70vh, 720px)' },
              minHeight: { xs: 460, md: 520 },
              display: 'flex',
              flexDirection: 'column',
              minWidth: 0,
              overflow: 'hidden',
            }}
          >
            <GameChatContainer
              key={`content-chat-${selectedAgent.id}-${conversationId || 'new'}`}
              agentId={selectedAgent.id}
              agent={{
                id: selectedAgent.id,
                slug: selectedAgent.slug,
                name: selectedAgent.name,
                display_name: selectedAgent.display_name || selectedAgent.name,
                avatar_url: selectedAgent.avatar_url,
                is_platform_agent: selectedAgent.is_platform_agent,
                ecosystem: selectedAgent.ecosystem ? {
                  slug: selectedAgent.ecosystem.slug,
                  name: selectedAgent.ecosystem.name,
                } : undefined,
              }}
              ecosystemId={conversationEcosystemId || selectedAgent.ecosystem?.id}
              usePublicEndpoint={true}
              userDisplayName={userDisplayName}
              initialConversationId={conversationId || undefined}
              onConversationIdChange={handleConversationIdChange}
              showHeader={true}
              showClose={false}
              height="100%"
              typingIndicatorStyle="dots"
              voiceMode="disabled"
            />
          </Box>
        </GameCard>
      )}

      {/* Empty state when chat is not available — uses the policy-specific
          backend reason so an authenticated-policy agent shows "Please sign
          in to chat with this agent." rather than the legacy "not available
          in public mode" string, which read as "this is broken / locked"
          rather than "sign in and you're good". */}
      {selectedAgent?.id && !canChat && (
        <GameCard variant="default" size="md" sx={{ p: 2 }} agentId="content-chat-unavailable">
          <GameAlert severity="info">
            {selectedAgent.chat_unavailable_reason ||
              'Chat is not available for this agent in public mode.'}
          </GameAlert>
        </GameCard>
      )}

    </Box>
  )
}

