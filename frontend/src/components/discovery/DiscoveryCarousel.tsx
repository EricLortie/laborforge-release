import React, { useRef } from 'react'
import ChevronLeft from '@mui/icons-material/ChevronLeft'
import ChevronRight from '@mui/icons-material/ChevronRight'
import { Box, IconButton, Typography } from '@mui/material'
import type { SxProps, Theme } from '@mui/material'
import { useHorizontalWheelPassthrough } from '../../hooks/useHorizontalWheelPassthrough'

/**
 * DiscoveryCarousel
 *
 * Shared scaffold for the discovery/landing carousels (agents, content,
 * ecosystems, jobs, rooms, skills). Renders the section header, hover-reveal
 * chevron navigation, and the grid/carousel item containers; the caller
 * supplies the card via `renderCard`.
 *
 * The per-entity carousels (AgentCarousel, SkillsCarousel, ...) are thin
 * typed wrappers around this component — keep their prop contracts stable
 * and put shared layout changes here.
 */

interface ItemSxPair {
  grid: SxProps<Theme>
  carousel: SxProps<Theme>
}

/** Wider cards used by agent / content / job carousels. */
const WIDE_ITEM_SX: ItemSxPair = {
  grid: {
    // Grid mode: responsive widths
    width: { xs: '100%', sm: 'calc(50% - 12px)', md: 'calc(33.333% - 16px)', lg: 'calc(25% - 18px)' },
    minWidth: { xs: 280, md: 320, lg: 340 },
    flexShrink: 0,
    flexGrow: 0
  },
  carousel: {
    // Carousel mode: responsive width cards - wider on larger screens
    width: { xs: 280, sm: 320, md: 360, lg: 400 },
    minWidth: { xs: 280, sm: 320 },
    maxWidth: { xs: 320, sm: 360, md: 400, lg: 440 },
    flexShrink: 0
  }
}

/** Narrower cards used by skills / room carousels. */
const NARROW_ITEM_SX: ItemSxPair = {
  grid: {
    width: { xs: '100%', sm: 'calc(50% - 12px)', md: 'calc(33.333% - 16px)', lg: 'calc(25% - 18px)' },
    minWidth: { xs: 280, md: 300, lg: 320 },
    flexShrink: 0,
    flexGrow: 0
  },
  carousel: {
    width: { xs: 280, sm: 300, md: 320 },
    minWidth: { xs: 280, sm: 300 },
    maxWidth: { xs: 300, sm: 320, md: 340 },
    flexShrink: 0
  }
}

export const DISCOVERY_ITEM_SX = {
  wide: WIDE_ITEM_SX,
  narrow: NARROW_ITEM_SX
} as const

const navButtonSx = (side: 'left' | 'right'): SxProps<Theme> => ({
  position: 'absolute',
  [side]: 0,
  top: '50%',
  transform: 'translateY(-50%)',
  zIndex: 2,
  bgcolor: 'color-mix(in srgb, var(--game-surface-dark) 88%, transparent)',
  color: 'white',
  opacity: 0,
  transition: 'opacity 0.3s',
  '&:hover': {
    bgcolor: 'color-mix(in srgb, var(--game-surface-medium) 94%, transparent)'
  },
  display: { xs: 'none', md: 'flex' }
})

interface DiscoverySectionHeaderProps {
  title: string
  subtitle?: string
  /** Featured hero sections use a larger heading. */
  featured?: boolean
}

export function DiscoverySectionHeader({ title, subtitle, featured = false }: DiscoverySectionHeaderProps) {
  return (
    <Box sx={{ mb: 2, px: { xs: 2, md: 4 } }}>
      <Typography
        variant={featured ? 'h4' : 'h5'}
        component="h2"
        sx={{
          fontWeight: 600,
          mb: subtitle ? 0.5 : 0,
          fontFamily: 'var(--game-font-heading, inherit)',
          color: 'var(--game-text-primary, inherit)',
          letterSpacing: '0.03em'
        }}
      >
        {title}
      </Typography>
      {subtitle && (
        <Typography
          variant="body2"
          sx={{
            color: 'var(--game-text-secondary, text.secondary)',
            fontFamily: 'var(--game-font-body, inherit)'
          }}
        >
          {subtitle}
        </Typography>
      )}
    </Box>
  )
}

