import React, { useMemo } from 'react'
import ForumIcon from '@mui/icons-material/Forum'
import GroupsIcon from '@mui/icons-material/Groups'
import MeetingRoomIcon from '@mui/icons-material/MeetingRoom'
import PeopleIcon from '@mui/icons-material/People'
import PublicIcon from '@mui/icons-material/Public'
import { Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { buildPublicDiscoverRoomPath, normalizePublicDiscoverUrl } from '../../utils/publicDiscoverLinks'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { EntityBadges } from '../common'
import { composeRoomCard } from './composition'
import type { DiscoveryCardLayoutMode } from './shell'
import {
  DiscoveryCardActionStrip,
  DiscoveryCardDescription,
  DiscoveryCardEyebrow,
  DiscoveryCardHeader,
  DiscoveryCatalogCard,
} from './shell'
import { ROOM_CARD_TOKENS } from './cardThemeTokens'

/**
 * PublicRoomCard — social rooms in discovery.
 */

export interface PublicRoom {
  id: number
  slug: string
  display_name: string
  description?: string
  tags?: string[]
  scope: 'ecosystem' | 'platform'
  featured: boolean
  is_system_room: boolean
  visibility_policy?: Record<string, string>
  subscriber_count: number
  message_count: number
  transcript_share_url?: string | null
  transcript_access_level?: string | null
  created_at?: string
  ecosystem?: {
    id: number
    name: string
    slug: string
  }
}

interface PublicRoomCardProps {
  room: PublicRoom
  layoutMode?: DiscoveryCardLayoutMode
  compact?: boolean
}

export function PublicRoomCard({ room, layoutMode = 'grid', compact = false }: PublicRoomCardProps) {
  const navigate = useNavigate()
  const publicRoomPath = room.transcript_share_url
    ? normalizePublicDiscoverUrl(room.transcript_share_url) || room.transcript_share_url
    : buildPublicDiscoverRoomPath(room.ecosystem?.slug)

  const composition = useMemo(
    () => composeRoomCard({ room, publicRoomPath, layoutMode, compact, surface: 'discover' }),
    [room, publicRoomPath, layoutMode, compact]
  )

  const handleEnter = () => {
    navigateWithIntent(navigate, publicRoomPath)
  }

  const eyebrow =
    composition.eyebrowLabel != null ? (
      <DiscoveryCardEyebrow
        label={composition.eyebrowLabel}
        icon={
          composition.isPlatformScope ? (
            <PublicIcon sx={{ fontSize: 14, color: 'var(--game-warning)', opacity: 0.9 }} />
          ) : (
            <GroupsIcon sx={{ fontSize: 14, color: 'var(--game-primary)', opacity: 0.85 }} />
          )
        }
      />
    ) : null

  const subtitle = (
    <>
      <Typography
        variant="caption"
        sx={{
          color: 'var(--game-text-muted)',
          fontSize: '0.75rem',
          display: 'flex',
          alignItems: 'center',
          gap: 0.5,
        }}
      >
        <ForumIcon sx={{ fontSize: 14 }} />
        {composition.activityText}
      </Typography>
      {composition.showSubscribers && (
        <Typography
          variant="caption"
          sx={{
            color: 'var(--game-text-muted)',
            fontSize: '0.75rem',
            display: 'flex',
            alignItems: 'center',
            gap: 0.5,
            ml: 1.5,
          }}
        >
          <PeopleIcon sx={{ fontSize: 14 }} />
          {room.subscriber_count} {room.subscriber_count === 1 ? 'subscriber' : 'subscribers'}
        </Typography>
      )}
    </>
  )

  return (
    <DiscoveryCatalogCard
      composition={composition}
      layoutMode={layoutMode}
      compact={compact}
      dataAgentId={`room-${room.id}`}
      dataAgentSection="public-room-card"
      slots={{
        eyebrow,
        title: (
          <DiscoveryCardHeader
            icon={
              <MeetingRoomIcon
                sx={{
                  mt: 0.2,
                  fontSize: 26,
                  color: composition.isPlatformScope ? 'var(--game-warning)' : 'var(--game-primary)',
                  filter: composition.isPlatformScope
                    ? ROOM_CARD_TOKENS.platformIconGlow
                    : ROOM_CARD_TOKENS.ecosystemIconGlow,
                }}
              />
            }
            title={room.display_name}
            badges={
              <EntityBadges
                featured={room.featured}
                isSystem={room.is_system_room}
                isPlatform={composition.isPlatformScope}
                size="small"
              />
            }
            subtitle={subtitle}
            pt={composition.eyebrowLabel ? 1 : 2}
          />
        ),
        description: room.description ? <DiscoveryCardDescription text={room.description} /> : undefined,
        actions: (
          <DiscoveryCardActionStrip
            label="View Room"
            variant="secondary"
            startIcon={<ForumIcon />}
            agentId={`enter-room-${room.id}`}
            agentAction="enter"
            onClick={(e) => {
              e?.preventDefault()
              e?.stopPropagation()
              handleEnter()
            }}
          />
        ),
      }}
    />
  )
}

export default PublicRoomCard
