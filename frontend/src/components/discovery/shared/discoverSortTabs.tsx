import React from 'react'
import SortByAlphaIcon from '@mui/icons-material/SortByAlpha'
import StarIcon from '@mui/icons-material/Star'
import TrendingUpIcon from '@mui/icons-material/TrendingUp'
import UpdateIcon from '@mui/icons-material/Update'

import type { GameDiscoverHeaderTab } from '../../game/GameDiscoverHeader'

/**
 * Shared sort/curation tab presets for discover index headers.
 *
 * The label + icon for a given sort mode are defined once here so every index
 * page (ecosystems, agents, jobs, content, …) renders them identically. Pages
 * compose the tabs they support — and add their own page-specific tabs such as
 * "Member Access" or "All Agents" — then map each tab value to a per-page
 * config object via {@link useDiscoverSortTabs}.
 *
 * @example
 * const TABS = [SORT_TAB.recent, SORT_TAB.alphabetical, SORT_TAB.featured]
 */
export const SORT_TAB = {
  featured: { value: 'featured', label: 'Featured', icon: <StarIcon /> },
  popular: { value: 'popular', label: 'Popular', icon: <TrendingUpIcon /> },
  recent: { value: 'recent', label: 'Recent', icon: <UpdateIcon /> },
  alphabetical: { value: 'alphabetical', label: 'A–Z', icon: <SortByAlphaIcon /> },
} satisfies Record<string, GameDiscoverHeaderTab>
