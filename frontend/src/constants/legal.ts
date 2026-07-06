/**
 * Terms & Disclaimer — the seeded "read this before you use it" document.
 *
 * Lives in the brand ecosystem's document library at
 * imports/packages/platform/ecosystems/brand/documents/laborforge/TERMS_AND_DISCLAIMER.md
 * (authored by The Manager). It states what the platform is (an art-project
 * demonstration), the version gate (0.x — not for real/production work yet),
 * and the no-warranty / autonomous-action / AI-output / data / acceptable-use
 * realities, pointing at LICENSE + NOTICE for the binding terms.
 *
 * The URL below is the logically-inferred public-content path the document
 * resolves to once the brand ecosystem is seeded: the slug is
 * slugify("Terms and Disclaimer") = "terms-and-disclaimer"; the category segment
 * is the document's `category` ("laborforge"). It 404s until seeded. Mirrors the
 * convention in `constants/aboutProject.ts`; swap for the
 * `buildPublicDiscoverContentPath` builder in ONE place if this goes fully
 * dynamic. Keep these in sync with the document's index.json entry.
 */
export const TERMS_DISCLAIMER_ECOSYSTEM = 'brand'
export const TERMS_DISCLAIMER_CATEGORY = 'laborforge'
export const TERMS_DISCLAIMER_SLUG = 'terms-and-disclaimer'

export const TERMS_DISCLAIMER_URL = `/discover/ecosystem/${TERMS_DISCLAIMER_ECOSYSTEM}/content/${TERMS_DISCLAIMER_CATEGORY}/${TERMS_DISCLAIMER_SLUG}`

export const TERMS_DISCLAIMER_LINK_LABEL = 'Terms & Disclaimer'
