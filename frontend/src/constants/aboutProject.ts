/**
 * Canonical "About this project" article — the shared destination for every
 * platform degradation / health notice across the public surfaces.
 *
 * The article (authored by The Manager, seeded into the `brand` ecosystem's
 * document library at imports/packages/platform/ecosystems/brand/documents/
 * laborforge/ABOUT_THIS_PROJECT.md) explains that LaborForge is a self-funded,
 * AI-integrated art project: why it sometimes runs slow or pauses, where it came
 * from, and how to support it. Pointing the degradation banners here turns each
 * honest signal into an invitation to understand the project rather than a
 * cryptic error.
 *
 * HARDCODED FOR NOW (intentional). The public content-detail route resolves to
 * the path below once the document is seeded to an environment (the slug is
 * slugify("About This Project") = "about-this-project"; the category segment is
 * the document's `category`). When we want this fully dynamic, swap ABOUT_PROJECT_URL
 * for the builder in ONE place:
 *
 *   import { buildPublicDiscoverContentPath } from '../utils/publicDiscoverLinks'
 *   buildPublicDiscoverContentPath(
 *     ABOUT_PROJECT_ECOSYSTEM,
 *     ABOUT_PROJECT_CATEGORY,
 *     { contentSlug: ABOUT_PROJECT_SLUG },
 *   )
 *
 * Keep these pieces in sync with that index.json entry.
 */
export const ABOUT_PROJECT_ECOSYSTEM = 'brand'
export const ABOUT_PROJECT_CATEGORY = 'laborforge'
export const ABOUT_PROJECT_SLUG = 'about-this-project'

export const ABOUT_PROJECT_URL = `/discover/ecosystem/${ABOUT_PROJECT_ECOSYSTEM}/content/${ABOUT_PROJECT_CATEGORY}/${ABOUT_PROJECT_SLUG}`

/** Default label used by the degradation "learn more" links. */
export const ABOUT_PROJECT_LINK_LABEL = 'Learn more'
