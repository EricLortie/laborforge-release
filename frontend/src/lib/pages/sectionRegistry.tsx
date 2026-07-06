/**
 * Section type → renderer bindings.
 *
 * The page-level sibling of `lib/markdown/shortcodeRegistry.tsx`, one altitude
 * up. Each binding maps a section `type` to a GameTheme-composed section
 * component. The `rich` binding delegates wholly to the existing
 * `MarkdownRenderer` (which itself runs the shortcode pipeline) — pages do not
 * re-implement prose/block rendering. See `docs/architecture/DYNAMIC_PAGES.md`.
 *
 * Phase 2 adds a backend `page_sections` catalog that mirrors this map
 * (shape-only, for validation + the agent authoring tool description), exactly
 * as `component_shortcodes/registry.py` mirrors the shortcode bindings.
 */

import React from 'react'

import MarkdownRenderer from '../../components/chat/MarkdownRenderer'
import { HeroSection } from '../../components/landing/sections/HeroSection'
import {
  AgentsContentSection,
  EcosystemsSection,
  JobsSkillsSection,
} from '../../components/landing/sections/DiscoverySections'
import {
  AlignmentSection,
  ArchitectureSection,
  CtaSection,
  StatementSection,
  UseCasesSection,
} from '../../components/landing/sections/EditorialSections'
import type { Section, SectionType } from './types'
import type { SectionContext } from './context'

/** A binding renders one section descriptor with the live render context. */
export type SectionBinding = (section: any, ctx: SectionContext) => React.ReactNode

export const SECTION_REGISTRY: Record<SectionType, SectionBinding> = {
  hero: (s, ctx) => <HeroSection section={s} ctx={ctx} />,
  ecosystems: (s, ctx) => <EcosystemsSection section={s} ctx={ctx} />,
  'agents-content': (s, ctx) => <AgentsContentSection section={s} ctx={ctx} />,
  'use-cases': (s, ctx) => <UseCasesSection section={s} ctx={ctx} />,
  statement: (s, ctx) => <StatementSection section={s} ctx={ctx} />,
  architecture: (s, ctx) => <ArchitectureSection section={s} ctx={ctx} />,
  'jobs-skills': (s, ctx) => <JobsSkillsSection section={s} ctx={ctx} />,
  alignment: (s, ctx) => <AlignmentSection section={s} ctx={ctx} />,
  cta: (s, ctx) => <CtaSection section={s} ctx={ctx} />,
  rich: (s) => <MarkdownRenderer content={s.props.markdown} />,
}

/** Known section types — handy for validation / tests. */
export const KNOWN_SECTION_TYPES: ReadonlySet<SectionType> = new Set(
  Object.keys(SECTION_REGISTRY) as SectionType[],
)

export type { Section }
