import { describe, expect, it } from 'vitest'

import { stripMarkdownToText } from '../markdownText'

describe('stripMarkdownToText', () => {
  it('strips bold/italic markers and collapses whitespace', () => {
    expect(
      stripMarkdownToText('Daily Report: The Lofts\n**Period:** June 22, 2026 **Generated:** today'),
    ).toBe('Daily Report: The Lofts Period: June 22, 2026 Generated: today')
  })

  it('strips headings, blockquotes and bullets', () => {
    expect(stripMarkdownToText('# Title\n> quote\n- one\n- two')).toBe('Title quote one two')
  })

  it('keeps link and image text, drops the syntax', () => {
    expect(stripMarkdownToText('see [the docs](https://x.y) and ![logo](a.png)')).toBe(
      'see the docs and logo',
    )
  })

  it('keeps inline-code text and leaves underscores intact', () => {
    expect(stripMarkdownToText('use `agent_memories` not the_other_thing')).toBe(
      'use agent_memories not the_other_thing',
    )
  })

  it('returns empty string for nullish/empty input', () => {
    expect(stripMarkdownToText(null)).toBe('')
    expect(stripMarkdownToText(undefined)).toBe('')
    expect(stripMarkdownToText('')).toBe('')
  })
})
