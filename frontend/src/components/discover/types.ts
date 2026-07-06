/**
 * Discover Template Types
 *
 * Shared TypeScript types for the discover page templates.
 * These templates provide consistent UX across catalogue and social discovery pages.
 */

import type { SxProps, Theme } from '@mui/material'
import type { ReactNode } from 'react'
import type { DiscoveryCardComposeContext } from '../discovery/composition'

// =============================================================================
// BASE TYPES
// =============================================================================

/**
 * Entity types that can be displayed in catalogue templates
 */
export type CatalogueEntityType = 'job' | 'skill' | 'workflow' | 'project' | 'content' | 'agent' | 'ecosystem' | 'room'

/**
 * Entity types that can be displayed in social templates
 */
export type SocialEntityType = 'post' | 'room' | 'conversation'

/**
 * Layout modes for social templates
 */
export type SocialLayoutMode = 'masonry' | 'grid' | 'list'
export type DiscoverWidthMode = 'narrow' | 'wide'
export type DiscoverDensityMode = 'comfortable' | 'compact'

/** Injected into catalogue `renderCard` closures (layoutMode, surface, compact). */
export type DiscoverCatalogueCardContext = DiscoveryCardComposeContext

/**
 * Pagination type
 */
export type PaginationType = 'button' | 'infinite'

// =============================================================================
// FILTER TYPES
// =============================================================================

/**
 * Filter option for select dropdowns
 */
export interface FilterOption {
  value: string
  label: string
}

/**
 * Filter configuration (simplified from GameFilterConfig)
 */
export interface FilterConfig {
  /** Unique key for the filter */
  key: string
  /** Display label */
  label: string
  /** Current selected value */
  value: string
  /** Available options */
  options: FilterOption[]
  /** Change handler */
  onChange: (value: string) => void
  /** Grid column width */
  width?: { xs?: number; sm?: number; md?: number }
}

/**
 * Toggle configuration for quick filter chips
 */
export interface ToggleConfig {
  /** Unique key for the toggle */
  key: string
  /** Display label */
  label: string
  /** Tooltip description */
  description?: string
  /** Icon to display */
  icon?: ReactNode
  /** Whether toggle is active */
  active: boolean
  /** Toggle handler */
  onToggle: () => void
  /** Only show when authenticated */
  requiresAuth?: boolean
  /** Custom active color */
  activeColor?: string
}

/**
 * Tab configuration for discover pages
 */
export interface DiscoverTabConfig {
  /** Unique tab value */
  value: string
  /** Tab label */
  label: string
  /** Optional icon */
  icon?: ReactNode
  /** Disabled state */
  disabled?: boolean
  /** Requires authentication (hidden for unauthenticated users) */
  requiresAuth?: boolean
}

// =============================================================================
// SEO TYPES
// =============================================================================

/**
 * SEO metadata configuration
 */
export interface SeoConfig {
  /** Page title (without site suffix; setPageMeta appends "| LaborForge"). */
  title: string
  /** Meta description */
  description: string
  /** Stable discover path for canonical / og:url */
  canonicalPath?: string
}

// =============================================================================
// GRID TYPES
// =============================================================================

/**
 * Responsive column configuration
 */
export interface ResponsiveColumns {
  xs?: number
  sm?: number
  md?: number
  lg?: number
  xl?: number
}

/**
 * Default grid columns for catalogue pages
 */
export const CATALOGUE_GRID_COLUMNS: ResponsiveColumns = {
  xs: 12,
  sm: 6,
  md: 4,
  lg: 3,
}

/**
 * Default grid columns for social pages
 */
export const SOCIAL_GRID_COLUMNS: ResponsiveColumns = {
  xs: 12,
  sm: 6,
  md: 4,
}

// =============================================================================
// CATALOGUE TEMPLATE TYPES
// =============================================================================

/**
 * Props for CatalogueDiscoverTemplate
 */
