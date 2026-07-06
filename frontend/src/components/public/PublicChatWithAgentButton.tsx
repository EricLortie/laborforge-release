import React from 'react'
import ChatIcon from '@mui/icons-material/Chat'
import {
  Box,
  IconButton,
  Typography,
  useTheme
} from '@mui/material'
import { useLocation } from 'react-router-dom'
import { useConversations } from '../../contexts/ConversationsContext'
import { useNotifications } from '../../contexts/NotificationsContext'
import { usePublicSidebarChat } from '../../contexts/PublicSidebarChatContext'
import { useVoiceSession } from '../../contexts/VoiceSessionContext'
import { isPublicAgentSessionPath } from '../../utils/publicChatRoutes'
import { useSidebarContext } from '../layout/CollapsibleSidebar'
import { GameTooltip } from '../game'
/**
 * PublicChatWithAgentButton
 *
 * Public analogue to `ChatWithAgentButton`. Single round green button with optional
 * notification (top-left) and message (top-right) badges when authenticated and counts exist.
 * Counts are 0 when not under NotificationsProvider/ConversationsProvider (public/unauthenticated).
 */

const badgeSx = (collapsed: boolean) => ({
  position: 'absolute' as const,
  zIndex: 2,
  minWidth: collapsed ? 16 : 18,
  height: collapsed ? 16 : 18,
  borderRadius: '50%',
  bgcolor: 'var(--game-warning, #FFD700)',
  color: 'var(--game-surface-dark, #0A0F14)',
  fontSize: collapsed ? '0.6rem' : '0.65rem',
  fontWeight: 700,
  fontFamily: 'var(--game-font-body, inherit)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  px: 0.25,
  boxShadow: '0 0 6px color-mix(in srgb, var(--game-warning) 55%, transparent)',
})

const TOOLTIP_ON_SESSION = `Full-page agent chat is already open. Sidebar chat is unavailable on this page so you are not in two text conversations at once. Use the main composer.`

