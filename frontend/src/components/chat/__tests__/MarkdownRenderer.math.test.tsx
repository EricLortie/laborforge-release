import React from 'react'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

// react-syntax-highlighter pulls in refractor (ESM), which the vitest CJS loader
// can't require. Stub it — these tests exercise math rendering, not code blocks.
vi.mock('react-syntax-highlighter', () => ({
  Prism: ({ children }: { children?: React.ReactNode }) => <pre>{children}</pre>,
}))

import MarkdownRenderer from '../MarkdownRenderer'

/**
 * End-to-end math rendering through MarkdownRenderer (latex-normalizer pre-process
 * → remark-math → rehype-sanitize → rehype-katex). A `.katex` element in the
 * output proves the full pipeline parsed + rendered — and, crucially, that the
 * math spans SURVIVED rehype-sanitize (the open question in the plan).
 */
const theme = createTheme({ palette: { mode: 'dark' } })

function renderMd(content: string) {
  return render(
    <ThemeProvider theme={theme}>
      <MarkdownRenderer content={content} />
    </ThemeProvider>,
  )
}

describe('MarkdownRenderer — math/LaTeX rendering (KaTeX)', () => {
  it('renders $$…$$ display math', () => {
    const { container } = renderMd('$$E = mc^2$$')
    expect(container.querySelector('.katex')).toBeTruthy()
  })

  it('renders $…$ inline math', () => {
    const { container } = renderMd('The value $x^{2}$ appears here.')
    expect(container.querySelector('.katex')).toBeTruthy()
  })

  it('renders \\( … \\) bracket inline math', () => {
    const { container } = renderMd('inline \\(a + b\\) here')
    expect(container.querySelector('.katex')).toBeTruthy()
  })

  it('renders the [math] … [/math] delimiter existing content uses', () => {
    const { container } = renderMd('value [math]\\frac{\\hbar}{2}[/math] is small')
    expect(container.querySelector('.katex')).toBeTruthy()
  })

  it('renders a Hipster Energy block equation ([math] on its own lines)', () => {
    const { container } = renderMd(
      '[math]\nK(Vn) = \\frac{1}{(R_1 + Vn)(R_2 + Vn)}\n[/math]',
    )
    expect(container.querySelector('.katex')).toBeTruthy()
  })

  it('renders the Hipster Energy Heisenberg inline equation', () => {
    const { container } = renderMd(
      'simultaneously:[math]\\Delta x \\cdot \\Delta p \\geq \\frac{\\hbar}{2}[/math]',
    )
    expect(container.querySelector('.katex')).toBeTruthy()
  })

  it('renders a math/latex fenced code block', () => {
    const { container } = renderMd('```math\nE = mc^2\n```')
    expect(container.querySelector('.katex')).toBeTruthy()
  })

  it('renders a bare \\begin{align} environment (no $$ wrapper)', () => {
    const { container } = renderMd('\\begin{align}\na &= b\n\\end{align}')
    expect(container.querySelector('.katex')).toBeTruthy()
  })

  it('renders a $$-wrapped \\begin{align} environment', () => {
    const { container } = renderMd('$$\\begin{align}\na &= b\n\\end{align}$$')
    expect(container.querySelector('.katex')).toBeTruthy()
  })

  it('does NOT render currency $5 / $10 as math', () => {
    const { container } = renderMd('It costs $5 and $10 total.')
    expect(container.querySelector('.katex')).toBeFalsy()
    expect(container.textContent).toContain('$5')
    expect(container.textContent).toContain('$10')
  })
})
