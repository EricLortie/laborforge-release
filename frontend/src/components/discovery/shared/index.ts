
/**
 * Shared Discovery Components
 *
 * Reusable components for entity cards across all discover views.
 */

export {
  CardStatsBar,
  filterVisibleStatItems,
  type StatItem,
  type CardStatsBarProps,
} from './CardStatsBar'
export {
  EntityBadgeRow,
  isNewEntity,
  type EntityBadgeFlags,
  type EntityBadgeRowProps,
  type HealthStatus,
} from './EntityBadgeRow'
export { EntityTimestamps, type EntityTimestampsProps } from './EntityTimestamps'
export {
  AuthorByline,
  extractAuthorInfo,
  type AuthorInfo,
  type AuthorType,
  type AuthorBylineProps,
} from './AuthorByline'
export { SORT_TAB } from './discoverSortTabs'
export { useDiscoverSortTabs } from './useDiscoverSortTabs'
export {
  pageToSkip,
  skipToPage,
  totalPagesOf,
  clampPage,
  paginationFrom,
} from './paginationCore'
export {
  usePaginationCore,
  useUrlPagination,
  useLocalPagination,
  type PaginationStorage,
  type UsePaginationResult,
} from './usePagination'
export { SkillCard, type SkillCardProps } from './SkillCard'
export { SummaryAddendum, type SummaryAddendumProps } from './SummaryAddendum'
export { CardLink } from './CardLink'
