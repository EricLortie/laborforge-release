import React, { useEffect, useState } from 'react'
import DownloadIcon from '@mui/icons-material/Download'
import {
  Alert,
  Box,
  Button,
  CircularProgress,
  Paper,
  Stack,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useParams } from 'react-router-dom'
import {
  api,
  checkCanContinueConversation,
  getAgent,
  getConversationDetails,
  getSummaryBySubject
} from '../api'
import { AuthenticatedSectionCard } from '../components/authenticated'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import GameChatContainer from '../components/game-chat/GameChatContainer'
import type { AgentInfo } from '../components/game-chat/GameAgentHeader'
import LoadingSpinner from '../components/LoadingSpinner'
import { useSession } from '../components/SessionManager'
import SummarizationButton from '../components/SummarizationButton'
import ConversationViewerPage from './ConversationViewerPage'


export default function ConversationChatPage() {
  const { conversationSlug } = useParams<{ conversationSlug: string }>()
  const { id: currentEcosystemId, loading: ecosystemLoading } = useEcosystem()
  const { user } = useSession()
  const [canContinue, setCanContinue] = useState<boolean | null>(null)
  const [exporting, setExporting] = useState(false)

  const { data: conversation, isLoading: loadingConversation, error: conversationError } = useQuery({
    queryKey: ['conversation', conversationSlug],
    queryFn: () => getConversationDetails(conversationSlug!),
    enabled: !!conversationSlug,
    staleTime: 10000,
    refetchOnWindowFocus: true,
    refetchOnMount: true,
  })

  const { data: agent, isLoading: loadingAgent } = useQuery({
    queryKey: ['agent', conversation?.agent_id],
    queryFn: () => getAgent(conversation!.agent_id).then(r => r.data),
    enabled: !!conversation?.agent_id,
    staleTime: 10000,
    refetchOnWindowFocus: true,
    refetchOnMount: true,
  })

  const { data: summary, isLoading: loadingSummary } = useQuery({
    queryKey: ['summary', 'conversation', conversation?.id],
    queryFn: async () => {
      if (!conversation?.id) return null
      try {
        const res = await getSummaryBySubject('conversation', conversation.id)
        return (res as any)?.data || null
      } catch (e: any) {
        // 404 is expected when no summary exists yet
        if (e?.response?.status === 404) return null
        throw e
      }
    },
    enabled: !!conversation?.id,
    staleTime: 10000,
    retry: false,
  })

  // Check if user can continue the conversation
  const { data: canContinueData, isLoading: loadingCanContinue } = useQuery({
    queryKey: ['can-continue', conversationSlug],
    queryFn: () => checkCanContinueConversation(conversationSlug!),
    enabled: !!conversationSlug && !!conversation,
    staleTime: 10000,
    refetchOnWindowFocus: true,
    refetchOnMount: true,
  })

  const isLoading = loadingConversation || loadingAgent || ecosystemLoading || loadingCanContinue
  const error = conversationError

  // Update canContinue state when data is available
  useEffect(() => {
    if (canContinueData) {
      setCanContinue(canContinueData.can_continue)
    }
  }, [canContinueData])

  const handleExportConversation = async () => {
    if (!conversationSlug) return
    try {
      setExporting(true)
      const params = new URLSearchParams()
      params.append('format', 'json')
      params.append('include_messages', 'true')
      params.append('include_mcp_tool_call_logs', 'true')
      params.append('include_message_debug_fields', 'true')
      params.append('include_diagnostic_logs', 'true')
      params.append('diagnostic_log_limit', '500')

      const response = await api.get(`/api/conversations/${conversationSlug}/export?${params.toString()}`, {
        responseType: 'blob',
      })

      const filename = `conversation_${conversationSlug}_export_${new Date().toISOString().slice(0, 10)}.json`
      const blob = new Blob([response.data], { type: 'application/json' })
      const url = window.URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = filename
      document.body.appendChild(link)
      link.click()
      document.body.removeChild(link)
      window.URL.revokeObjectURL(url)
    } catch (err) {
      console.error('Export failed:', err)
    } finally {
      setExporting(false)
    }
  }

  if (isLoading) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <LoadingSpinner message="Loading conversation..." size="large" />
      </Box>
    )
  }

  if (error) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <Box sx={{ textAlign: 'center' }}>
          <Typography variant="h6" color="error" gutterBottom>
            Conversation Error
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Unable to load conversation. It may have been deleted or you may not have permission to view it.
          </Typography>
          <Typography variant="body2" color="text.secondary">
            Error: {(error as any)?.message || 'Unknown error'}
          </Typography>
        </Box>
      </Box>
    )
  }

  if (!conversation) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <Box sx={{ textAlign: 'center' }}>
          <Typography variant="h6" color="text.secondary" gutterBottom>
            Conversation not found
          </Typography>
          <Typography variant="body2" color="text.secondary">
            The conversation you're looking for doesn't exist or has been deleted.
          </Typography>
        </Box>
      </Box>
    )
  }

  if (!agent) {
    return (
      <Box sx={{ p: 3, display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '400px' }}>
        <Box sx={{ textAlign: 'center' }}>
          <Typography variant="h6" color="text.secondary" gutterBottom>
            Agent not found
          </Typography>
          <Typography variant="body2" color="text.secondary">
            The agent for this conversation is no longer available.
          </Typography>
        </Box>
      </Box>
    )
  }

  // If user can continue the conversation, show chat interface
  if (canContinue === true) {
    const summaryText = (summary as any)?.summary ? String((summary as any).summary).trim() : ''
    const headerText = summaryText
      ? summaryText
      : loadingSummary
        ? 'Loading latest summary...'
        : 'Generate a summary to capture key outcomes and next steps for this conversation.'
    const agentInfo: AgentInfo = {
      id: agent.id,
      slug: String((agent as any).slug || agent.id),
      name: agent.name,
      display_name: (agent as any).display_name || agent.name,
      avatar_url: (agent as any).avatar_url,
      public_description: (agent as any).description || (agent as any).persona,
    }

    return (
      <Box
        sx={{
          // Conversation pages should behave like normal content pages:
          // - Let the shell's main outlet be the scroll container
          // - Avoid flex-height clamps + overflow hidden which can create "nothing scrolls" failure modes
          p: 3,
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <DiscoveryPageHeader
          title={`Conversation with ${agent.name}`}
          description="Continue an active conversation or review its latest summary context."
          size="sm"
          marginBottom={2}
        />

        {/* Summarization Button */}
        <AuthenticatedSectionCard
          title="Conversation Summary"
          description="Review the latest summary context, generate a new summary, or export the conversation."
          sx={{ mb: 2, flexShrink: 0 }}
        >
          <Stack direction="row" spacing={2} alignItems="center">
            <Typography
              variant="body2"
              color="text.secondary"
              sx={{
                flex: 1,
                overflow: 'hidden',
                display: '-webkit-box',
                WebkitLineClamp: 3,
                WebkitBoxOrient: 'vertical',
              }}
            >
              {headerText}
            </Typography>
            <SummarizationButton conversationId={conversation.id} size="small" />
            <Button
              variant="outlined"
              size="small"
              startIcon={exporting ? <CircularProgress size={16} color="inherit" /> : <DownloadIcon />}
              onClick={handleExportConversation}
              disabled={exporting}
              title="Export conversation JSON including tool calls and diagnostic logs"
              sx={{ minWidth: 140 }}
            >
              {exporting ? 'Exporting…' : 'Export'}
            </Button>
          </Stack>
        </AuthenticatedSectionCard>

        <Box sx={{ minHeight: '70vh' }}>
          <GameChatContainer
            key={`conversation-chat-${conversation.id}`}
            agentId={agent.id}
            agent={agentInfo}
            ecosystemId={currentEcosystemId}
            ecosystemSlug={(conversation as any)?.ecosystem?.slug}
            initialConversationId={conversation.id}
            surface="conversation-view"
            presentationMode="text"
            conversationBinding="resumeById"
            featureFlags={{ curator: true, artifacts: true, toolDialogs: true }}
            height="70vh"
            maxHeight="75vh"
          />
        </Box>
      </Box>
    )
  }

  // If user cannot continue the conversation, show details view
  return <ConversationViewerPage />
} 