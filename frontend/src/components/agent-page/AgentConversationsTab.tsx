import React, { useState } from 'react'
import SearchIcon from '@mui/icons-material/Search'
import { Box, InputAdornment, Paper, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { api } from '../../api'
import { EmptyState, SkeletonGrid } from '../common'
import { PublicSharedConversationCard } from '../discover/PublicSharedConversationCard'

/**
 * AgentConversationsTab
 *
 * Conversations tab for PublicAgentPage - displays shared/public conversations.
 */

interface AgentConversationsTabProps {
  agentSlug: string
}

type PublicSharedConversationItem = {
  conversation_id: number
  title: string
  access_level: string
  share_url: string
  conversation_type?: string | null
  agent_name?: string | null
  message_count: number
  created_at?: string | null
  updated_at?: string | null
}

export function AgentConversationsTab({ agentSlug }: AgentConversationsTabProps) {
  const [conversationSearch, setConversationSearch] = useState('')

  const { data: conversationsResp, isLoading } = useQuery({
    queryKey: ['public-agent-conversations', agentSlug, conversationSearch],
    queryFn: async () => {
      const response = await api.get(`/api/public/agents/${agentSlug}/conversations`, {
        params: { q: conversationSearch || undefined, limit: 50, skip: 0 },
      })
      return response.data as { results: PublicSharedConversationItem[] }
    },
    enabled: Boolean(agentSlug),
    staleTime: 15_000,
  })

  return (
    <Box>
      <Paper
        elevation={0}
        sx={{
          p: 2,
          mb: 2,
          bgcolor: 'action.hover',
          borderRadius: 2,
          display: 'flex',
          gap: 2,
          alignItems: 'center',
          flexWrap: 'wrap',
        }}
      >
        <TextField
          size="small"
          placeholder="Search conversations..."
          value={conversationSearch}
          onChange={(e) => setConversationSearch(e.target.value)}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon fontSize="small" />
              </InputAdornment>
            ),
          }}
          sx={{ flex: 1, minWidth: 240 }}
        />
      </Paper>

      {isLoading && <SkeletonGrid count={6} variant="simple" columns={{ xs: 12, md: 6 }} spacing={2} />}

      {!isLoading && (conversationsResp?.results || []).length === 0 && (
        <EmptyState
          title="No shared conversations"
          message="This agent doesn't have any publicly shared conversations yet."
          isFiltered={!!conversationSearch}
          actions={
            conversationSearch ? [{ label: 'Clear search', onClick: () => setConversationSearch('') }] : []
          }
        />
      )}

      {!isLoading && (conversationsResp?.results || []).length > 0 && (
        <Box sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', md: '1fr 1fr' }, gap: 2 }}>
          {(conversationsResp?.results || []).map((c) => (
            <PublicSharedConversationCard
              key={c.conversation_id}
              showEcosystem={false}
              item={{
                conversation_id: c.conversation_id,
                title: c.title,
                share_url: c.share_url,
                access_level: c.access_level,
                message_count: c.message_count,
                updated_at: c.updated_at,
                created_at: c.created_at,
                conversation_type: c.conversation_type,
                agent_name: c.agent_name,
              }}
            />
          ))}
        </Box>
      )}
    </Box>
  )
}

export default AgentConversationsTab
