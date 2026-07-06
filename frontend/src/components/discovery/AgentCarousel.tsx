import React from 'react'
import { DiscoveryCarousel } from './DiscoveryCarousel'
import { PublicAgentCard } from './PublicAgentCard'


interface AgentCarouselProps {
  title: string;
  subtitle?: string;
  agents: any[];
  /** When true, displays cards in a grid layout instead of a scrollable carousel */
  gridLayout?: boolean;
  /** Enable premium visual effects for landing page usage */
  premium?: boolean;
  /** Lighter cards for dense carousels (e.g. landing): trim secondary metadata blocks */
  compact?: boolean;
  isAuthenticated?: boolean;
}

export function AgentCarousel({
  title,
  subtitle,
  agents,
  gridLayout = false,
  premium = false,
  compact = false,
  isAuthenticated = false,
}: AgentCarouselProps) {
  return (
    <DiscoveryCarousel
      title={title}
      subtitle={subtitle}
      items={agents}
      gridLayout={gridLayout}
      cardSize="wide"
      getItemKey={(agent) => agent.id}
      renderCard={(agent) => {
        const ecosystemSlug = agent.ecosystem?.slug || 'unknown';
        const ecosystemCanInteract = agent.ecosystem?.can_interact !== false;

        return (
          <PublicAgentCard
            agent={agent}
            ecosystemSlug={ecosystemSlug}
            ecosystemCanInteract={ecosystemCanInteract}
            isAuthenticated={isAuthenticated}
            showEcosystem={true}
            premium={premium}
            compact={compact}
            surface="landing"
            layoutMode={gridLayout ? 'grid' : 'comfortable'}
          />
        );
      }}
    />
  );
}
