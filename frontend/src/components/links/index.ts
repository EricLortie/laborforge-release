/**
 * Generalized link system — reusable, GameTheme-based link rendering for any
 * module (public profiles, agents, ecosystems, donate "support" links).
 *
 * Backed by the `entity_links` + `link_platforms` tables; consumes the
 * `DisplayLink` shape (a superset of the EntityLink public payload with
 * optional unfurl metadata). See the module README for the data flow.
 */
export { LinkCard } from './LinkCard'
export type { LinkCardProps } from './LinkCard'
export { LinkList } from './LinkList'
export type { LinkListProps } from './LinkList'
export type { DisplayLink, LinkMetadata, LinkPlatformInfo, LinkDisplayMode } from './types'
export {
  getLinkIcon,
  getLinkLabel,
  getLinkHandle,
  getLinkTooltip,
  sortLinks,
} from './presentation'