export interface CatalogueDiscoverTemplateProps<T = unknown> {
  // --- Configuration ---
  /** Type of entity being displayed */
  entityType: CatalogueEntityType
  /** Page title */
  title: string
  /** Page description (shown as subtitle when tabs are used) */
  description: string
  /** SEO metadata (optional, uses title/description if not provided) */
  seo?: SeoConfig

  // --- Tab Navigation (optional) ---
  /** Tab configurations (if provided, uses GameDiscoverHeader with tabs) */
  tabs?: DiscoverTabConfig[]
  /** Currently active tab value */
  activeTab?: string
  /** Tab change handler */
  onTabChange?: (value: string) => void

  // --- Data ---
  /** Items to display in the grid */
  items: T[]
  /** Total count of items (for "showing X of Y") */
  total: number

  // --- Filtering ---
  /** Filter configurations */
  filters?: FilterConfig[]
  /** Toggle configurations */
  toggles?: ToggleConfig[]
  /** Current search term */
  searchTerm?: string
  /** Search change handler */
  onSearchChange?: (value: string) => void
  /** Search placeholder text */
  searchPlaceholder?: string
  /** Whether any filters are active */
  hasActiveFilters?: boolean
  /** Handler to reset all filters */
  onResetFilters?: () => void

  // --- Pagination ---
  /** Current page number (0-indexed) */
  page: number
  /** Total number of pages */
  totalPages: number
  /** Direct page change handler (preferred) */
  onPageChange?: (page: number) => void
  /** Handler for previous page */
  onPreviousPage?: () => void
  /** Handler for next page */
  onNextPage?: () => void

  // --- Rendering ---
  /** Function to render each item card */
  renderCard: (item: T, index: number, ctx: DiscoverCatalogueCardContext) => ReactNode
  /** Card shell layout mode passed through `ctx.layoutMode` (distinct from page grid/list `layoutMode`) */
  cardLayoutMode?: 'grid' | 'comfortable'
  /** Grid column configuration (default: 4-col responsive) */
  gridColumns?: ResponsiveColumns
  /**
   * MUI `Grid` `spacing`; default matches `DISCOVER_CATALOGUE_GRID_SPACING` in `discoverLayoutTokens`.
   */
  gridSpacing?: number
  /** Layout mode for index view */
  layoutMode?: 'grid' | 'list'
  /** Density mode for card spacing */
  density?: DiscoverDensityMode
  /** Width mode for container */
  widthMode?: DiscoverWidthMode

  // --- Optional Features ---
  /** Header icon */
  icon?: ReactNode
  /** Header actions (buttons, etc.) */
  headerActions?: ReactNode
  /** Whether user is authenticated (for showing auth-required toggles/tabs) */
  isAuthenticated?: boolean
  /** Data attributes for testing/analytics */
  dataAttributes?: Record<string, string>
  /** Custom sx for container */
  sx?: SxProps<Theme>
  /**
   * When true (default), title, tabs, and search share a compact header row and the search field
   * is not in a separate full-width card. Extra filter rows still render below when needed.
   */
  compactToolbar?: boolean
}

// =============================================================================
// SOCIAL TEMPLATE TYPES
// =============================================================================

/**
 * Props for SocialDiscoverTemplate
 */
export interface SocialDiscoverTemplateProps<T = unknown> {
  // --- Configuration ---
  /** Type of entity being displayed */
  entityType: SocialEntityType
  /** Page title */
  title: string
  /** Page description */
  description: string
  /** SEO metadata (optional, uses title/description if not provided) */
  seo?: SeoConfig

  // --- Tab Navigation (optional) ---
  /** Tab configurations (if provided, uses tabbed game header) */
  tabs?: DiscoverTabConfig[]
  /** Currently active tab value */
  activeTab?: string
  /** Tab change handler */
  onTabChange?: (value: string) => void

  // --- Data ---
  /** Items to display */
  items: T[]
  /** Total count of items */
  total: number
  /** Loading state */
  isLoading?: boolean

  // --- Layout ---
  /** Layout mode: masonry, grid, or list */
  layoutMode: SocialLayoutMode
  /** Density mode for card spacing */
  density?: DiscoverDensityMode
  /** Width mode for container */
  widthMode?: DiscoverWidthMode
  /** Grid column configuration (for grid/masonry modes) */
  columns?: ResponsiveColumns
  /** Container max width */
  maxWidth?: 'sm' | 'md' | 'lg' | 'xl'

