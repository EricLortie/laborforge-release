/**
 * DRY layout + hover for public discover catalogue tiles (`GameCard` in grids).
 * Pairs with `getCardConfig` / `getCardHoverStyles` from `entityStyles`.
 */

import type { SxProps, Theme } from '@mui/material/styles'
import type { CardConfig } from '../../common/entityStyles'
import { getCardHoverStyles } from '../../common/entityStyles'
import { DISCOVERY_CARD_TOKENS } from '../cardThemeTokens'

/** Selector for `GameCard`'s inner content wrapper (`data-game-card-content`). */
export const GAME_CARD_CONTENT_SELECTOR = '& [data-game-card-content]'

/**
 * Stretch the inner content slot so `discoveryCardStickyFooterSx` / `DiscoveryCardFooter`
 * can pin actions to the bottom of equal-height grid rows.
 */
export const discoveryCatalogTileContentStretchSx = {
  flex: '1 1 auto',
  display: 'flex',
  flexDirection: 'column',
  minHeight: 0,
} as const

/** Pin an action strip (buttons or stats bar) to the card bottom inside a stretched column. */
export const discoveryCardStickyFooterSx = {
  mt: 'auto',
  flexShrink: 0,
} as const

/**
 * Standard flex column + discover hover lift for catalogue cards.
 * Merge additional `sx` for entity-specific constraints (e.g. `minHeight`, `alignSelf`).
 */
export function discoveryCatalogTileContainerSx(
  cardConfig: CardConfig,
  extra?: SxProps<Theme>
): SxProps<Theme> {
  return [
    {
      height: '100%',
      display: 'flex',
      flexDirection: 'column',
      minHeight: 0,
      cursor: 'pointer',
      transition: DISCOVERY_CARD_TOKENS.transitionNormal,
      '&:hover': getCardHoverStyles(cardConfig),
      [GAME_CARD_CONTENT_SELECTOR]: discoveryCatalogTileContentStretchSx,
    },
    ...(extra ? (Array.isArray(extra) ? extra : [extra]) : []),
  ] as SxProps<Theme>
}

export interface DiscoveryGameCardGlossOptions {
  /** Marketing / hero rows — stronger glow + shimmer. */
  premium?: boolean
}

/**
 * Maps `CardConfig` + optional premium to the repeated `GameCard` border/glow props
 * used across discover entity cards.
 */
export function buildDiscoveryGameCardGlossProps(
  cardConfig: CardConfig,
  options: DiscoveryGameCardGlossOptions = {}
) {
  const { premium = false } = options
  return {
    animatedBorder: premium || cardConfig.animatedBorder,
    glowColor: cardConfig.glowColor,
    glowIntensity: (premium ? 'intense' : cardConfig.glowIntensity) as
      | 'none'
      | 'subtle'
      | 'medium'
      | 'intense',
    animatedBorderSpeed: cardConfig.animatedBorderSpeed,
    holographicShimmer: premium,
    pulsingGlow: premium,
  }
}
