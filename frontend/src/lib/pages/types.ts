/**
 * Page-as-data composition schema.
 *
 * A page is an ordered list of section descriptors. Each descriptor has a
 * `type` that the SectionRenderer maps to a GameTheme-composed section
 * component (see `sectionRegistry.tsx`). This is the page-level altitude that
 * sits ABOVE the markdown shortcode system and reuses it — see
 * `docs/architecture/DYNAMIC_PAGES.md`.
 *
 * Two prop conventions, both intentional:
 *   - **Authorable props** (copy, card lists, CTA labels/targets) are plain
 *     data — the part that will eventually be seeded through the ecosystem
 *     package and authored by agents. Keep these JSON-serialisable.
 *   - **Runtime concerns** (live `/api/public/*` data, auth state, navigation,
 *     voice capability) are NOT in the descriptor. Section components read them
 *     from `SectionRenderContext`. This keeps a descriptor portable: the same
 *     `hero` descriptor renders identically whether or not an agent is online.
 *
 * Phase 0 authors the default composition in TypeScript, so props may carry
 * React nodes (e.g. icons) directly. Phase 2 (seeding from JSON) introduces an
 * icon-name registry so seeded descriptors stay pure data; `IconRef` is the
 * forward-compatible seam for that.
 */

import type React from 'react'

/** Forward-compat icon reference. Phase 0: a React node. Phase 2: also a
 *  registered icon name (string) resolved by an icon registry. */
export type IconRef = React.ReactNode | string

/** A call-to-action link. `to` is a router path or external URL. */
export interface CtaLink {
  label: string
  to: string
  icon?: IconRef
  /** Visual weight; maps to GameButton variant. */
  variant?: 'primary' | 'secondary' | 'ghost'
  /** Optional glow accent (hero CTAs). */
  glowColor?: string
}

/** A labelled feature/use-case tile. */
export interface FeatureTile {
  title: string
  description: string
  icon?: IconRef
  /** Accent colour (CSS colour string). */
  color?: string
}

/** Centered title + lead paragraph that introduces a section band. */
export interface SectionIntro {
  heading: string
  subheading?: string
}

// =============================================================================
// Section descriptors
// =============================================================================

interface SectionBase {
  /** Stable id for keying / future per-section overrides. Optional. */
  id?: string
}

/** Hero band: badge, headline, subheadline, CTAs, the interactive agent
 *  constellation, AND the full-width platform stats bar. The stats bar is
 *  absolutely positioned within the hero's relative box, so it lives inside
 *  this section rather than as a sibling. Constellation + stats data come from
 *  context. */
export interface HeroSection extends SectionBase {
  type: 'hero'
  props: {
    badge?: string
    headline: string
    subheadline: string
    primaryCta: CtaLink
    /** Secondary CTA. `whenAuthenticated` overrides label/target for signed-in
     *  visitors (preserves the old "Get Started" → "Explore in App" behaviour). */
    secondaryCta?: CtaLink & {
      whenAuthenticated?: { label: string; to: string }
    }
  }
}

/** Ecosystem discovery band (intro + platform/featured carousels). Carousel
 *  data comes from context. */
export interface EcosystemsSection extends SectionBase {
  type: 'ecosystems'
  props: { intro: SectionIntro }
}

/** Agents + published content + rooms band. Data from context. */
export interface AgentsContentSection extends SectionBase {
  type: 'agents-content'
  props: { intro: SectionIntro }
}

/** Static grid(s) of use-case tiles. Fully authorable. */
export interface UseCasesSection extends SectionBase {
  type: 'use-cases'
  props: {
    intro: SectionIntro
    /** Rendered as successive responsive rows. */
    rows: FeatureTile[][]
  }
}

/** A centered editorial statement band (eyebrow + emphasis line + lead). */
export interface StatementSection extends SectionBase {
  type: 'statement'
  props: {
    eyebrow?: string
    /** Emphasis line; segments allow per-clause accent colouring. */
    segments: Array<{ text: string; color?: string }>
    lead?: string
  }
}

/** Architecture band: feature strip + "agents are files" artifact + CTA. */
export interface ArchitectureSection extends SectionBase {
  type: 'architecture'
  props: {
    intro: SectionIntro
    features: FeatureTile[]
    footnote?: string
    artifact?: {
      heading: string
      body: string
      cta?: CtaLink
      /** Pre-formatted code/YAML excerpt. */
      code: string
      codeLabel?: string
    }
    cta?: CtaLink
  }
}

/** Jobs + skills band (intro + carousels). Data from context. */
export interface JobsSkillsSection extends SectionBase {
  type: 'jobs-skills'
  props: { intro: SectionIntro }
}

/** Alignment / governance editorial band. */
export interface AlignmentSection extends SectionBase {
  type: 'alignment'
  props: {
    eyebrow?: string
    headline: string
    paragraphs: string[]
  }
}

/** Final call-to-action band. */
export interface CtaSection extends SectionBase {
  type: 'cta'
  props: {
    heading: string
    body: string
    cta: CtaLink
  }
}

/** Freeform markdown (+ shortcodes) escape hatch. Delegates wholly to
 *  MarkdownRenderer — see DYNAMIC_PAGES.md. Reserved for Phase 2+ authored
 *  pages; included now so the union is complete. */
export interface RichSection extends SectionBase {
  type: 'rich'
  props: { markdown: string }
}

/** The discriminated union of all known section types. */
export type Section =
  | HeroSection
  | EcosystemsSection
  | AgentsContentSection
  | UseCasesSection
  | StatementSection
  | ArchitectureSection
  | JobsSkillsSection
  | AlignmentSection
  | CtaSection
  | RichSection

export type SectionType = Section['type']

/** A full page expressed as data. */
export interface PageComposition {
  version: 1
  /** Optional theme hint; resolves through the existing ecosystem theme
   *  cascade (GAME_THEME.md). Pages do not invent theming. */
  theme?: { preset?: string }
  sections: Section[]
}
