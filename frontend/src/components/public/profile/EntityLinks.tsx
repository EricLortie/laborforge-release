import React from 'react'
import type { SxProps, Theme } from '@mui/material'
import { LinkList } from '../../links'

/**
 * Polymorphic dynamic-links renderer for public profiles.
 *
 * The reusable implementation now lives in `components/links` (`LinkList` /
 * `LinkCard`). This is a thin, back-compat wrapper preserved for existing
 * profile call sites: it keeps the `PublicEntityLink` payload type and the
 * `variant` ('icons' | 'cards') API, mapping `variant` → `LinkList` `mode`.
 * `PublicEntityLink` is structurally a `DisplayLink`, so it passes straight
 * through.
 */

export interface EntityLinkPlatformInfo {
  slug: string
  display_name: string
  category: string
  icon_slug?: string | null
}

export interface PublicEntityLink {
  id: number
  url: string
  display_label?: string | null
  display_order: number
  pinned: boolean
  platform?: EntityLinkPlatformInfo | null
}

export type EntityLinksVariant = 'icons' | 'cards'

export interface EntityLinksProps {
  links: PublicEntityLink[]
  /** 'icons' = compact strip; 'cards' = full list. Maps to LinkList `mode`. */
  variant?: EntityLinksVariant
  /** If true, only render entries with `pinned=true` (profile header). */
  pinnedOnly?: boolean
  sx?: SxProps<Theme>
  agentSection?: string
}

export function EntityLinks({
  links,
  variant = 'icons',
  pinnedOnly = false,
  sx,
  agentSection = 'links',
}: EntityLinksProps) {
  return (
    <LinkList
      links={links}
      mode={variant}
      pinnedOnly={pinnedOnly}
      sx={sx}
      agentSection={agentSection}
    />
  )
}

export default EntityLinks
