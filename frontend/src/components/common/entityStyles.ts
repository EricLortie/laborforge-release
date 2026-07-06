import type { GameCardVariant, GlowIntensity } from '../game/GameCard'
/**
 * Entity Styles - Centralized styling utilities for all entity types
 *
 * Provides consistent colors, card configurations, and styling helpers
 * for Skills, Jobs, Workflows, Agents, Ecosystems, Rooms, and Content.
 */



// =============================================================================
// CATEGORY COLOR SYSTEM
// =============================================================================

export interface CategoryColor {
  bg: string        // Background color (15% opacity)
  text: string      // Text/icon color
  glow: string      // Glow effect color (40% opacity)
  border: string    // Border color (30% opacity)
}

/**
 * Universal category colors used across all entity types
 * Each category has a consistent color regardless of entity type
 */
export const CATEGORY_COLORS: Record<string, CategoryColor> = {
  // Skill categories
  content: {
    bg: 'rgba(76, 175, 80, 0.15)',
    text: 'var(--game-success)',
    glow: 'rgba(76, 175, 80, 0.4)',
    border: 'rgba(76, 175, 80, 0.3)',
  },
  development: {
    bg: 'rgba(0, 240, 255, 0.15)',
    text: 'var(--game-primary)',
    glow: 'var(--game-primary-glow)',
    border: 'rgba(0, 240, 255, 0.3)',
  },
  intelligence: {
    bg: 'rgba(156, 39, 176, 0.15)',
    text: '#9c27b0',
    glow: 'rgba(156, 39, 176, 0.4)',
    border: 'rgba(156, 39, 176, 0.3)',
  },
  operations: {
    bg: 'rgba(255, 87, 34, 0.15)',
    text: '#ff5722',
    glow: 'rgba(255, 87, 34, 0.4)',
    border: 'rgba(255, 87, 34, 0.3)',
  },
  productivity: {
    bg: 'rgba(33, 150, 243, 0.15)',
    text: '#2196f3',
    glow: 'rgba(33, 150, 243, 0.4)',
    border: 'rgba(33, 150, 243, 0.3)',
  },
  social: {
    bg: 'rgba(255, 170, 0, 0.15)',
    text: 'var(--game-warning)',
    glow: 'rgba(255, 170, 0, 0.4)',
    border: 'rgba(255, 170, 0, 0.3)',
  },

  // Job categories
  core: {
    bg: 'rgba(0, 240, 255, 0.15)',
    text: 'var(--game-primary)',
    glow: 'var(--game-primary-glow)',
    border: 'rgba(0, 240, 255, 0.3)',
  },
  advanced: {
    bg: 'rgba(156, 39, 176, 0.15)',
    text: '#9c27b0',
    glow: 'rgba(156, 39, 176, 0.4)',
    border: 'rgba(156, 39, 176, 0.3)',
  },
  creation: {
    bg: 'rgba(76, 175, 80, 0.15)',
    text: 'var(--game-success)',
    glow: 'rgba(76, 175, 80, 0.4)',
    border: 'rgba(76, 175, 80, 0.3)',
  },
  knowledge: {
    bg: 'rgba(33, 150, 243, 0.15)',
    text: '#2196f3',
    glow: 'rgba(33, 150, 243, 0.4)',
    border: 'rgba(33, 150, 243, 0.3)',
  },
  integration: {
    bg: 'rgba(255, 152, 0, 0.15)',
    text: '#ff9800',
    glow: 'rgba(255, 152, 0, 0.4)',
    border: 'rgba(255, 152, 0, 0.3)',
  },
  system: {
    bg: 'rgba(51, 153, 255, 0.15)',
    text: 'var(--game-info)',
    glow: 'rgba(51, 153, 255, 0.4)',
    border: 'rgba(51, 153, 255, 0.3)',
  },

  // Workflow categories (same as job for consistency)
  automation: {
    bg: 'rgba(0, 240, 255, 0.15)',
    text: 'var(--game-primary)',
    glow: 'var(--game-primary-glow)',
    border: 'rgba(0, 240, 255, 0.3)',
  },
  maintenance: {
    bg: 'rgba(255, 87, 34, 0.15)',
    text: '#ff5722',
    glow: 'rgba(255, 87, 34, 0.4)',
    border: 'rgba(255, 87, 34, 0.3)',
  },

  // Content categories
  documentation: {
    bg: 'rgba(33, 150, 243, 0.15)',
    text: '#2196f3',
    glow: 'rgba(33, 150, 243, 0.4)',
    border: 'rgba(33, 150, 243, 0.3)',
  },
  article: {
    bg: 'rgba(76, 175, 80, 0.15)',
    text: 'var(--game-success)',
    glow: 'rgba(76, 175, 80, 0.4)',
    border: 'rgba(76, 175, 80, 0.3)',
  },
  media: {
    bg: 'rgba(255, 0, 255, 0.15)',
    text: 'var(--game-secondary)',
    glow: 'rgba(255, 0, 255, 0.4)',
    border: 'rgba(255, 0, 255, 0.3)',
  },

  // Ecosystem skill categories
  formulas: {
    bg: 'rgba(103, 58, 183, 0.15)',
    text: '#673ab7',
    glow: 'rgba(103, 58, 183, 0.4)',
    border: 'rgba(103, 58, 183, 0.3)',
  },
  templates: {
    bg: 'rgba(0, 150, 136, 0.15)',
    text: '#009688',
    glow: 'rgba(0, 150, 136, 0.4)',
    border: 'rgba(0, 150, 136, 0.3)',
  },

  // Legacy/alternative names (aliases)
  coding: {
    bg: 'rgba(0, 240, 255, 0.15)',
    text: 'var(--game-primary)',
    glow: 'var(--game-primary-glow)',
    border: 'rgba(0, 240, 255, 0.3)',
  },
  research: {
    bg: 'rgba(156, 39, 176, 0.15)',
    text: '#9c27b0',
    glow: 'rgba(156, 39, 176, 0.4)',
    border: 'rgba(156, 39, 176, 0.3)',
  },
  analysis: {
    bg: 'rgba(33, 150, 243, 0.15)',
    text: '#2196f3',
    glow: 'rgba(33, 150, 243, 0.4)',
    border: 'rgba(33, 150, 243, 0.3)',
  },
  admin: {
    bg: 'rgba(244, 67, 54, 0.15)',
    text: 'var(--game-error)',
    glow: 'rgba(244, 67, 54, 0.4)',
    border: 'rgba(244, 67, 54, 0.3)',
  },
  communication: {
    bg: 'rgba(255, 170, 0, 0.15)',
    text: 'var(--game-warning)',
    glow: 'rgba(255, 170, 0, 0.4)',
    border: 'rgba(255, 170, 0, 0.3)',
  },
  troubleshooting: {
    bg: 'rgba(255, 87, 34, 0.15)',
    text: '#ff5722',
    glow: 'rgba(255, 87, 34, 0.4)',
    border: 'rgba(255, 87, 34, 0.3)',
  },
}

