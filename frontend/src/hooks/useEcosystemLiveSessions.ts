import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { SocialRoomCardItem } from '../components/social/SocialRoomCard'
import { normalizePublicDiscoverUrl } from '../utils/publicDiscoverLinks'

/**
 * useEcosystemLiveSessions — exposes a "what's live right now" summary for the
 * ecosystem hero's Watch-live pill and any consumer that wants a single number.
 *
 * Until the backend grows a dedicated `/live` endpoint we infer "alive" from
 * the existing public-rooms list: a public room with any room metadata is the
 * tenant's currently-running social surface. The count is the room count;
 * the `primaryHref` is the first room's public URL so the CTA can deep-link
 * the visitor straight in.
 *
 * The query is cheap (one cached GET, 30 s stale) and re-validates on window
 * focus so a visitor who's been on the page for a while gets a fresh count
 * when they tab back. Returns null/0 in a way the consumer can render
 * conditionally — never throws on a missing ecosystem.
 */

export interface EcosystemLiveSessionsSummary {
  /** Count of currently-public rooms. */
  roomCount: number
  /** Deep-link target for the first live room, suitable for the Watch-live pill href. */
  primaryHref: string | null
  /** Plain count for the pill copy: e.g. "Watch live · 2 rooms". */
  label: string | null
}

export function useEcosystemLiveSessions(slug: string | undefined): {
  data: EcosystemLiveSessionsSummary
  isLoading: boolean
} {
  const { data, isLoading } = useQuery({
    queryKey: ['ecosystem-live-sessions', slug ?? null],
    enabled: !!slug,
    queryFn: async () => {
      // limit=6 so we get a useful sample without overpaying; we only need the
      // count and the first row.
      const response = await api.get(`/api/public/ecosystems/${slug}/rooms`, {
        params: { limit: 6, skip: 0 },
      })
      const results: SocialRoomCardItem[] = response.data?.results ?? []
      return results
    },
    staleTime: 30_000,
    refetchOnWindowFocus: true,
  })

  const rooms = data ?? []
  const roomCount = rooms.length
  const primary = rooms[0]
  const primaryHref = primary
    ? deriveRoomHref(slug, primary)
    : null
  const label =
    roomCount > 0
      ? roomCount === 1
        ? 'Watch live · 1 room'
        : `Watch live · ${roomCount} rooms`
      : null

  return {
    data: { roomCount, primaryHref, label },
    isLoading,
  }
}

function deriveRoomHref(
  slug: string | undefined,
  room: SocialRoomCardItem,
): string | null {
  if (!slug) return null
  // Prefer the public transcript-share path when the room is publicly shareable
  // so anonymous visitors can view without joining; falls back to the room slug.
  if (room.transcript_share_url) {
    return normalizePublicDiscoverUrl(room.transcript_share_url)
  }
  const conversationSlug = room.conversation_slug
  if (conversationSlug) {
    return `/discover/ecosystem/${encodeURIComponent(slug)}/room/${encodeURIComponent(conversationSlug)}`
  }
  return null
}
