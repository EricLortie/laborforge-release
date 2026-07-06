
/**
 * SkillBadges - Badge components for skill discovery fields
 *
 * Re-exports from the centralized EntityBadges system for backward compatibility.
 * New code should import directly from '../common/EntityBadges'.
 */

// Re-export all badge components from the centralized system
export {
  EntityBadges as SkillBadges,
  EntityBadges as default,
  VerifiedBadge,
  FeaturedBadge,
  SystemBadge,
  VisibilityBadge,
  VisibilityChip,
} from '../common/EntityBadges'

// Re-export types
export type {
  BadgeSize,
  EntityVisibility as SkillVisibility,
  EntityBadgesProps as SkillBadgesProps,
} from '../common/EntityBadges'