const DEFAULT_CATEGORY_COLOR: CategoryColor = {
  bg: 'rgba(158, 158, 158, 0.15)',
  text: 'var(--game-text-secondary)',
  glow: 'rgba(158, 158, 158, 0.4)',
  border: 'rgba(158, 158, 158, 0.3)',
}

/**
 * Get color configuration for a category
 */
export function getCategoryColor(category: string | undefined | null): CategoryColor {
  if (!category) return DEFAULT_CATEGORY_COLOR
  return CATEGORY_COLORS[category.toLowerCase()] || DEFAULT_CATEGORY_COLOR
}

// =============================================================================
// SPECIAL ENTITY COLORS
// =============================================================================

export const SPECIAL_COLORS = {
  featured: {
    glow: 'var(--game-warning)',
    glowRgba: 'var(--game-warning-glow)',
    border: 'color-mix(in srgb, var(--game-warning) 50%, transparent)',
  },
  system: {
    glow: 'var(--game-info)',
    glowRgba: 'var(--game-info-glow)',
    border: 'color-mix(in srgb, var(--game-info) 50%, transparent)',
  },
  primary: {
    glow: 'var(--game-primary)',
    glowRgba: 'var(--game-primary-glow)',
    border: 'color-mix(in srgb, var(--game-primary) 50%, transparent)',
  },
  platform: {
    glow: 'var(--game-semantic-role)',
    glowRgba: 'color-mix(in srgb, var(--game-semantic-role) 40%, transparent)',
    border: 'color-mix(in srgb, var(--game-semantic-role) 50%, transparent)',
  },
} as const