export interface DiscoveryCarouselProps<T> {
  title: string
  subtitle?: string
  items: T[] | null | undefined
  /** Stable React key per item. */
  getItemKey: (item: T) => React.Key
  /** Renders the card for one item. */
  renderCard: (item: T) => React.ReactNode
  /** When true, displays cards in a grid layout instead of a scrollable carousel */
  gridLayout?: boolean
  /** Card width preset; 'wide' for agent/content/job cards, 'narrow' for skill/room cards. */
  cardSize?: 'wide' | 'narrow'
  /** Featured hero styling: larger heading, section margin, and scroll step. */
  featured?: boolean
  /** Exact per-item wrapper sx override (both layouts); takes precedence over cardSize. */
  itemSx?: ItemSxPair
}

export function DiscoveryCarousel<T>({
  title,
  subtitle,
  items,
  getItemKey,
  renderCard,
  gridLayout = false,
  cardSize = 'wide',
  featured = false,
  itemSx
}: DiscoveryCarouselProps<T>) {
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  // Let vertical wheel-scroll pass through to the page instead of being eaten
  // by overflowX:auto on Windows. See useHorizontalWheelPassthrough docblock.
  useHorizontalWheelPassthrough(scrollContainerRef)

  const scroll = (direction: 'left' | 'right') => {
    if (scrollContainerRef.current) {
      const scrollAmount = featured ? 800 : 600
      const newScrollLeft = scrollContainerRef.current.scrollLeft +
        (direction === 'right' ? scrollAmount : -scrollAmount)

      scrollContainerRef.current.scrollTo({
        left: newScrollLeft,
        behavior: 'smooth'
      })
    }
  }

  if (!items || items.length === 0) {
    return null
  }

  const resolvedItemSx = itemSx ?? DISCOVERY_ITEM_SX[cardSize]

  return (
    <Box sx={{ position: 'relative', mb: featured ? 6 : 4 }}>
      <DiscoverySectionHeader title={title} subtitle={subtitle} featured={featured} />

      {/* Carousel/Grid Container */}
      <Box sx={{ position: 'relative', '&:hover .carousel-nav': { opacity: 1 } }}>
        {/* Left Navigation - hidden in grid layout */}
        {!gridLayout && (
          <IconButton className="carousel-nav" onClick={() => scroll('left')} sx={navButtonSx('left')}>
            <ChevronLeft />
          </IconButton>
        )}

        {/* Content - Grid or Scrollable */}
        <Box
          ref={scrollContainerRef}
          sx={gridLayout ? {
            // Grid layout: responsive cards with flex wrap
            display: 'flex',
            flexWrap: 'wrap',
            gap: 3,
            px: { xs: 2, md: 4 },
            py: 1,
            justifyContent: 'center'
          } : {
            // Carousel layout: horizontal scroll
            display: 'flex',
            gap: { xs: 2.5, sm: 2 },
            overflowX: 'auto',
            scrollbarWidth: 'none',
            '&::-webkit-scrollbar': { display: 'none' },
            px: { xs: 3, md: 4 },
            py: 1
          }}
        >
          {items.map((item) => (
            <Box
              key={getItemKey(item)}
              sx={gridLayout ? resolvedItemSx.grid : resolvedItemSx.carousel}
            >
              {renderCard(item)}
            </Box>
          ))}
        </Box>

        {/* Right Navigation - hidden in grid layout */}
        {!gridLayout && (
          <IconButton className="carousel-nav" onClick={() => scroll('right')} sx={navButtonSx('right')}>
            <ChevronRight />
          </IconButton>
        )}
      </Box>
    </Box>
  )
}
