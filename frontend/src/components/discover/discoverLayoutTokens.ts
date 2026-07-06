/**
 * Public discover surface layout tokens.
 *
 * Centralized for consistency across listing pages and so a future customize /
 * theme layer can override one module instead of scattered literals.
 */

import type { DiscoverDensityMode } from './types'

/** MUI `Grid` `spacing` for catalogue-style card grids (matches former default: 3). */
export const DISCOVER_CATALOGUE_GRID_SPACING = 3 as const

/**
 * Margin below the hero / profile `GameCard` before the next horizontal band
 * (main tab strip, filters). Matches `DISCOVER_SECTION_SX.filters.mb` so rhythm
 * stays consistent when optional blocks between hero and tabs render empty.
 */
export const DISCOVER_HERO_TO_SUBNAV_MARGIN_BELOW = { xs: 4, sm: 5 } as const

/**
 * Tighter margin below a secondary filter band when the main search already lives
 * in `GameDiscoverHeader` compact mode (ecosystems + content directory).
 */
export const DISCOVER_SECONDARY_FILTERS_SX = { mb: { xs: 2, sm: 2.5 } } as const

/**
 * Resolves grid spacing from base and density (compact tightens by one step, min 1).
 */
export function resolveDiscoverCatalogueGridSpacing(
  density: DiscoverDensityMode,
  baseSpacing: number = DISCOVER_CATALOGUE_GRID_SPACING
): number {
  return density === 'compact' ? Math.max(1, baseSpacing - 1) : baseSpacing
}

/**
 * Inner gutters for roster grids wrapped in a full-bleed panel (e.g. discover agents).
 * Keeps card edges off the panel chrome without duplicating page `Container` padding.
 */
export const DISCOVER_ROSTER_PANEL_GRID_GUTTERS = {
  px: { xs: 1.5, sm: 2, md: 2.5 },
  pb: { xs: 1.5, sm: 2, md: 2.5 },
} as const