// =============================================================================
// ACCESS LEVEL COLORS - Visual styling based on content accessibility
// =============================================================================

/**
 * Colors for different access levels.
 * Used to visually distinguish public vs restricted content.
 */
export const ACCESS_LEVEL_COLORS = {
  // Public - accessible to everyone (cyan/teal - welcoming)
  public: {
    glow: 'var(--game-info)',
    glowRgba: 'color-mix(in srgb, var(--game-info) 30%, transparent)',
    border: 'color-mix(in srgb, var(--game-info) 40%, transparent)',
    bg: 'color-mix(in srgb, var(--game-info) 8%, transparent)',
    text: 'var(--game-info)',
    label: 'Public',
  },
  // Authenticated - requires login (blue)
  authenticated: {
    glow: 'var(--game-primary)',
    glowRgba: 'color-mix(in srgb, var(--game-primary) 30%, transparent)',
    border: 'color-mix(in srgb, var(--game-primary) 40%, transparent)',
    bg: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
    text: 'var(--game-primary)',
    label: 'Login Required',
  },
  // Members - user has access via membership (purple - exclusive)
  members: {
    glow: 'var(--game-secondary)',
    glowRgba: 'color-mix(in srgb, var(--game-secondary) 35%, transparent)',
    border: 'color-mix(in srgb, var(--game-secondary) 50%, transparent)',
    bg: 'color-mix(in srgb, var(--game-secondary) 10%, transparent)',
    text: 'var(--game-secondary)',
    label: 'Members Only',
  },
  // Private - highly restricted (amber/gold)
  private: {
    glow: 'var(--game-warning)',
    glowRgba: 'color-mix(in srgb, var(--game-warning) 35%, transparent)',
    border: 'color-mix(in srgb, var(--game-warning) 50%, transparent)',
    bg: 'color-mix(in srgb, var(--game-warning) 10%, transparent)',
    text: 'var(--game-warning)',
    label: 'Private',
  },
  // Direct link only
  direct_link: {
    glow: 'var(--game-text-muted)',
    glowRgba: 'color-mix(in srgb, var(--game-text-muted) 30%, transparent)',
    border: 'color-mix(in srgb, var(--game-text-muted) 40%, transparent)',
    bg: 'color-mix(in srgb, var(--game-text-muted) 8%, transparent)',
    text: 'var(--game-text-secondary)',
    label: 'Unlisted',
  },
} as const

export type AccessLevelKey = keyof typeof ACCESS_LEVEL_COLORS

/**
 * Get color configuration for an access level
 */
export function getAccessLevelColor(accessLevel: string | undefined | null) {
  if (!accessLevel) return ACCESS_LEVEL_COLORS.public
  const level = accessLevel.toLowerCase() as AccessLevelKey
  return ACCESS_LEVEL_COLORS[level] || ACCESS_LEVEL_COLORS.public
}

// =============================================================================
// CARD CONFIGURATION
// =============================================================================

export interface CardConfig {
  animatedBorder: boolean
  glowColor: string
  glowIntensity: GlowIntensity
  animatedBorderSpeed: number
  hoverGlow: string
}

export interface EntityFlags {
  featured?: boolean
  isSystem?: boolean
  isPlatform?: boolean
  isPrimary?: boolean
  isTemplate?: boolean
  /** Access level for visual distinction (public, members, private, etc.) */
  accessLevel?: string
  /** Whether the viewer is a member (affects styling for non-public content) */
  isMember?: boolean
}

/**
 * Get card configuration based on entity flags
 * Priority: featured > primary > platform > system > accessLevel (non-public) > category
 */
