
/**
 * Card component library
 * 
 * Reusable components for building consistent card layouts with:
 * - Headers with badges and indicators
 * - Sections with proper spacing
 * - Text fields (label + value)
 * - Descriptions with line clamping
 * - Chip lists with overflow handling
 * - Metric rows for stats/info
 * 
 * Design philosophy: Mobile app / POS system efficiency
 * - Clear visual hierarchy
 * - Compact but readable
 * - Touch-friendly spacing
 * - Monospace for technical data
 */

export { CardHeader } from './CardHeader';
export type { CardHeaderProps, CardHeaderBadge } from './CardHeader';

export { CardSection } from './CardSection';
export type { CardSectionProps } from './CardSection';

export { CardTextField } from './CardTextField';
export type { CardTextFieldProps } from './CardTextField';

export { CardDescription } from './CardDescription';
export type { CardDescriptionProps } from './CardDescription';

export { CardChipList } from './CardChipList';
export type { CardChipListProps } from './CardChipList';

export { CardMetricRow } from './CardMetricRow';
export type { CardMetricRowProps, CardMetric } from './CardMetricRow';

export { CardButtonLayout } from './CardButtonLayout';
export type { CardButtonLayoutProps, CardButton } from './CardButtonLayout';

export { ProviderCard } from './ProviderCard';
export type { 
  ProviderCardProps, 
  ProviderInfoField, 
  ProviderCapability, 
  ProviderAction,
  ProviderTimestamp 
} from './ProviderCard';
