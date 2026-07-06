
/**
 * Discovery Constants
 *
 * Centralized constants for discovery page functionality.
 * Includes sort options, page sizes, filter presets, and layout configurations.
 */

// =============================================================================
// SORT OPTIONS
// =============================================================================

export interface SortOption {
  value: string
  label: string
  description?: string
}

/**
 * Common sort options shared across entity types
 */
export const COMMON_SORT_OPTIONS: SortOption[] = [
  { value: 'popular', label: 'Most Popular', description: 'Sorted by usage and engagement' },
  { value: 'recent', label: 'Recently Added', description: 'Newest items first' },
  { value: 'alphabetical', label: 'Alphabetical', description: 'A to Z' },
]

/**
 * Sort options that include featured
 */
export const FEATURED_SORT_OPTIONS: SortOption[] = [
  { value: 'featured', label: 'Featured First', description: 'Highlighted items first' },
  ...COMMON_SORT_OPTIONS,
]

/**
 * Sort options that include trending
 */
export const TRENDING_SORT_OPTIONS: SortOption[] = [
  { value: 'trending', label: 'Trending', description: 'Hot right now' },
  ...COMMON_SORT_OPTIONS,
]

/**
 * Sort options by entity type
 */
export const ENTITY_SORT_OPTIONS = {
  skills: COMMON_SORT_OPTIONS,
  jobs: COMMON_SORT_OPTIONS,
  workflows: COMMON_SORT_OPTIONS,
  ecosystems: FEATURED_SORT_OPTIONS,
  agents: FEATURED_SORT_OPTIONS,
  rooms: [
    { value: 'active', label: 'Most Active', description: 'By recent activity' },
    ...COMMON_SORT_OPTIONS,
  ],
  content: [
    { value: 'recent', label: 'Recently Published', description: 'Newest content first' },
    { value: 'popular', label: 'Most Viewed', description: 'By view count' },
    { value: 'alphabetical', label: 'Alphabetical', description: 'A to Z' },
  ],
} as const

/**
 * Default sort value by entity type
 */
export const DEFAULT_SORT_VALUES = {
  skills: 'popular',
  jobs: 'popular',
  workflows: 'popular',
  ecosystems: 'featured',
  agents: 'featured',
  rooms: 'active',
  content: 'recent',
} as const

// =============================================================================
// PAGE SIZE OPTIONS
// =============================================================================

export interface PageSizeOption {
  value: number
  label: string
}

/**
 * Standard page size options
 */
export const PAGE_SIZE_OPTIONS: PageSizeOption[] = [
  { value: 12, label: '12' },
  { value: 24, label: '24' },
  { value: 48, label: '48' },
  { value: 96, label: '96' },
]

/**
 * Compact page size options (for dense views)
 */
export const COMPACT_PAGE_SIZE_OPTIONS: PageSizeOption[] = [
  { value: 10, label: '10' },
  { value: 25, label: '25' },
  { value: 50, label: '50' },
  { value: 100, label: '100' },
]

/**
 * Default page sizes by entity type
 */
export const DEFAULT_PAGE_SIZES = {
  skills: 20,
  jobs: 20,
  workflows: 20,
  ecosystems: 12,
  agents: 20,
  rooms: 20,
  content: 24,
} as const

// =============================================================================
// VIEW MODES
// =============================================================================

export type ViewMode = 'grid' | 'list' | 'compact'

export interface ViewModeConfig {
  value: ViewMode
  label: string
  icon: string // Icon name or identifier
  gridProps: {
    xs: number
    sm: number
    md: number
    lg: number
  }
}

/**
 * View mode configurations
 */
export const VIEW_MODE_CONFIGS: Record<ViewMode, ViewModeConfig> = {
  grid: {
    value: 'grid',
    label: 'Grid View',
    icon: 'GridView',
    gridProps: { xs: 12, sm: 6, md: 4, lg: 3 },
  },
  list: {
    value: 'list',
    label: 'List View',
    icon: 'ViewList',
    gridProps: { xs: 12, sm: 12, md: 12, lg: 12 },
  },
  compact: {
    value: 'compact',
    label: 'Compact View',
    icon: 'ViewModule',
    gridProps: { xs: 6, sm: 4, md: 3, lg: 2 },
  },
}

/**
 * Default view mode
 */
export const DEFAULT_VIEW_MODE: ViewMode = 'grid'

// =============================================================================
// QUICK FILTER PRESETS
// =============================================================================

export interface QuickFilterPreset {
  key: string
  label: string
  description?: string
  icon?: string
  /** Filter parameters to apply */
  params: Record<string, string | boolean | number>
}

/**
 * Quick filter presets by entity type
 */
