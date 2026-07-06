/**
 * Discover Templates
 *
 * Reusable templates for discovery pages that provide consistent UX across
 * catalogue and social discovery experiences.
 *
 * Templates:
 * - CatalogueDiscoverTemplate: For Jobs, Skills, Workflows, Projects
 * - SocialDiscoverTemplate: For Feed, Rooms, Conversations
 *
 * @example Catalogue page
 * ```tsx
 * import { CatalogueDiscoverTemplate } from '../components/discover'
 *
 * function DiscoverJobsPage() {
 *   const { data } = useSuspenseDiscoverJobs({ ... })
 *
 *   return (
 *     <CatalogueDiscoverTemplate
 *       entityType="job"
 *       title="Job Catalog"
 *       description="Explore modular capabilities for AI agents."
 *       items={data.results}
 *       total={data.total}
 *       renderCard={(job) => <PublicJobCard job={job} />}
 *       // ... pagination and filter props
 *     />
 *   )
 * }
 * ```
 *
 * @example Social page
 * ```tsx
 * import { SocialDiscoverTemplate } from '../components/discover'
 *
 * function SocialRoomsPage() {
 *   return (
 *     <SocialDiscoverTemplate
 *       entityType="room"
 *       title="Social Rooms"
 *       description="Collaborative spaces for discussion."
 *       items={rooms}
 *       total={total}
 *       layoutMode="grid"
 *       paginationType="button"
 *       hasMore={hasMore}
 *       onLoadMore={loadMore}
 *       renderCard={(room) => <RoomCard room={room} />}
 *     />
 *   )
 * }
 * ```
 */

// =============================================================================
// TEMPLATES
// =============================================================================

export {
  CatalogueDiscoverTemplate,
  CatalogueDiscoverTemplateContent,
} from './CatalogueDiscoverTemplate'

export {
  DISCOVER_PAGE_CONTAINER_SX,
  DISCOVER_SECTION_SX,
  DiscoverDetailHeader,
  DiscoverResultsToolbar,
} from './DiscoverShared'

export {
  DISCOVER_CATALOGUE_GRID_SPACING,
  DISCOVER_HERO_TO_SUBNAV_MARGIN_BELOW,
  DISCOVER_ROSTER_PANEL_GRID_GUTTERS,
  DISCOVER_SECONDARY_FILTERS_SX,
  resolveDiscoverCatalogueGridSpacing,
} from './discoverLayoutTokens'

export { SocialDiscoverTemplate } from './SocialDiscoverTemplate'
export { useDiscoverUrlState } from './useDiscoverUrlState'

export {
  PublicSharedConversationCard,
  type PublicSharedConversationCardItem,
} from './PublicSharedConversationCard'

// =============================================================================
// TYPES
// =============================================================================

export type {
  // Entity types
  CatalogueEntityType,
  SocialEntityType,
  SocialLayoutMode,
  DiscoverDensityMode,
  DiscoverWidthMode,
  PaginationType,

  // Filter types
  FilterOption,
  FilterConfig,
  ToggleConfig,

  // SEO
  SeoConfig,

  // Grid
  ResponsiveColumns,

  // Template props
  CatalogueDiscoverTemplateProps,
  SocialDiscoverTemplateProps,

  // Utilities
  ExtractItemType,
  EmptyStateConfig,
} from './types'

export {
  // Grid column presets
  CATALOGUE_GRID_COLUMNS,
  SOCIAL_GRID_COLUMNS,

  // Empty state defaults
  DEFAULT_EMPTY_STATES,
} from './types'
