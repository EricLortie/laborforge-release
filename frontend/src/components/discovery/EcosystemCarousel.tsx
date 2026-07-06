import React from 'react'
import type { SxProps, Theme } from '@mui/material'
import { DISCOVERY_ITEM_SX, DiscoveryCarousel } from './DiscoveryCarousel'
import { EcosystemCard } from './EcosystemCard'


// Grid mode: exactly 1/3 width on desktop (accounting for 2 gaps of 24px each)
// Full width on mobile, 1/2 on tablet
const gridItemSx: SxProps<Theme> = {
  width: { xs: '100%', sm: 'calc(50% - 12px)', md: 'calc(33.333% - 16px)' },
  minWidth: { xs: 280, md: 320, lg: 340 },
  flexShrink: 0,
  flexGrow: 0
}

// Featured carousel mode: near-full-width cards on small screens
const featuredCarouselItemSx: SxProps<Theme> = {
  width: { xs: 'calc(100vw - 56px)', sm: 'calc(50vw - 40px)', md: 400, lg: 440 },
  minWidth: { xs: 280, md: 360, lg: 400 },
  maxWidth: { xs: 450, md: 480, lg: 500 },
  flexShrink: 0
}

interface EcosystemCarouselProps {
  title: string;
  subtitle?: string;
  ecosystems: any[];
  featured?: boolean;
  // Optional, to control button rendering per card
  currentUserEcosystemIds?: number[];
  isAuthenticated?: boolean;
  /** When true, displays cards in a grid layout (1/3 width each) instead of a scrollable carousel */
  gridLayout?: boolean;
  /** Enable premium visual effects for landing page usage */
  premium?: boolean;
}

export function EcosystemCarousel({
  title,
  subtitle,
  ecosystems,
  featured = false,
  currentUserEcosystemIds = [],
  isAuthenticated = false,
  gridLayout = false,
  premium = false
}: EcosystemCarouselProps) {
  return (
    <DiscoveryCarousel
      title={title}
      subtitle={subtitle}
      items={ecosystems}
      gridLayout={gridLayout}
      featured={featured}
      itemSx={{
        grid: gridItemSx,
        carousel: featured ? featuredCarouselItemSx : DISCOVERY_ITEM_SX.wide.carousel
      }}
      getItemKey={(ecosystem) => ecosystem.id}
      renderCard={(ecosystem) => (
        <EcosystemCard
          ecosystem={ecosystem}
          featured={featured}
          isAuthenticated={isAuthenticated}
          isMember={currentUserEcosystemIds.includes(ecosystem.id)}
          premium={premium}
          layoutMode={gridLayout ? 'grid' : 'comfortable'}
        />
      )}
    />
  );
}
