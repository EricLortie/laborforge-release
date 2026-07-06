/**
 * Tests for the WebMCP output-format utilities.
 *
 * Covers the new createUIHint / `_meta.ui` integration into createToolResult
 * so tools can advertise a ui:// resource alongside their raw JSON. The hint
 * shape mirrors SEP-1865 backend tool results, so the chat surface's existing
 * `extractUIResourceMeta` consumer works without a separate code path.
 *
 * Also pins the older formatForMCP / extractFromMCP / createNavigationHint
 * surfaces so they don't regress.
 *
 * Run with: npm test
 */

import { describe, expect, it } from 'vitest'
import {
  createNavigationHint,
  createToolResult,
  createUIHint,
  extractFromMCP,
  formatErrorForMCP,
  formatForMCP,
  type MCPCallToolResult,
} from '../utils/format'

describe('createUIHint', () => {
  it('accepts a resourceUri-only hint', () => {
    const hint = createUIHint({ resourceUri: 'ui://content/glossary' })
    expect(hint.resourceUri).toBe('ui://content/glossary')
  })

  it('accepts inline text content', () => {
    const hint = createUIHint({
      content: { mimeType: 'text/html', text: '<p>hi</p>' },
    })
    expect(hint.content?.text).toBe('<p>hi</p>')
  })

  it('accepts Remote-DOM script content', () => {
    const hint = createUIHint({
      content: { script: 'createRoot().render(<ui-button label="Save"/>)', framework: 'react' },
    })
    expect(hint.content?.script).toContain('ui-button')
    expect(hint.content?.framework).toBe('react')
  })

  it('accepts blob content', () => {
    const hint = createUIHint({
      content: { mimeType: 'image/png', blob: 'aGVsbG8=' },
    })
    expect(hint.content?.blob).toBe('aGVsbG8=')
  })

  it('rejects a hint with no resourceUri and no content', () => {
    expect(() => createUIHint({})).toThrow(/either resourceUri or content/)
  })

  it('rejects a hint with empty content fields', () => {
    expect(() =>
      createUIHint({ content: { mimeType: 'text/html' } }),
    ).toThrow(/either resourceUri or content/)
  })

  it('rejects a non-ui:// resourceUri', () => {
    expect(() =>
      createUIHint({ resourceUri: 'https://example.org/bad' }),
    ).toThrow(/ui:\/\/ scheme/)
  })

  it('returns a fresh object (no aliasing)', () => {
    const input = { resourceUri: 'ui://x/y', caption: 'X' }
    const hint = createUIHint(input)
    expect(hint).not.toBe(input)
    expect(hint).toEqual(input)
  })
})

describe('createToolResult with UI hint', () => {
  it('attaches the hint under _meta.ui (SEP-1865 shape)', () => {
    const result = createToolResult(
      { ecosystems: [{ slug: 'a' }], total: 1 },
      { ui: { resourceUri: 'ui://content/ecosystem-list' } },
    )
    expect(result._meta).toBeTruthy()
    const meta = result._meta as { ui: { resourceUri: string } }
    expect(meta.ui.resourceUri).toBe('ui://content/ecosystem-list')
  })

  it('preserves the raw data fields alongside _meta', () => {
    const result = createToolResult(
      { count: 7 },
      { ui: { resourceUri: 'ui://content/c' } },
    )
    expect(result.count).toBe(7)
  })

  it('still supports navigation + pagination + cache options', () => {
    const result = createToolResult(
      { rows: [] },
      {
        navigation: { browseAll: '/discover' },
        pagination: { page: 1, total: 50, hasMore: true },
        cache: { maxAge: 60, key: 'test' },
        ui: { resourceUri: 'ui://content/c' },
      },
    )
    expect(result._navigation).toEqual({ browseAll: '/discover' })
    expect(result._pagination).toEqual({ page: 1, total: 50, hasMore: true })
    expect(result._cache).toEqual({ maxAge: 60, key: 'test' })
    expect((result._meta as { ui: { resourceUri: string } }).ui.resourceUri).toBe(
      'ui://content/c',
    )
  })

  it('does not write _meta when no UI hint is supplied (preserves prior behavior)', () => {
    const result = createToolResult(
      { x: 1 },
      { navigation: { home: '/' } },
    )
    expect(result._meta).toBeUndefined()
  })

  it('propagates createUIHint validation errors', () => {
    expect(() =>
      createToolResult({ x: 1 }, { ui: { resourceUri: 'not-a-ui-uri' } as any }),
    ).toThrow(/ui:\/\/ scheme/)
  })
})

describe('formatForMCP / formatErrorForMCP / extractFromMCP', () => {
  it('formatForMCP wraps a plain object in a text content block', () => {
    const out = formatForMCP({ x: 1, y: 'two' })
    expect(out.content).toHaveLength(1)
    expect(out.content[0].type).toBe('text')
    const parsed = JSON.parse(out.content[0].text!)
    expect(parsed).toEqual({ x: 1, y: 'two' })
  })

  it('formatForMCP passes through an already-MCP-shaped result', () => {
    const existing: MCPCallToolResult = {
      content: [{ type: 'text', text: 'hi' }],
    }
    expect(formatForMCP(existing)).toBe(existing)
  })

  it('formatForMCP handles null', () => {
    const out = formatForMCP(null)
    expect(out.content[0].text).toBe('')
  })

  it('formatErrorForMCP carries the message and isError=true', () => {
    const out = formatErrorForMCP(new Error('boom'))
    expect(out.isError).toBe(true)
    expect(out.content[0].text).toContain('boom')
  })

  it('extractFromMCP round-trips a JSON object', () => {
    const out = extractFromMCP(formatForMCP({ q: 7 }))
    expect(out).toEqual({ q: 7 })
  })

  it('extractFromMCP returns text when body is not JSON', () => {
    const out = extractFromMCP({
      content: [{ type: 'text', text: 'plain' }],
    })
    expect(out).toBe('plain')
  })

  it('extractFromMCP returns null on empty content', () => {
    const out = extractFromMCP({ content: [{ type: 'text', text: '' }] })
    expect(out).toBeNull()
  })
})

describe('createNavigationHint', () => {
  it('produces a navigation block with a hint text', () => {
    const out = createNavigationHint({ home: '/', discover: '/discover' })
    expect(out._navigation).toEqual({ home: '/', discover: '/discover' })
    expect(typeof out._hint).toBe('string')
  })
})
