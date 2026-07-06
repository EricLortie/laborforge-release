/**
 * Shared types for discovery card composition.
 * Agent-specific logic lives in `composeAgentCard.ts`; other entity cards can follow the same pattern.
 */

/** Where the card is shown — drives density and deduplication rules. */
export type DiscoveryCardSurface = 'landing' | 'ecosystem' | 'discover'

export type { DiscoveryCardLayoutMode } from '../shell'

export interface DiscoveryCardComposeContext {
  surface: DiscoveryCardSurface
  layoutMode: DiscoveryCardLayoutMode
  /** Landing / carousel density */
  compact: boolean
}
