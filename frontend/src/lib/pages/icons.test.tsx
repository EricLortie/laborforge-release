import React from 'react'
import { describe, expect, it } from 'vitest'

import { resolveIcon, KNOWN_ICON_NAMES } from './icons'

// Icons are referenced by stable name in JSON compositions and resolved here.
// Guard the resolution contract: known name → element, unknown → null,
// node → passthrough, so a seeded composition can't crash the page.

describe('resolveIcon', () => {
  it('resolves a known name to a React element', () => {
    const el = resolveIcon('explore')
    expect(React.isValidElement(el)).toBe(true)
  })

  it('applies sx to a resolved icon (contextual sizing)', () => {
    const el = resolveIcon('agent', { fontSize: 36 }) as React.ReactElement
    expect(React.isValidElement(el)).toBe(true)
    expect((el.props as { sx?: unknown }).sx).toEqual({ fontSize: 36 })
  })

  it('fails soft on an unknown name', () => {
    expect(resolveIcon('not-a-real-icon')).toBeNull()
  })

  it('returns null for undefined', () => {
    expect(resolveIcon(undefined)).toBeNull()
  })

  it('passes a React node through unchanged', () => {
    const node = <span data-testid="x" />
    expect(resolveIcon(node)).toBe(node)
  })

  it('registers the icons the default composition references', () => {
    for (const name of ['explore', 'rocket', 'chat', 'agent', 'hub', 'workflow', 'psychology']) {
      expect(KNOWN_ICON_NAMES.has(name)).toBe(true)
    }
  })
})
