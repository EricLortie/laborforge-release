/**
 * Shared types for the generalized link system (`components/links`).
 *
 * A `DisplayLink` is the renderable shape consumed by `LinkCard` / `LinkList`.
 * It is a superset of the backend EntityLink public payload (the `entity_links`
 * table joined with `link_platforms`) plus optional **unfurl metadata** and an
 * accent color — so the *same* primitive renders profile links, agent/ecosystem
 * links, and donate "support" links. Backend `PublicEntityLink` rows are
 * structurally assignable to `DisplayLink`.
 */

export interface LinkPlatformInfo {
  slug: string
  display_name: string
  category: string
  icon_slug?: string | null
}

/**
 * Open Graph / unfurl metadata, populated by `URLMetadataService` and stored on
 * `EntityLink.metadata_extra`. Absent until a link has been enriched.
 */
export interface LinkMetadata {
  title?: string | null
  description?: string | null
  image_url?: string | null
  site_name?: string | null
  favicon_url?: string | null
}

export interface DisplayLink {
  id: number | string
  url: string
  /** Operator override for the label; falls back to platform / metadata / host. */
  display_label?: string | null
  display_order?: number
  pinned?: boolean
  platform?: LinkPlatformInfo | null
  /** Rich preview (Open Graph unfurl). Drives the card's thumbnail + description. */
  metadata?: LinkMetadata | null
  /** Optional accent color, e.g. a donate provider's brand color. */
  color?: string | null
}

/**
 * Display modes:
 *  - `icons`   — compact icon strip (profile header, tight spaces)
 *  - `cards`   — full GameCard list with label + handle, and unfurl preview when enriched
 *  - `list`    — denser card list
 *  - `buttons` — labelled GameButtons (donate "support via", CTAs)
 */
export type LinkDisplayMode = 'icons' | 'cards' | 'list' | 'buttons'