export function getCardConfig(flags: EntityFlags, categoryColor?: CategoryColor): CardConfig {
  const defaultCategory = categoryColor || DEFAULT_CATEGORY_COLOR

  if (flags.featured) {
    return {
      animatedBorder: true,
      glowColor: SPECIAL_COLORS.featured.glow,
      glowIntensity: 'subtle',
      animatedBorderSpeed: 1.5,
      hoverGlow: SPECIAL_COLORS.featured.glowRgba,
    }
  }

  if (flags.isPrimary) {
    return {
      animatedBorder: true,
      glowColor: SPECIAL_COLORS.primary.glow,
      glowIntensity: 'medium',
      animatedBorderSpeed: 1,
      hoverGlow: SPECIAL_COLORS.primary.glowRgba,
    }
  }

  if (flags.isPlatform) {
    return {
      animatedBorder: true,
      glowColor: SPECIAL_COLORS.platform.glow,
      glowIntensity: 'subtle',
      animatedBorderSpeed: 1,
      hoverGlow: SPECIAL_COLORS.platform.glowRgba,
    }
  }

  if (flags.isSystem) {
    return {
      animatedBorder: true,
      glowColor: SPECIAL_COLORS.system.glow,
      glowIntensity: 'subtle',
      animatedBorderSpeed: 1,
      hoverGlow: SPECIAL_COLORS.system.glowRgba,
    }
  }

  // For non-public content, apply access level styling
  // This creates visual distinction for restricted content
  if (flags.accessLevel && flags.accessLevel !== 'public') {
    const accessColors = getAccessLevelColor(flags.accessLevel)
    return {
      animatedBorder: true, // Animated border to draw attention
      glowColor: accessColors.glow,
      glowIntensity: 'subtle',
      animatedBorderSpeed: 0.8, // Slower, more subtle animation
      hoverGlow: accessColors.glowRgba,
    }
  }

  // Default: use category color
  return {
    animatedBorder: false,
    glowColor: defaultCategory.text,
    glowIntensity: 'none',
    animatedBorderSpeed: 1,
    hoverGlow: defaultCategory.glow,
  }
}

// =============================================================================
// CARD STYLE HELPERS
// =============================================================================

/**
 * Standard card hover styles
 */
export function getCardHoverStyles(config: CardConfig) {
  return {
    transform: 'translateY(-4px)',
    boxShadow: `0 0 20px ${config.hoverGlow}`,
  }
}

/**
 * Standard card base styles
 */
export const CARD_BASE_STYLES = {
  height: '100%',
  cursor: 'pointer',
  transition: 'all 0.2s ease-in-out',
} as const

/**
 * Minimum card heights by entity type
 */
export const CARD_MIN_HEIGHTS = {
  ecosystem: 360,
  agent: 320,
  skill: 280,
  job: 300,
  workflow: 280,
  room: 260,
  content: 300,
} as const

// =============================================================================
// TAG CHIP STYLES
// =============================================================================

export const TAG_CHIP_STYLES = {
  default: {
    height: 18,
    fontSize: '0.65rem',
    backgroundColor: 'var(--game-surface-medium)',
    color: 'var(--game-text-muted)',
  },
  category: (color: CategoryColor) => ({
    height: 20,
    fontSize: '0.7rem',
    backgroundColor: color.bg,
    color: color.text,
    border: `1px solid ${color.border}`,
  }),
  status: (color: string) => ({
    height: 22,
    fontSize: '0.7rem',
    fontWeight: 500,
    backgroundColor: `${color}15`,
    color: color,
    border: `1px solid ${color}30`,
  }),
} as const

// =============================================================================
// STAT DISPLAY STYLES
// =============================================================================

export const STAT_ICON_STYLES = {
  fontSize: 14,
  color: 'var(--game-text-muted)',
} as const

export const STAT_TEXT_STYLES = {
  color: 'var(--game-text-muted)',
} as const

// =============================================================================
// COMPLEXITY RATING COLORS
// =============================================================================

export function getComplexityColor(rating: number): string {
  if (rating <= 2) return 'var(--game-success)'
  if (rating <= 4) return 'var(--game-warning)'
  return 'var(--game-error)'
}

export function getComplexityLabel(rating: number): string {
  if (rating <= 2) return 'Simple'
  if (rating <= 4) return 'Moderate'
  return 'Complex'
}

// =============================================================================
// TEXT CLAMPING STYLES
// =============================================================================

export function getClampedTextStyles(lines: number) {
  return {
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    display: '-webkit-box',
    WebkitLineClamp: lines,
    WebkitBoxOrient: 'vertical' as const,
  }
}

// =============================================================================
// EXPORTS FOR BACKWARD COMPATIBILITY
// =============================================================================

// Re-export for skills.ts backward compatibility
export const SKILL_CATEGORY_COLORS = CATEGORY_COLORS
export const getSkillCategoryColor = getCategoryColor
