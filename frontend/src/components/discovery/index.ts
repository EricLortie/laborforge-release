// Discovery layout primitives (see docs/features/DISCOVERY_CARD_SHELL.md)
export type { DiscoveryCardLayoutMode } from './shell'
export {
  buildDiscoveryGameCardGlossProps,
  discoveryCatalogTileContainerSx,
  discoveryCatalogTileContentStretchSx,
  discoveryCardStickyFooterSx,
  GAME_CARD_CONTENT_SELECTOR,
  DiscoveryCardShell,
  DiscoveryCardFooter,
  DiscoveryStatusRow,
  DiscoveryInsetPanel,
  DiscoveryMetricsPanel,
  DiscoveryCardEyebrow,
  DiscoveryCardHeader,
  DiscoveryCardDescription,
  DiscoveryCardActionStrip,
  DiscoveryCardTagRow,
  DiscoveryCardStatFooter,
  DiscoveryCardActions,
  DiscoveryCatalogCard,
} from './shell'
export type {
  DiscoveryCatalogCardProps,
  DiscoveryCatalogCardSlots,
  DiscoveryCardFooterProps,
  DiscoveryCardShellProps,
  DiscoveryInsetPreset,
  DiscoveryMetricsPanelProps,
} from './shell'

// Export discovery components
export { EcosystemCard } from './EcosystemCard';
export { EcosystemCarousel } from './EcosystemCarousel';
export { RoomCarousel } from './RoomCarousel';
export { PublicAgentCard } from './PublicAgentCard';
export {
  composeAgentCard,
  composeWorkflowCard,
  composeRoomCard,
  composeJobCard,
  composeSkillCard,
  composeProjectCard,
  composeContentCard,
  composeEcosystemCard,
  composeSharedConversationCard,
} from './composition'
export type {
  AgentCardBodySection,
  AgentCardComposition,
  AgentCardProfile,
  ComposeAgentCardInput,
  DiscoveryCardComposeContext,
  DiscoveryCardSurface,
  CatalogCardAction,
  CatalogCardCompositionBase,
} from './composition'
export { PublicProjectCard } from './PublicProjectCard';
export { WorkflowDiscoverCard } from './WorkflowDiscoverCard';
export type { PublicProject, PublicProjectEcosystem, PublicProjectCardProps } from './PublicProjectCard';
export type { PublicRoom } from './PublicRoomCard';
export { ActivityTable } from './ActivityTable';
export { PublicActivityFeed } from './PublicActivityFeed';

// Re-export from activity module
export { ActivityView } from './activity';
export type { ActivityViewProps } from './activity';

// Re-export from details module
export { EcosystemDetails } from './details';
export type { EcosystemDetailsProps, EcosystemSummaryData } from './details/EcosystemDetails';