export const QUICK_FILTER_PRESETS = {
  skills: [
    { key: 'verified', label: 'Verified', description: 'Platform-verified skills', params: { verified: true } },
    { key: 'system', label: 'System', description: 'Platform-provided skills', params: { is_system: true } },
    { key: 'featured', label: 'Featured', description: 'Highlighted skills', params: { featured: true } },
  ],
  jobs: [
    { key: 'system', label: 'System', description: 'Platform jobs', params: { category: 'system' } },
    { key: 'core', label: 'Core', description: 'Essential jobs', params: { category: 'core' } },
    { key: 'advanced', label: 'Advanced', description: 'Advanced jobs', params: { category: 'advanced' } },
  ],
  workflows: [
    { key: 'templates', label: 'Templates', description: 'Workflow templates', params: { is_template: true } },
    { key: 'system', label: 'System', description: 'Platform workflows', params: { is_system: true } },
  ],
  ecosystems: [
    { key: 'verified', label: 'Verified', description: 'Verified ecosystems', params: { verified: true } },
    { key: 'featured', label: 'Featured', description: 'Featured ecosystems', params: { featured: true } },
    { key: 'chat', label: 'Chat Enabled', description: 'Can interact with agents', params: { can_interact: true } },
  ],
  agents: [
    { key: 'primary', label: 'Primary', description: 'Primary ecosystem agents', params: { is_primary: true } },
    { key: 'system', label: 'Platform', description: 'Platform-wide agents', params: { is_system: true } },
    { key: 'available', label: 'Available', description: 'Currently available for chat', params: { can_chat: true } },
  ],
  rooms: [
    { key: 'featured', label: 'Featured', description: 'Featured rooms', params: { featured: true } },
    { key: 'platform', label: 'Platform', description: 'Platform-wide rooms', params: { scope: 'platform' } },
  ],
  content: [
    { key: 'articles', label: 'Articles', description: 'Written content', params: { file_type: 'article' } },
    { key: 'documents', label: 'Documents', description: 'PDF and documents', params: { file_type: 'pdf' } },
  ],
} as const

// =============================================================================
// GRID BREAKPOINTS
// =============================================================================

/**
 * Standard grid breakpoints for discovery cards
 */
export const GRID_BREAKPOINTS = {
  /** Standard 4-column layout */
  standard: { xs: 12, sm: 6, md: 4, lg: 3 },
  /** 3-column layout for larger cards */
  large: { xs: 12, sm: 6, md: 6, lg: 4 },
  /** 2-column layout for extra large cards */
  xlarge: { xs: 12, sm: 12, md: 6, lg: 6 },
  /** Full-width list items */
  list: { xs: 12, sm: 12, md: 12, lg: 12 },
  /** 6-column compact layout */
  compact: { xs: 6, sm: 4, md: 3, lg: 2 },
} as const

// =============================================================================
// ANIMATION CONSTANTS
// =============================================================================

/**
 * Stagger delay for card animations (in seconds)
 */
export const STAGGER_DELAY = 0.05

/**
 * Animation duration for card transitions (in seconds)
 */
export const CARD_ANIMATION_DURATION = 0.2

// =============================================================================
// FILTER LABELS
// =============================================================================

/**
 * Standard filter labels
 */
export const FILTER_LABELS = {
  search: 'Search',
  category: 'Category',
  sort: 'Sort By',
  visibility: 'Visibility',
  status: 'Status',
  type: 'Type',
} as const

/**
 * All categories placeholder
 */
export const ALL_CATEGORIES_OPTION = { value: '', label: 'All Categories' }

// =============================================================================
// UTILITY FUNCTIONS
// =============================================================================

/**
 * Get sort options for an entity type
 */
export function getSortOptions(entityType: keyof typeof ENTITY_SORT_OPTIONS): SortOption[] {
  return ENTITY_SORT_OPTIONS[entityType] || COMMON_SORT_OPTIONS
}

/**
 * Get default sort value for an entity type
 */
export function getDefaultSort(entityType: keyof typeof DEFAULT_SORT_VALUES): string {
  return DEFAULT_SORT_VALUES[entityType] || 'popular'
}

/**
 * Get default page size for an entity type
 */
export function getDefaultPageSize(entityType: keyof typeof DEFAULT_PAGE_SIZES): number {
  return DEFAULT_PAGE_SIZES[entityType] || 20
}

/**
 * Get quick filter presets for an entity type
 */
export function getQuickFilterPresets(
  entityType: keyof typeof QUICK_FILTER_PRESETS
): QuickFilterPreset[] {
  return QUICK_FILTER_PRESETS[entityType] || []
}

/**
 * Get grid breakpoints for a view mode
 */
export function getGridBreakpoints(viewMode: ViewMode) {
  return VIEW_MODE_CONFIGS[viewMode]?.gridProps || GRID_BREAKPOINTS.standard
}
