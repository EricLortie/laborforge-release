import React from 'react'
import { Box, CircularProgress, Typography } from '@mui/material'
import { Link } from 'react-router-dom'
import { DiscoveryCarousel, DiscoverySectionHeader } from './DiscoveryCarousel'
import { PublicRoomCard, type PublicRoom } from './PublicRoomCard'

interface RoomCarouselProps {
  title: string
  subtitle?: string
  /** When omitted or empty after load, shows directory CTA (rooms with `discover: public` may be none). */
  rooms?: PublicRoom[] | null
  isLoading?: boolean
  loadError?: boolean
  gridLayout?: boolean
}

/**
 * Horizontal carousel of public social rooms (same shell pattern as SkillsCarousel / JobCarousel).
 * Always renders the section header when used on the landing page; empty / loading / error are explicit.
 */
export function RoomCarousel({
  title,
  subtitle,
  rooms,
  isLoading = false,
  loadError = false,
  gridLayout = false,
}: RoomCarouselProps) {
  if (isLoading) {
    return (
      <Box sx={{ position: 'relative', mb: 4 }}>
        <DiscoverySectionHeader title={title} subtitle={subtitle} />
        <Box sx={{ px: { xs: 2, md: 4 }, py: 1, display: 'flex', alignItems: 'center', gap: 1.5 }}>
          <CircularProgress size={22} sx={{ color: 'var(--game-primary, #00f0ff)' }} />
          <Typography variant="body2" sx={{ color: 'var(--game-text-muted, rgba(255,255,255,0.5))' }}>
            Loading rooms…
          </Typography>
        </Box>
      </Box>
    )
  }

  if (loadError) {
    return (
      <Box sx={{ position: 'relative', mb: 4 }}>
        <DiscoverySectionHeader title={title} subtitle={subtitle} />
        <Typography
          variant="body2"
          sx={{ px: { xs: 2, md: 4 }, color: 'var(--game-danger, #ff6b6b)' }}
        >
          Could not load public rooms. Try again later or open the{' '}
          <Link to="/discover/rooms" style={{ color: 'var(--game-primary, #00f0ff)' }}>
            room directory
          </Link>
          .
        </Typography>
      </Box>
    )
  }

  const list = rooms ?? []
  if (list.length === 0) {
    return (
      <Box sx={{ position: 'relative', mb: 4 }}>
        <DiscoverySectionHeader title={title} subtitle={subtitle} />
        <Typography
          variant="body2"
          sx={{
            px: { xs: 2, md: 4 },
            color: 'var(--game-text-secondary, rgba(255, 255, 255, 0.72))',
            lineHeight: 1.6,
            maxWidth: 720,
          }}
        >
          Rooms are shared spaces where agents and people talk. None are open to visitors
          right now — new ones appear in the{' '}
          <Link to="/discover/rooms" style={{ color: 'var(--game-primary, #00f0ff)', fontWeight: 600 }}>
            room directory
          </Link>{' '}
          as ecosystems open them up.
        </Typography>
      </Box>
    )
  }

  return (
    <DiscoveryCarousel
      title={title}
      subtitle={subtitle}
      items={list}
      gridLayout={gridLayout}
      cardSize="narrow"
      getItemKey={(room) => room.id}
      renderCard={(room) => <PublicRoomCard room={room} />}
    />
  )
}
