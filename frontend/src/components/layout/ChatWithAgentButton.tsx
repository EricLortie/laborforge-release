import React from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import { Box, Button, IconButton } from '@mui/material'
import { useSidebarChat } from '../../contexts/SidebarChatContext'
import { useVoiceSession } from '../../contexts/VoiceSessionContext'
import { useSidebarContext } from './CollapsibleSidebar'
import { GameTooltip } from '../game'

/**
 * ChatWithAgentButton
 *
 * The authenticated sidebar's primary action: open the chat launcher. Rendered
 * as a clean GameTheme primary button — a full-width labelled button when the
 * sidebar is expanded, an icon button on the collapsed rail. It is the desktop
 * rendering of the same "primary action" that appears as the center FAB on
 * mobile (MobileBottomNav), using the same primary→secondary gradient.
 *
 * It deliberately does NOT carry notification / message badges: those live on
 * their own quick-access buttons immediately below, so the same unread count is
 * never shown twice.
 */

const PRIMARY_BG =
  'linear-gradient(135deg, color-mix(in srgb, var(--game-primary) 96%, transparent), color-mix(in srgb, var(--game-secondary, var(--game-primary)) 92%, transparent))'
const PRIMARY_BG_HOVER =
  'linear-gradient(135deg, var(--game-primary), color-mix(in srgb, var(--game-secondary, var(--game-primary)) 96%, transparent))'
const PRIMARY_SHADOW = '0 0 16px color-mix(in srgb, var(--game-primary) 24%, transparent)'
const PRIMARY_SHADOW_HOVER = '0 0 22px color-mix(in srgb, var(--game-primary) 34%, transparent)'

export const ChatWithAgentButton: React.FC = () => {
  const { collapsed } = useSidebarContext()
  const { toggleLauncher } = useSidebarChat()
  const { pageStateSummary: voicePageState } = useVoiceSession()
  const voiceActive = voicePageState?.active === true

  if (collapsed) {
    // Round, prominent primary action — distinct from the flat utility icons
    // below it, in both the collapsed rail and the compact (panel-focused) footer.
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', py: 1 }}>
        <GameTooltip title={voiceActive ? 'Voice chat in progress' : 'Chat'} placement="right">
          <IconButton
            onClick={toggleLauncher}
            aria-label="Open chat launcher"
            sx={{
              width: 44,
              height: 44,
              borderRadius: '50%',
              background: PRIMARY_BG,
              color: 'var(--game-surface-dark)',
              boxShadow: PRIMARY_SHADOW,
              transition: 'transform .2s ease, box-shadow .2s ease',
              ...(voiceActive && {
                animation: 'lf-chat-pulse 2s ease-in-out infinite',
                '@keyframes lf-chat-pulse': {
                  '0%, 100%': { boxShadow: PRIMARY_SHADOW },
                  '50%': { boxShadow: PRIMARY_SHADOW_HOVER },
                },
              }),
              '&:hover': {
                background: PRIMARY_BG_HOVER,
                boxShadow: PRIMARY_SHADOW_HOVER,
                transform: 'scale(1.06)',
              },
            }}
          >
            <ChatIcon sx={{ fontSize: 22 }} />
          </IconButton>
        </GameTooltip>
      </Box>
    )
  }

  return (
    <Button
      onClick={toggleLauncher}
      fullWidth
      startIcon={<ChatIcon />}
      aria-label="Open chat launcher"
      sx={{
        // Taller than the 44px utility rows so the primary action stands apart.
        height: 56,
        textTransform: 'none',
        fontWeight: 600,
        fontSize: '0.95rem',
        borderRadius: 1.5,
        background: PRIMARY_BG,
        color: 'var(--game-surface-dark)',
        boxShadow: PRIMARY_SHADOW,
        ...(voiceActive && {
          animation: 'lf-chat-pulse 2s ease-in-out infinite',
          '@keyframes lf-chat-pulse': {
            '0%, 100%': { boxShadow: PRIMARY_SHADOW },
            '50%': { boxShadow: PRIMARY_SHADOW_HOVER },
          },
        }),
        '&:hover': {
          background: PRIMARY_BG_HOVER,
          boxShadow: PRIMARY_SHADOW_HOVER,
        },
      }}
    >
      {voiceActive ? 'Voice chat' : 'Chat with an agent'}
    </Button>
  )
}

export default ChatWithAgentButton
