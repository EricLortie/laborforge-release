
/**
 * Common Components
 *
 * Reusable UI components used across the application.
 */

export { AccessLevelBadge } from './AccessLevelBadge';
export type { AccessLevelBadgeProps, AccessLevel } from './AccessLevelBadge';

export { ChatPolicyIndicator, ChatStatus } from './ChatPolicyIndicator';
export type { ChatPolicyIndicatorProps, ChatRateLimits, ChatPolicy } from './ChatPolicyIndicator';

export { SearchFilterPanel } from './SearchFilterPanel';
export type { SearchFilterPanelProps, FilterConfig, FilterOption } from './SearchFilterPanel';

export { EmptyState } from './EmptyState';
export type { EmptyStateProps, EmptyStateAction } from './EmptyState';

export { CardSkeleton, SkeletonGrid } from './CardSkeleton';
export type { CardSkeletonProps, SkeletonGridProps, CardSkeletonVariant } from './CardSkeleton';

export { MetricsGrid } from './MetricsGrid';
export type { MetricsGridProps, MetricItem } from './MetricsGrid';

export { PublicErrorState } from './PublicErrorState';
export type { PublicErrorAction, PublicErrorStateProps } from './PublicErrorState';

export { PublicEmptyState } from './PublicEmptyState';
export type { PublicEmptyStateProps } from './PublicEmptyState';

export { ResponsiveImage } from './ResponsiveImage';

export { SafeAvatar } from './SafeAvatar';

// Re-export InfoCard components
export { MetricCard, InfoCard } from './InfoCard';

// Metric display components
export { MetricGroupCard } from './MetricGroupCard';
export type { MetricGroupCardProps, MetricItem as MetricGroupItem } from './MetricGroupCard';

export { EcosystemMetricsCard, EcosystemSnapshotCard } from './EcosystemMetricsCard';
export type { EcosystemMetricsCardProps, EcosystemSnapshotCardProps } from './EcosystemMetricsCard';

export { ScrollableTabs } from './ScrollableTabs';

// Access error handling
export { EcosystemAccessError } from './EcosystemAccessError';
export type { EcosystemAccessErrorProps, EcosystemAccessErrorType } from './EcosystemAccessError';

// Entity badges and styling
export {
  EntityBadges,
  VerifiedBadge,
  FeaturedBadge,
  SystemBadge,
  PlatformBadge,
  TemplateBadge,
  PrimaryBadge,
  NewBadge,
  VisibilityBadge,
  HealthBadge,
  VisibilityChip,
  HealthChip,
  EntityTypeIcon,
  BADGE_COLORS,
} from './EntityBadges';
export type {
  BadgeSize,
  EntityVisibility,
  EntityType,
  HealthStatus,
  EntityBadgesProps,
} from './EntityBadges';

// Entity styling utilities
export {
  CATEGORY_COLORS,
  SPECIAL_COLORS,
  ACCESS_LEVEL_COLORS,
  getCategoryColor,
  getAccessLevelColor,
  getCardConfig,
  getCardHoverStyles,
  getComplexityColor,
  getComplexityLabel,
  getClampedTextStyles,
  CARD_BASE_STYLES,
  CARD_MIN_HEIGHTS,
  TAG_CHIP_STYLES,
  STAT_ICON_STYLES,
  STAT_TEXT_STYLES,
  // Backward compatibility
  SKILL_CATEGORY_COLORS,
  getSkillCategoryColor,
} from './entityStyles';
export type { CategoryColor, CardConfig, EntityFlags, AccessLevelKey } from './entityStyles';

// Card stats display
export { CardStatsRow, formatStatValue, STAT_PRESETS } from './CardStatsRow';
export type { StatItem, StatsRowVariant, CardStatsRowProps } from './CardStatsRow';

// Results count display
export { ResultsCountDisplay, NoResultsDisplay } from './ResultsCountDisplay';
export type { ResultsCountDisplayProps, NoResultsDisplayProps } from './ResultsCountDisplay';

// Discovery page header
export { DiscoveryPageHeader } from './DiscoveryPageHeader';
export type { DiscoveryPageHeaderProps, BreadcrumbItem } from './DiscoveryPageHeader';

// Quick filter chips
export { QuickFilterChips, FilterToggle } from './QuickFilterChips';
export type { QuickFilterChipsProps, FilterToggleProps } from './QuickFilterChips';

// View mode toggle
export { ViewModeToggle, ViewModeSimpleToggle } from './ViewModeToggle';
export type { ViewModeToggleProps, ViewModeSimpleToggleProps } from './ViewModeToggle';

// Page size selector
export { PageSizeSelector, PageSizeInline } from './PageSizeSelector';
export type { PageSizeSelectorProps, PageSizeInlineProps } from './PageSizeSelector';

// Entity detail header
export { EntityDetailHeader, EntityDetailHeaderCompact } from './EntityDetailHeader';
export type { EntityDetailHeaderProps, EntityDetailHeaderCompactProps } from './EntityDetailHeader';

// Discovery constants and utilities
export {
  // Sort options
  COMMON_SORT_OPTIONS,
  FEATURED_SORT_OPTIONS,
  TRENDING_SORT_OPTIONS,
  ENTITY_SORT_OPTIONS,
  DEFAULT_SORT_VALUES,
  getSortOptions,
  getDefaultSort,
  // Page sizes
  PAGE_SIZE_OPTIONS,
  COMPACT_PAGE_SIZE_OPTIONS,
  DEFAULT_PAGE_SIZES,
  getDefaultPageSize,
  // View modes
  VIEW_MODE_CONFIGS,
  DEFAULT_VIEW_MODE,
  getGridBreakpoints,
  // Quick filters
  QUICK_FILTER_PRESETS,
  getQuickFilterPresets,
  // Grid breakpoints
  GRID_BREAKPOINTS,
  // Animation
  STAGGER_DELAY,
  CARD_ANIMATION_DURATION,
  // Labels
  FILTER_LABELS,
  ALL_CATEGORIES_OPTION,
} from './discoveryConstants';
export type {
  SortOption,
  PageSizeOption,
  ViewMode,
  ViewModeConfig,
  QuickFilterPreset,
} from './discoveryConstants';
