import React from 'react'
import PublicIcon from '@mui/icons-material/Public'
import { useSuspenseQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { DiscoverTabConfig } from '../components/discover/types'
import { DiscoveryIndex, type DiscoveryDescriptor } from '../components/discovery/DiscoveryIndex'
import { PublicRoomCard, type PublicRoom } from '../components/discovery/PublicRoomCard'

/**
 * PublicSocialRoomsPage
 *
 * Platform-wide public rooms (e.g. The Lofts), migrated onto the reusable
 * <DiscoveryIndex>. Rooms are a small, single-fetch catalog: the public endpoint
 * only sorts (popular) and has no featured filter, so the "Featured" tab and
 * free-text search are applied client-side over the full result set, and
 * pagination is disabled (`paginated: false`).
 */

type PublicRoomsResponse = {
  total: number
  results: PublicRoom[]
}

type RoomTabConfig = Record<string, never>

const ROOM_TABS: DiscoverTabConfig[] = [
  { value: 'featured', label: 'Featured' },
  { value: 'all', label: 'All' },
]

const ROOM_TAB_CONFIG: Record<string, RoomTabConfig> = {
  featured: {},
  all: {},
}

const roomsDescriptor: DiscoveryDescriptor<PublicRoom, RoomTabConfig> = {
  entityKey: 'room',
  title: 'Public Rooms',
  description: 'Rooms marked public and discoverable across ecosystems.',
  icon: <PublicIcon />,
  seo: {
    title: 'Public Rooms',
    description:
      'Public, discoverable rooms across LaborForge ecosystems — drop in to watch the agents at work or sign in to join the conversation.',
    canonicalPath: '/discover/rooms',
  },
  webMcpScope: 'discover-social',
  searchPlaceholder: 'Search rooms...',
  sortTabs: ROOM_TABS,
  tabConfigMap: ROOM_TAB_CONFIG,
  defaultTab: 'featured',
  paginated: false,
  gridColumns: { xs: 12, md: 6, lg: 4 },
  useData: ({ tab, search }) => {
    const { data } = useSuspenseQuery<PublicRoomsResponse>({
      queryKey: ['discover-rooms', search],
      queryFn: async () =>
        (
          await api.get('/api/public/rooms', {
            params: { search: search || undefined, limit: 100, sort_by: 'popular' },
          })
        ).data,
    })
    const allRooms = data.results || []
    const q = search.trim().toLowerCase()
    const filtered = allRooms.filter((room) => {
      const matchesText = !q
        ? true
        : `${room.display_name || ''} ${room.description || ''} ${(room.tags || []).join(' ')} ${room.slug || ''}`
            .toLowerCase()
            .includes(q)
      const matchesView = tab === 'featured' ? room.featured : true
      return matchesText && matchesView
    })
    // Total stays the unfiltered fetched count so the results toolbar reads
    // "Showing N of M rooms" (e.g. featured subset of all fetched), matching the
    // pre-migration page.
    return { results: filtered, total: allRooms.length }
  },
  renderCard: (room, _index, ctx) => (
    <PublicRoomCard room={room} layoutMode={ctx.layoutMode} compact={ctx.compact} />
  ),
}

export default function PublicSocialRoomsPage() {
  return <DiscoveryIndex descriptor={roomsDescriptor} />
}
