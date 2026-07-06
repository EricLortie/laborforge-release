import { render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

// The section registry transitively imports heavy leaf components
// (MarkdownRenderer pulls react-syntax-highlighter; OrbitingAgents pulls
// the avatar/visualizer stack) that don't load cleanly under vitest's CJS
// transform. Stub them — this suite tests dispatch/fail-soft, not their render.
vi.mock('../../components/chat/MarkdownRenderer', () => ({
  default: ({ content }: { content: string }) => <div>{content}</div>,
}))
vi.mock('../../components/landing/OrbitingAgents', () => ({
  default: () => null,
}))

import { SectionRenderer } from './SectionRenderer'
import { SECTION_REGISTRY, KNOWN_SECTION_TYPES } from './sectionRegistry'
import type { SectionContext } from './context'
import type { PageComposition, SectionType } from './types'

// The section registry is the page-level mirror of the shortcode registry. This
// suite guards two invariants: every section type the schema declares has a
// binding, and the renderer fails soft on types it doesn't know (so a
// descriptor authored against a newer schema can't blank an older client).

const EXPECTED_TYPES: SectionType[] = [
  'hero',
  'ecosystems',
  'agents-content',
  'use-cases',
  'statement',
  'architecture',
  'jobs-skills',
  'alignment',
  'cta',
  'rich',
]

/** Minimal context — the unknown-type path never reads it. */
const ctx = {
  isAuthenticated: false,
  navigate: () => {},
  data: {} as SectionContext['data'],
} as SectionContext

describe('SECTION_REGISTRY', () => {
  it('registers a binding for every known section type', () => {
    expect([...KNOWN_SECTION_TYPES].sort()).toEqual([...EXPECTED_TYPES].sort())
  })

  it('exposes a callable binding per type', () => {
    for (const type of EXPECTED_TYPES) {
      expect(typeof SECTION_REGISTRY[type]).toBe('function')
    }
  })
})

describe('SectionRenderer', () => {
  it('fails soft on an unknown section type (renders nothing)', () => {
    const composition = {
      version: 1,
      // Deliberately not a known type — simulates a newer-schema descriptor.
      sections: [{ type: 'totally-unknown', props: {} }],
    } as unknown as PageComposition

    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    const { container } = render(<SectionRenderer composition={composition} ctx={ctx} />)
    expect(container).toBeEmptyDOMElement()
    warn.mockRestore()
  })

  it('renders nothing for an empty composition', () => {
    const { container } = render(
      <SectionRenderer composition={{ version: 1, sections: [] }} ctx={ctx} />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})
