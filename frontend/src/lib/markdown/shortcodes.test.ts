/**
 * Parser parity tests — these mirror the Python pytest suite so the
 * TypeScript and Python grammars stay aligned. When you change one
 * test here, change the matching one in
 * `tests/unit/services/test_component_shortcodes.py`.
 */

import { describe, expect, it } from 'vitest'

import {
  hasShortcodes,
  parse,
  validate,
  type Shortcode,
} from './shortcodes'
import { KNOWN_SHORTCODES } from './shortcodeRegistry'

describe('parse', () => {
  it('returns empty for empty input', () => {
    expect(parse('')).toEqual([])
  })

  it('preserves plain text', () => {
    expect(parse('just prose')).toEqual([{ type: 'text', value: 'just prose' }])
  })

  it('parses a single container with a double-quoted attr', () => {
    const out = parse('[card title="Hello"]body[/card]')
    expect(out).toHaveLength(1)
    const node = out[0] as Shortcode
    expect(node.type).toBe('shortcode')
    expect(node.tag).toBe('card')
    expect(node.attrs).toEqual({ title: 'Hello' })
    expect(node.children).toEqual([{ type: 'text', value: 'body' }])
    expect(node.selfClosing).toBe(false)
  })

  it('parses single-quoted attrs', () => {
    const out = parse("[card title='Hi there']x[/card]")
    const node = out[0] as Shortcode
    expect(node.attrs).toEqual({ title: 'Hi there' })
  })

  it('parses bareword attr values', () => {
    const out = parse('[card variant=elevated]x[/card]')
    const node = out[0] as Shortcode
    expect(node.attrs).toEqual({ variant: 'elevated' })
  })

  it('parses boolean flag attrs', () => {
    const out = parse('[section title="x" open]content[/section]')
    const node = out[0] as Shortcode
    expect(node.attrs).toEqual({ title: 'x', open: true })
  })

  it('parses self-closing leaves', () => {
    const out = parse('[metric label="ops" value="42" /]')
    const node = out[0] as Shortcode
    expect(node.selfClosing).toBe(true)
    expect(node.children).toEqual([])
    expect(node.attrs).toEqual({ label: 'ops', value: '42' })
  })

  it('handles mixed attr styles in one tag', () => {
    const out = parse('[grid columns="3" gap=md][col]A[/col][col]B[/col][/grid]')
    const grid = out[0] as Shortcode
    expect(grid.tag).toBe('grid')
    expect(grid.attrs).toEqual({ columns: '3', gap: 'md' })
    expect(grid.children).toHaveLength(2)
  })

  it('preserves nested shortcode order alongside text', () => {
    const text =
      'before [card title="X"]hello [chip color="primary"]beta[/chip] world[/card] after'
    const out = parse(text)
    expect(out[0]).toEqual({ type: 'text', value: 'before ' })
    const card = out[1] as Shortcode
    expect(card.tag).toBe('card')
    expect(card.children[0]).toEqual({ type: 'text', value: 'hello ' })
    const chip = card.children[1] as Shortcode
    expect(chip.tag).toBe('chip')
    expect(chip.children).toEqual([{ type: 'text', value: 'beta' }])
    expect(out[2]).toEqual({ type: 'text', value: ' after' })
  })
})

describe('markdown link disambiguation', () => {
  it('treats `[label](url)` as text, not a shortcode', () => {
    const out = parse('see [card](https://example.com) for more')
    for (const node of out) {
      expect(node.type).toBe('text')
    }
    const joined = out
      .map((n) => (n.type === 'text' ? n.value : ''))
      .join('')
    expect(joined).toContain('[card]')
  })

  it('still treats `[name attrs](url)` as a shortcode', () => {
    const out = parse('[card title="x"]body[/card](trailing)')
    expect(out[0].type).toBe('shortcode')
  })

  it('self-close marker disambiguates from link refs', () => {
    const out = parse('[divider /](trailing)')
    expect(out[0].type).toBe('shortcode')
    expect((out[0] as Shortcode).selfClosing).toBe(true)
  })
})

describe('validate', () => {
  it('returns valid for clean input against the registry', () => {
    const result = validate('[card title="x"]body[/card]', KNOWN_SHORTCODES)
    expect(result.valid).toBe(true)
    expect(result.unknownTags).toEqual([])
    expect(result.errors).toEqual([])
    expect(result.shortcodesFound).toHaveLength(1)
  })

  it('reports unknown tags', () => {
    const result = validate('[mystery]oops[/mystery]', KNOWN_SHORTCODES)
    expect(result.valid).toBe(false)
    expect(result.unknownTags).toContain('mystery')
  })

  it('dedupes repeated unknown tags', () => {
    const result = validate('[x]a[/x] [x]b[/x] [y]c[/y]', KNOWN_SHORTCODES)
    expect([...result.unknownTags].sort()).toEqual(['x', 'y'])
  })

  it('reports unclosed opens', () => {
    const result = validate('[card title="x"]unfinished', KNOWN_SHORTCODES)
    expect(result.valid).toBe(false)
    expect(result.errors.some((e) => e.includes('unclosed'))).toBe(true)
  })

  it('reports stray closes', () => {
    const result = validate('text [/card] more', KNOWN_SHORTCODES)
    expect(result.valid).toBe(false)
    expect(result.errors.some((e) => e.includes('stray close'))).toBe(true)
  })

  it('detects mismatched nesting', () => {
    const result = validate('[card][panel][/card][/panel]', KNOWN_SHORTCODES)
    expect(result.valid).toBe(false)
    const errorText = result.errors.join(' ')
    expect(errorText).toContain('unclosed')
    expect(errorText).toContain('stray close')
  })

  it('treats empty input as valid', () => {
    const result = validate('', KNOWN_SHORTCODES)
    expect(result.valid).toBe(true)
    expect(result.shortcodesFound).toEqual([])
  })
})

describe('hasShortcodes', () => {
  it('returns true when at least one tag-like token appears', () => {
    expect(hasShortcodes('[card title="x"]body[/card]')).toBe(true)
    expect(hasShortcodes('[divider /]')).toBe(true)
  })

  it('returns false for plain prose and markdown', () => {
    expect(hasShortcodes('hello world')).toBe(false)
    expect(hasShortcodes('## heading\n\n- item')).toBe(false)
  })
})
