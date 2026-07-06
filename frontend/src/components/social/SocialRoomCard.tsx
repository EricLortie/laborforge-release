import React from 'react'
import ForumIcon from '@mui/icons-material/Forum'
import MeetingRoomIcon from '@mui/icons-material/MeetingRoom'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { GameButton, GameCard } from '../game'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { normalizePublicDiscoverUrl } from '../../utils/publicDiscoverLinks'

export interface SocialRoomCardItem {
  conversation_id: number
  conversation_slug?: string | null
  title: string
  conversation_type: string
  message_count: number
  /** When set, public discover should prefer the read-only share transcript route */
  transcript_share_url?: string | null
  transcript_access_level?: string | null
  room?: {
    slug?: string
    display_name?: string | null
    description?: string | null
    tags?: string[]
    is_public?: boolean
  }
}

export interface SocialRoomCardProps {
  room: SocialRoomCardItem
  isAuthenticated: boolean
  onEnter: (conversationSlug: string) => void
  onSignIn: () => void
}

export function SocialRoomCard({ room, isAuthenticated, onEnter, onSignIn }: SocialRoomCardProps) {
  const navigate = useNavigate()
  const title = room.room?.display_name || room.title
  const desc = room.room?.description
  const sharePath = room.transcript_share_url
    ? normalizePublicDiscoverUrl(room.transcript_share_url) || room.transcript_share_url
    : null

  const messageCount = room.message_count || 0
  const activityText =
    messageCount === 0
      ? 'New room'
      : messageCount === 1
      ? '1 message'
      : `${messageCount} messages`

  const handlePrimary = () => {
    if (sharePath) {
      navigateWithIntent(navigate, sharePath)
      return
    }
    if (!isAuthenticated) {
      onSignIn()
      return
    }
    onEnter(room.conversation_slug || String(room.conversation_id))
  }

  const handleCardClick = () => {
    handlePrimary()
  }

  const primaryLabel = sharePath ? 'View transcript' : isAuthenticated ? 'Enter' : 'Sign in to Join'

  return (
    <GameCard
      variant="default"
      size="md"
      interactive
      glowIntensity="subtle"
      data-agent-id={`room-${room.conversation_id}`}
      data-agent-section="room-card"
      sx={{
        height: '100%',
        display: 'flex',
        flexDirection: 'column',
        cursor: 'pointer',
      }}
      onClick={handleCardClick}
    >
      <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1.5, p: 2, pb: 0 }}>
        <MeetingRoomIcon
          sx={{
            mt: 0.25,
            fontSize: 28,
            color: 'var(--game-primary)',
            filter: 'drop-shadow(0 0 6px var(--game-primary-glow))',
          }}
        />
        <Box sx={{ minWidth: 0, flex: 1 }}>
          <Typography
            variant="h6"
            sx={{
              fontWeight: 700,
              fontSize: '1.1rem',
              fontFamily: 'var(--game-font-heading)',
              color: 'var(--game-text-primary)',
              mb: 0.25,
            }}
          >
            {title}
          </Typography>
          <Typography
            variant="caption"
            sx={{
              color: 'var(--game-text-muted)',
              fontSize: '0.75rem',
            }}
          >
            {activityText}
            {room.transcript_access_level ? ` · ${room.transcript_access_level}` : ''}
          </Typography>
        </Box>
      </Box>

      <Box sx={{ flexGrow: 1, px: 2, py: 1.5 }}>
        {desc && (
          <Typography
            variant="body2"
            sx={{
              color: 'var(--game-text-secondary)',
              fontFamily: 'var(--game-font-body)',
              lineHeight: 1.6,
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              display: '-webkit-box',
              WebkitLineClamp: 3,
              WebkitBoxOrient: 'vertical',
            }}
          >
            {desc}
          </Typography>
        )}
      </Box>

      <Box sx={{ px: 2, pb: 2, display: 'flex', flexDirection: 'column', gap: 1 }}>
        <GameButton
          variant={sharePath ? 'primary' : isAuthenticated ? 'primary' : 'secondary'}
          size="md"
          fullWidth
          startIcon={sharePath ? <OpenInNewIcon /> : <ForumIcon />}
          onClick={(e) => {
            e?.stopPropagation()
            handlePrimary()
          }}
          agentId={`room-action-${room.conversation_id}`}
          agentAction={sharePath ? 'view-transcript' : 'enter'}
        >
          {primaryLabel}
        </GameButton>
        {sharePath && isAuthenticated && (
          <GameButton
            variant="secondary"
            size="sm"
            fullWidth
            startIcon={<ForumIcon />}
            onClick={(e) => {
              e?.stopPropagation()
              onEnter(room.conversation_slug || String(room.conversation_id))
            }}
            agentId={`enter-workspace-${room.conversation_id}`}
            agentAction="enter-workspace"
          >
            Open in workspace
          </GameButton>
        )}
      </Box>
    </GameCard>
  )
}
