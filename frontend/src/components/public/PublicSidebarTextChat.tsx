import React, { useCallback } from 'react'
import AddCommentIcon from '@mui/icons-material/AddComment'
import ArrowBackIcon from '@mui/icons-material/ArrowBack'
import CloseIcon from '@mui/icons-material/Close'
import { Box, IconButton, Typography } from '@mui/material'
import { usePublicSidebarChat } from '../../contexts/PublicSidebarChatContext'
import { buildPublicAgentChatPath } from '../../utils/publicChatRoutes'
import { GameChatContainer, type AgentInfo } from '../game-chat'



/**
 * PublicSidebarTextChat
 *
 * Public sidebar text chat using game-themed components.
 * Uses GameChatContainer which handles conversation creation internally.
 */
export function PublicSidebarTextChat() {
  const { state, closeChat, setConversationId } = usePublicSidebarChat()

  const agentId = state.agentId
  const agentName = state.agentName || 'Agent'
  const agentSlug = state.agentSlug || 'unknown'
  const conversationId = state.conversationId
  const chatEcosystemId = state.chatEcosystemId

  // Build AgentInfo for GameChatContainer
  const agentInfo: AgentInfo = {
    id: agentId || 0,
    slug: agentSlug,
    name: agentName,
    display_name: agentName,
    avatar_url: state.agentAvatarUrl || undefined,
    public_description: state.agentDescription || undefined,
    is_platform_agent: state.isPlatformAgent,
    ecosystem: state.chatEcosystemSlug ? {
      slug: state.chatEcosystemSlug,
      name: state.chatEcosystemName || state.chatEcosystemSlug,
    } : undefined,
  }

  // Handle new chat - reset conversation in context
  const handleNewChat = useCallback(() => {
    setConversationId(null)
  }, [setConversationId])

  // Handle conversation ID changes from GameChatContainer
  const handleConversationIdChange = useCallback((id: number | null) => {
    setConversationId(id)
  }, [setConversationId])

  // Don't render if no agent selected
  if (!agentId || !chatEcosystemId) {
    return (
      <Box sx={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }}>
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            px: 1.5,
            py: 1,
            borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
            background: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
          }}
        >
          <IconButton size="small" onClick={closeChat} sx={{ color: 'var(--game-primary)' }}>
            <ArrowBackIcon fontSize="small" />
          </IconButton>
          <Typography variant="body2" sx={{ color: 'var(--game-text-muted)' }}>
            No agent selected
          </Typography>
          <IconButton size="small" onClick={closeChat} sx={{ color: 'var(--game-text-muted)' }}>
            <CloseIcon fontSize="small" />
          </IconButton>
        </Box>
      </Box>
    )
  }

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        height: '100%',
        minHeight: 0,
        overflowX: 'hidden',
        background: 'var(--game-surface-dark, rgba(10, 25, 41, 0.95))',
      }}
    >
      {/* Compact header for sidebar navigation */}
      <Box
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          px: 1.5,
          py: 1,
          borderBottom: '1px solid var(--game-border-subtle, rgba(0, 240, 255, 0.1))',
          background: 'var(--game-surface-medium, rgba(30, 41, 59, 0.6))',
          flexShrink: 0,
        }}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
          <IconButton
            size="small"
            onClick={closeChat}
            aria-label="Back to menu"
            sx={{ flexShrink: 0, color: 'var(--game-primary)' }}
          >
            <ArrowBackIcon fontSize="small" />
          </IconButton>
          <Box sx={{ minWidth: 0 }}>
            <Typography
              variant="body2"
              fontWeight={600}
              noWrap
              sx={{
                color: 'var(--game-text-primary)',
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              {agentName}
            </Typography>
            <Typography
              variant="caption"
              noWrap
              sx={{
                color: 'var(--game-text-muted)',
                fontFamily: 'var(--game-font-body)',
              }}
            >
              Sidebar chat
            </Typography>
          </Box>
        </Box>
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
          <IconButton
            size="small"
            onClick={handleNewChat}
            aria-label="New chat"
            sx={{ color: 'var(--game-primary)' }}
          >
            <AddCommentIcon fontSize="small" />
          </IconButton>
          <IconButton
            size="small"
            onClick={closeChat}
            aria-label="Close sidebar chat"
            sx={{ color: 'var(--game-text-muted)' }}
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </Box>
      </Box>

      {/* Game-themed chat container */}
      <Box sx={{ flex: 1, minHeight: 0 }}>
        <GameChatContainer
          key={`sidebar-chat-${agentId}-${conversationId || 'new'}`}
          agentId={agentId}
          agent={agentInfo}
          ecosystemId={chatEcosystemId}
          usePublicEndpoint={true}
          initialConversationId={conversationId || undefined}
          onConversationIdChange={handleConversationIdChange}
          showHeader={false}
          height="100%"
          typingIndicatorStyle="dots"
          surface="sidebar-chat"
          voiceSurface="sidebar-chat"
          voiceChatPath={buildPublicAgentChatPath(agentSlug)}
        />
      </Box>
    </Box>
  )
}

export default PublicSidebarTextChat
