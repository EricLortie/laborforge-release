/**
 * Page-as-data composition system. See `docs/architecture/DYNAMIC_PAGES.md`.
 *
 * A page is an ordered list of section descriptors (`PageComposition`) rendered
 * by `SectionRenderer`, which maps each section `type` to a GameTheme-composed
 * component via `SECTION_REGISTRY`. Section components read live data from a
 * `SectionContext` so descriptors stay portable and seedable.
 */

export * from './types'
export type { SectionContext, SectionData, PublicStats } from './context'
export { SectionRenderer } from './SectionRenderer'
export type { SectionRendererProps } from './SectionRenderer'
export { SECTION_REGISTRY, KNOWN_SECTION_TYPES } from './sectionRegistry'
export type { SectionBinding } from './sectionRegistry'
export { ICON_REGISTRY, KNOWN_ICON_NAMES, resolveIcon } from './icons'
