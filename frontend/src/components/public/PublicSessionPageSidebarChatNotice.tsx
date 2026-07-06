import React from 'react'
import { Box, Button, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { getPublicAgentsBasePath } from '../../utils/publicChatRoutes'
import { navigateWithIntent } from '../../utils/navigationLoading'

export interface PublicSessionPageSidebarChatNoticeProps {
  /** Closes the mobile chat fly-up (injected by MobileBottomNav) */
  onClose?: () => void
}

/**
 * Explains that sidebar / dock chat is not available on full-page agent chat routes
 * because the layout intentionally keeps a single text-chat surface.
 */
export function PublicSessionPageSidebarChatNotice({ onClose }: PublicSessionPageSidebarChatNoticeProps) {
  const navigate = useNavigate()
  const agentsList = getPublicAgentsBasePath()

  return (
    <Box
      role="status"
      sx={{ px: 2.5, py: 2.5, maxWidth: 400, mx: 'auto' }}
    >
      <Typography
        variant="subtitle1"
        fontWeight={700}
        sx={{ color: 'var(--game-text-primary)', fontFamily: 'var(--game-font-heading)' }}
      >
        Chat is on the main view
      </Typography>
      <Typography variant="body2" sx={{ mt: 1.5, color: 'var(--game-text-secondary)' }}>
        This page already has a full-page conversation. Sidebar and dock chat stay off so you
        are not in two text chats at once. Use the composer in the main content area, or go to
        the agent directory to chat with a different agent.
      </Typography>
      <Box sx={{ mt: 2.5, display: 'flex', flexDirection: 'column', gap: 1 }}>
        <Button
          variant="contained"
          color="primary"
          onClick={() => onClose?.()}
          sx={{ textTransform: 'none' }}
        >
          Got it
        </Button>
        <Button
          variant="text"
          onClick={() => {
            onClose?.()
            navigateWithIntent(navigate, agentsList)
          }}
          sx={{ textTransform: 'none', color: 'var(--game-primary)' }}
        >
          Browse all agents
        </Button>
      </Box>
    </Box>
  )
}

export default PublicSessionPageSidebarChatNotice
