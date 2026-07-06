import React, { useEffect, useMemo, useState } from 'react'
import RefreshIcon from '@mui/icons-material/Refresh'
import {
  Alert,
  Box,
  Button,
  Paper,
  Skeleton,
  Typography
} from '@mui/material'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api, createPublicConversation } from '../../api'
import { useGuestSession } from '../../hooks/useGuestSession'
import GameChatContainer from '../game-chat/GameChatContainer'
import type { AgentInfo } from '../game-chat/GameAgentHeader'
import { useSession } from '../SessionManager'


type PublicAgent = {
  id: number
  slug: string
  name: string
  display_name?: string
  chat_enabled: boolean
  can_chat?: boolean
  chat_policy?: string
  chat_rate_limits?: { per_hour?: number; per_day?: number }
  ecosystem?: {
    id: number
    slug: string
    name: string
  }
}

type ConversationResponse = {
  conversation_id: number
  agent_id: number
  agent_name: string
  ecosystem_id: number
  ws_url?: string
}

export interface PublicAgentEmbeddedChatProps {
  agentSlug: string
  active?: boolean
}

export function PublicAgentEmbeddedChat(props: PublicAgentEmbeddedChatProps) {
  const { agentSlug, active = true } = props
  const { isAuthenticated, user } = useSession()
  const { displayName: guestDisplayName, trackConversation } = useGuestSession()

  const [conversationId, setConversationId] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [rateLimitWarning, setRateLimitWarning] = useState<string | null>(null)

  const { data: agent, isLoading, error: agentError } = useQuery<PublicAgent>({
    queryKey: ['public-agent', agentSlug],
    queryFn: async () => {
      const response = await api.get(`/api/public/agents/${agentSlug}`)
      return response.data
    },
    enabled: Boolean(agentSlug) && active,
    retry: 1,
    staleTime: 30_000,
  })

  const initConversation = useMutation({
    mutationFn: async (agentId: number) => {
      const response = await createPublicConversation(agentId, {
        source: 'public_agent_profile',
        source_url: window.location.pathname,
        source_component: 'PublicAgentEmbeddedChat',
        origin: 'user_initiated',
        modality: 'text',
        surface: 'public_agent_profile',
        audience: 'public',
        transport: 'http+sse',
        extra: {
          chat_entry_url: window.location.pathname + window.location.search,
          ui_surface: 'public_agent_profile',
        },
      })
      return response.data as ConversationResponse
    },
    onSuccess: async (data) => {
      setConversationId(data.conversation_id)
      setError(null)
      setRateLimitWarning(null)
      if (!isAuthenticated) {
        try {
          await trackConversation(data.conversation_id)
        } catch {
          // optional
        }
      }
    },
    onError: (err: any) => {
      const detail = err?.response?.data?.detail || 'Failed to start chat'
      if (String(detail).toLowerCase().includes('rate limit') || err?.response?.status === 429) {
        setRateLimitWarning(String(detail))
      } else {
        setError(String(detail))
      }
    },
  })

  useEffect(() => {
    if (!active) return
    if (!agent?.id) return
    if (!agent.chat_enabled && !agent.can_chat) return
    if (conversationId) return
    if (initConversation.isPending) return
    initConversation.mutate(agent.id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, agent?.id, agent?.chat_enabled, agent?.can_chat])

  const userDisplayName = useMemo(() => {
    if (isAuthenticated) return (user?.first_name || (user as any)?.username || 'You') as string
    return guestDisplayName
  }, [guestDisplayName, isAuthenticated, user])
  const agentInfo = useMemo<AgentInfo | null>(() => {
    if (!agent) return null
    return {
      id: agent.id,
      slug: agent.slug,
      name: agent.name,
      display_name: agent.display_name || agent.name,
      ecosystem: agent.ecosystem,
    }
  }, [agent])

  if (!active) return null

  if (isLoading) {
    return (
      <Paper sx={{ p: 2 }}>
        <Skeleton variant="text" width="60%" />
        <Skeleton variant="rounded" height={420} sx={{ mt: 2 }} />
      </Paper>
    )
  }

  if (agentError || !agent) {
    return (
      <Alert severity="error">
        {agentError instanceof Error ? agentError.message : 'Agent not found or not available for public chat.'}
      </Alert>
    )
  }

  if (!agent.chat_enabled && !agent.can_chat) {
    return (
      <Paper sx={{ p: 3, textAlign: 'center' }}>
        <Typography variant="h6" sx={{ fontWeight: 700, mb: 1 }}>
          Chat not available
        </Typography>
        <Typography variant="body2" color="text.secondary">
          {agent.name} doesn&apos;t have public chat enabled at this time.
        </Typography>
      </Paper>
    )
  }

  return (
    <Box sx={{ display: 'grid', gap: 1.5 }}>
      {(rateLimitWarning || error) && (
        <Box sx={{ display: 'grid', gap: 1 }}>
          {rateLimitWarning && (
            <Alert severity="warning" onClose={() => setRateLimitWarning(null)}>
              {rateLimitWarning}
            </Alert>
          )}
          {error && (
            <Alert severity="error" onClose={() => setError(null)}>
              {error}
            </Alert>
          )}
        </Box>
      )}

      <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap' }}>
        <Typography variant="subtitle2" sx={{ fontWeight: 800 }}>
          Live chat
        </Typography>
        <Button
          size="small"
          variant="outlined"
          startIcon={<RefreshIcon />}
          onClick={() => {
            setConversationId(null)
            setError(null)
            setRateLimitWarning(null)
            if (agent?.id) initConversation.mutate(agent.id)
          }}
          disabled={initConversation.isPending}
        >
          New chat
        </Button>
      </Box>

      <Paper
        variant="outlined"
        sx={{
          height: { xs: '65vh', md: '70vh' },
          overflow: 'hidden',
          borderRadius: 2,
        }}
      >
        {conversationId && agent.id && agentInfo ? (
          <GameChatContainer
            key={`public-agent-${agent.id}-embedded-${conversationId}`}
            agentId={agent.id}
            agent={agentInfo}
            ecosystemId={agent.ecosystem?.id}
            ecosystemSlug={agent.ecosystem?.slug}
            initialConversationId={conversationId}
            onConversationIdChange={setConversationId}
            usePublicEndpoint
            userDisplayName={userDisplayName}
            surface="embedded"
            presentationMode="text"
            conversationBinding="resumeById"
            featureFlags={{ curator: true, artifacts: true, toolDialogs: true }}
            height="100%"
          />
        ) : initConversation.isPending ? (
          <Box
            sx={{
              height: '100%',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              gap: 1,
              p: 2,
            }}
          >
            <Skeleton variant="circular" width={56} height={56} />
            <Typography variant="body2" color="text.secondary">
              Starting conversation with {agent.name}...
            </Typography>
          </Box>
        ) : (
          <Box
            sx={{
              height: '100%',
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'center',
              textAlign: 'center',
              p: 3,
              gap: 1,
            }}
          >
            <Typography variant="body2" color="text.secondary">
              Ready to start a conversation with {agent.name}
            </Typography>
            <Button
              variant="contained"
              onClick={() => agent?.id && initConversation.mutate(agent.id)}
              disabled={initConversation.isPending}
            >
              Start chat
            </Button>
          </Box>
        )}
      </Paper>
    </Box>
  )
}


