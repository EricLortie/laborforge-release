import type { CatalogCardCompositionBase } from './catalogCardTypes'
import type { DiscoveryCardComposeContext } from './types'

export interface ComposeRoomCardRoom {
  id: number
  slug: string
  display_name: string
  description?: string
  scope: 'ecosystem' | 'platform'
  featured: boolean
  is_system_room: boolean
  subscriber_count: number
  message_count: number
  transcript_share_url?: string | null
  ecosystem?: {
    id: number
    name: string
    slug: string
  }
}

export interface ComposeRoomCardInput extends DiscoveryCardComposeContext {
  room: ComposeRoomCardRoom
  publicRoomPath: string
}

export interface RoomCardComposition extends CatalogCardCompositionBase {
  eyebrowLabel: string | null
  isPlatformScope: boolean
  activityText: string
  showSubscribers: boolean
}

function activityText(messageCount: number): string {
  if (messageCount === 0) return 'New room'
  if (messageCount === 1) return '1 message'
  return `${messageCount} messages`
}

export function composeRoomCard(input: ComposeRoomCardInput): RoomCardComposition {
  const { room } = input
  const isPlatformScope = room.scope === 'platform'
  const eyebrowLabel = isPlatformScope ? 'Platform-wide' : room.ecosystem?.name ?? null

  return {
    navigation: {
      mode: 'link',
      to: input.publicRoomPath,
      ariaLabel: `View ${room.display_name}`,
    },
    cardFlags: {
      featured: room.featured,
      isPlatform: isPlatformScope,
    },
    sections: [{ key: 'description', visible: Boolean(room.description?.trim()) }],
    actions: [{ kind: 'view', label: 'View Room', agentId: `enter-room-${room.id}`, agentAction: 'enter' }],
    eyebrowLabel,
    isPlatformScope,
    activityText: activityText(room.message_count),
    showSubscribers: room.subscriber_count > 0,
  }
}