export const PublicChatWithAgentButton: React.FC = () => {
  const theme = useTheme()
  const location = useLocation()
  const { collapsed } = useSidebarContext()
  const { toggleLauncher } = usePublicSidebarChat()
  const { unreadCount: notifCount } = useNotifications()
  const { unreadCount: msgCount } = useConversations()
  const { pageStateSummary: voicePageState } = useVoiceSession()
  const onSessionAgentPage = isPublicAgentSessionPath(location.pathname)
  const voiceActive = voicePageState?.active === true

  const launcherBg = 'var(--game-primary)'
  const launcherGlow = 'color-mix(in srgb, var(--game-primary) 50%, transparent)'
  const launcherDim = 'color-mix(in srgb, var(--game-primary) 16%, transparent)'
  // Big launcher is reserved for "voice is happening right now in the sidebar
  // chat" — that's the only state where the giant pulsing halo earns its
  // ~144 px of vertical footprint. Resting state uses the same compact 64 px
  // affordance the collapsed sidebar uses, so the expanded sidebar's footer
  // doesn't eat 44 % of the viewport just to show "chat lives here." The
  // collapsed sidebar always stays compact (the rail is too narrow for the
  // large form anyway). Voice-active in a collapsed sidebar would also feel
  // strange — leave the rail mode untouched.
  const largeLauncher = voiceActive && !collapsed
  const buttonSize = largeLauncher ? 96 : 64
  const iconSize = largeLauncher ? 56 : 36

  return (
    <Box
      sx={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        p: largeLauncher ? 3 : 1.5,
        gap: largeLauncher ? 0.75 : 0,
      }}
    >
      <GameTooltip
        title={
          onSessionAgentPage
            ? TOOLTIP_ON_SESSION
            : largeLauncher
              ? 'Chat with platform agents'
              : 'Chat'
        }
        placement="right"
      >
        <Box
          component="span"
          sx={{
            position: 'relative',
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
            width: buttonSize * 1.5,
            minHeight: buttonSize * 1.5,
          }}
        >
          <Box
            aria-hidden
            sx={{
              position: 'absolute',
              width: buttonSize * 1.5,
              height: buttonSize * 1.5,
              left: '50%',
              top: '50%',
              marginLeft: `-${(buttonSize * 1.5) / 2}px`,
              marginTop: `-${(buttonSize * 1.5) / 2}px`,
              borderRadius: '50%',
              bgcolor: launcherDim,
              // Pulse only while voice is active. Previously the halo
              // pulsed forever on every page, which read as visual noise
              // when nothing was happening. Voice-active is now the
              // signal that "the launcher means something right now."
              // On a session-agent page the launcher is disabled, so
              // the halo stays very faint regardless.
              animation:
                onSessionAgentPage
                  ? 'none'
                  : voiceActive
                    ? 'pulse 2s ease-in-out infinite'
                    : 'none',
              opacity: onSessionAgentPage ? 0.2 : voiceActive ? 1 : 0.4,
              '@keyframes pulse': {
                '0%, 100%': { transform: 'scale(1)', opacity: 0.6 },
                '50%': { transform: 'scale(1.15)', opacity: 0.3 },
              },
            }}
          />
          {notifCount > 0 && (
            <Box
              sx={{
                // Badge dimensions follow the launcher size — compact
                // numbers on the resting (small) launcher, slightly
                // larger when voice-active inflates the button.
                ...badgeSx(!largeLauncher),
                top: largeLauncher ? -4 : -2,
                left: largeLauncher ? -4 : -2,
              }}
              aria-label={`${notifCount} unread notifications`}
            >
              {notifCount > 99 ? '99+' : notifCount}
            </Box>
          )}
          {msgCount > 0 && (
            <Box
              sx={{
                ...badgeSx(!largeLauncher),
                top: largeLauncher ? -4 : -2,
                right: largeLauncher ? -4 : -2,
                left: 'auto',
              }}
              aria-label={`${msgCount} unread messages`}
            >
              {msgCount > 99 ? '99+' : msgCount}
            </Box>
          )}
          <IconButton
            onClick={onSessionAgentPage ? undefined : toggleLauncher}
            disabled={onSessionAgentPage}
            aria-label={
              onSessionAgentPage
                ? 'Chat launcher unavailable: full-page chat is already open on this page'
                : 'Open chat launcher'
            }
            sx={{
              width: buttonSize,
              height: buttonSize,
              borderRadius: '50%',
              bgcolor: onSessionAgentPage
                ? 'color-mix(in srgb, var(--game-surface-medium) 75%, var(--game-primary) 25%)'
                : launcherBg,
              color: onSessionAgentPage
                ? 'var(--game-text-muted)'
                : 'var(--game-surface-dark)',
              position: 'relative',
              zIndex: 1,
              boxShadow: onSessionAgentPage
                ? 'none'
                : `
                0 0 20px ${launcherGlow},
                0 0 40px ${launcherGlow},
                0 4px 16px color-mix(in srgb, var(--game-surface-dark) 40%, transparent)
              `,
              transition: theme.transitions.create(['transform', 'box-shadow', 'background-color', 'opacity'], {
                duration: 250,
                easing: theme.transitions.easing.easeInOut,
              }),
              '&.Mui-disabled': {
                opacity: 0.9,
                color: 'var(--game-text-muted)',
                border: '2px solid color-mix(in srgb, var(--game-border-subtle) 80%, transparent)',
              },
              '&:hover': onSessionAgentPage
                ? {}
                : {
                    bgcolor: 'color-mix(in srgb, var(--game-primary) 88%, var(--game-warning) 12%)',
                    transform: 'scale(1.06)',
                    boxShadow: `
                  0 0 30px ${launcherGlow},
                  0 0 60px ${launcherGlow},
                  0 8px 24px color-mix(in srgb, var(--game-surface-dark) 48%, transparent)
                `,
                  },
              '&:active': onSessionAgentPage ? {} : { transform: 'scale(0.98)' },
              border: onSessionAgentPage
                ? '2px dashed color-mix(in srgb, var(--game-text-secondary) 35%, transparent)'
                : '2px solid color-mix(in srgb, var(--game-text-primary) 22%, transparent)',
            }}
          >
            <ChatIcon sx={{ fontSize: iconSize, color: 'inherit' }} />
          </IconButton>
        </Box>
      </GameTooltip>
      {!collapsed && onSessionAgentPage && (
        <Typography
          variant="caption"
          textAlign="center"
          sx={{
            color: 'var(--game-text-muted)',
            lineHeight: 1.2,
            maxWidth: 200,
            px: 0.5,
          }}
        >
          Full chat is in the main view. Sidebar chat is off here.
        </Typography>
      )}
    </Box>
  )
}

export default PublicChatWithAgentButton