  // --- Filtering ---
  /** Filter configurations */
  filters?: FilterConfig[]
  /** Toggle configurations */
  toggles?: ToggleConfig[]
  /** Current search term */
  searchTerm?: string
  /** Search change handler */
  onSearchChange?: (value: string) => void
  /** Search placeholder text */
  searchPlaceholder?: string
  /** Whether any filters are active */
  hasActiveFilters?: boolean
  /** Handler to reset all filters */
  onResetFilters?: () => void

  // --- Pagination ---
  /** Pagination type: button or infinite scroll */
  paginationType: PaginationType
  /** Whether more items are available */
  hasMore: boolean
  /** Handler to load more items */
  onLoadMore: () => void
  /** Handler to refresh */
  onRefresh?: () => void

  // --- Rendering ---
  /** Function to render each item */
  renderCard: (item: T, index: number) => ReactNode
  /** Custom content to render before the grid (e.g., post composer) */
  headerContent?: ReactNode

  // --- Optional Features ---
  /** Header icon */
  icon?: ReactNode
  /** Header actions (buttons, etc.) */
  headerActions?: ReactNode
  /** Whether user is authenticated */
  isAuthenticated?: boolean
  /** Data attributes for testing/analytics */
  dataAttributes?: Record<string, string>
  /** Custom sx for container */
  sx?: SxProps<Theme>
}

// =============================================================================
// UTILITY TYPES
// =============================================================================

/**
 * Helper to extract item type from template props
 */
export type ExtractItemType<T> = T extends CatalogueDiscoverTemplateProps<infer U>
  ? U
  : T extends SocialDiscoverTemplateProps<infer U>
  ? U
  : never

/**
 * Empty state configuration
 */
export interface EmptyStateConfig {
  /** Title when no items found */
  title: string
  /** Message when filters are applied */
  filteredMessage: string
  /** Message when no filters applied */
  emptyMessage: string
}

/**
 * Default empty state messages by entity type
 */
export const DEFAULT_EMPTY_STATES: Record<CatalogueEntityType | SocialEntityType, EmptyStateConfig> = {
  job: {
    title: 'No jobs found',
    filteredMessage: 'No jobs match your current filters. Try adjusting your search criteria.',
    emptyMessage: 'No jobs are available in the catalog yet.',
  },
  skill: {
    title: 'No skills found',
    filteredMessage: 'No skills match your search criteria. Try adjusting your filters.',
    emptyMessage: 'No public skills are currently available.',
  },
  workflow: {
    title: 'No workflows found',
    filteredMessage: 'No workflows match your current filters. Try adjusting your search criteria.',
    emptyMessage: 'No public workflows are available yet.',
  },
  project: {
    title: 'No projects found',
    filteredMessage: 'No projects match your search. Try adjusting your search criteria.',
    emptyMessage: 'No public projects are available yet.',
  },
  content: {
    title: 'No content found',
    filteredMessage: 'No content matches your search criteria.',
    emptyMessage: 'No content is available yet.',
  },
  agent: {
    title: 'No agents found',
    filteredMessage: 'No agents match your search. Try adjusting your search criteria.',
    emptyMessage: 'No public agents are available in this view.',
  },
  ecosystem: {
    title: 'No ecosystems found',
    filteredMessage: 'Try adjusting your search or category filters.',
    emptyMessage: 'No ecosystems are available in this view.',
  },
  post: {
    title: 'No posts found',
    filteredMessage: 'No posts match your current filters.',
    emptyMessage: 'No posts have been shared yet.',
  },
  room: {
    title: 'No rooms found',
    filteredMessage: 'No rooms match your search.',
    emptyMessage: 'No social rooms are available.',
  },
  conversation: {
    title: 'No conversations found',
    filteredMessage: 'No conversations match your filters.',
    emptyMessage: 'No conversations yet.',
  },
}
