import React from 'react'
import { DiscoveryCarousel } from './DiscoveryCarousel'
import { PublicContentCard, PublicContentCardItem } from './PublicContentCard'


interface ContentCarouselProps {
  title: string;
  subtitle?: string;
  content: PublicContentCardItem[];
  /** When true, displays cards in a grid layout instead of a scrollable carousel */
  gridLayout?: boolean;
  /** Enable premium visual effects for landing page usage */
  premium?: boolean;
}

export function ContentCarousel({
  title,
  subtitle,
  content,
  gridLayout = false,
  premium = false,
}: ContentCarouselProps) {
  return (
    <DiscoveryCarousel
      title={title}
      subtitle={subtitle}
      items={content}
      gridLayout={gridLayout}
      cardSize="wide"
      getItemKey={(item) => item.id}
      renderCard={(item) => (
        <PublicContentCard
          item={item}
          ecosystemSlug={item.ecosystem_slug || 'unknown'}
          showEcosystem={true}
          premium={premium}
        />
      )}
    />
  );
}
