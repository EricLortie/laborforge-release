import { describe, expect, it } from 'vitest'

import { processContent } from '../ContentPostProcessor'

/**
 * Math/LaTeX delimiter normalization (latex-normalizer processor).
 *
 * Tests run the full processContent() pipeline (the integration boundary).
 * Gated on MATH_RENDERING_ENABLED (true) — see config/mathRendering.ts.
 */
describe('ContentPostProcessor — math/LaTeX normalization', () => {
  it('converts inline [math]…[/math] to $…$ (the format existing content uses)', () => {
    const out = processContent('The value [math]\\Delta x[/math] is small.')
    expect(out).toContain('$\\Delta x$')
    expect(out).not.toContain('[math]')
  })

  it('converts a block [math] … [/math] to a $$ display block', () => {
    const out = processContent('Equation:\n\n[math]\nK = \\frac{1}{2}\n[/math]\n')
    expect(out).toContain('$$')
    expect(out).toContain('K = \\frac{1}{2}')
    expect(out).not.toContain('[math]')
  })

  it('converts \\( \\) inline and \\[ \\] display bracket delimiters', () => {
    expect(processContent('inline \\(a+b\\) here')).toContain('$a+b$')
    expect(processContent('block \\[a+b\\] here')).toContain('$$a+b$$')
  })

  it('escapes currency $ followed by a digit so prices are not parsed as math', () => {
    const out = processContent('It costs $5 and $10 total.')
    expect(out).toContain('\\$5')
    expect(out).toContain('\\$10')
  })

  it('leaves $-then-letter inline math intact (not treated as currency)', () => {
    const out = processContent('The variable $x$ is free.')
    expect(out).toContain('$x$')
    expect(out).not.toContain('\\$x')
  })

  it('does not touch $ inside inline code', () => {
    const out = processContent('Use `$5` as a literal price token.')
    expect(out).toContain('`$5`')
    expect(out).not.toContain('\\$5')
  })

  it('does not inject a paragraph break inside a multi-line display block', () => {
    const out = processContent('[math]\na = b\nc = d\n[/math]')
    // The two equation lines must stay adjacent — no blank line between them.
    expect(out).not.toMatch(/a = b\n\s*\nc = d/)
  })

  it('converts a math/latex fenced code block to a $$ display block', () => {
    const out = processContent('```math\nE = mc^2\n```')
    expect(out).toContain('$$')
    expect(out).toContain('E = mc^2')
    expect(out).not.toContain('```math')
  })

  it('wraps a bare \\begin{align} … \\end{align} environment in $$', () => {
    const out = processContent('\\begin{align}\na &= b\n\\end{align}')
    expect(out).toContain('$$')
    expect(out).toContain('\\begin{align}')
  })

  it('does not double-wrap a \\begin{matrix} already inside [math]', () => {
    const out = processContent('[math]\\begin{matrix}a & b\\end{matrix}[/math]')
    expect(out).not.toContain('$$$$')
    expect(out).toContain('\\begin{matrix}')
  })

  it('leaves plain prose with no math untouched', () => {
    const input = 'Just a normal sentence with no math at all.'
    expect(processContent(input)).toContain(input)
  })
})
