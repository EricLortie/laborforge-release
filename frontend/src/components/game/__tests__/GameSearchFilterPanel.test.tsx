import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameSearchFilterPanel } from '../GameSearchFilterPanel'
import type { GameFilterConfig } from '../GameSearchFilterPanel'

/**
 * Tests for GameSearchFilterPanel's filter-visibility logic.
 *
 * A filter whose only option is an "All X" placeholder offers no real choice,
 * so the panel should drop it. When nothing usable remains (no search, no
 * multi-option filter, no toggles) the panel renders nothing instead of an
 * empty shell. Covers the discover "dead category filter" cleanup.
 */

const theme = createTheme({ palette: { mode: 'dark' } })

const renderWithTheme = (ui: React.ReactElement) =>
  render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)

const filter = (over: Partial<GameFilterConfig>): GameFilterConfig => ({
  key: 'category',
  label: 'Category',
  value: '',
  onChange: vi.fn(),
  options: [{ value: '', label: 'All Categories' }],
  ...over,
})

describe('GameSearchFilterPanel filter visibility', () => {
  it('renders a filter that offers real choices', () => {
    renderWithTheme(
      <GameSearchFilterPanel
        showSearch={false}
        wrapped={false}
        filters={[
          filter({
            options: [
              { value: '', label: 'All Categories' },
              { value: 'ai', label: 'AI' },
            ],
          }),
        ]}
      />
    )
    expect(screen.queryAllByText('Category').length).toBeGreaterThan(0)
  })

  it('drops a filter whose only option is the "All" placeholder', () => {
    renderWithTheme(
      <GameSearchFilterPanel showSearch={false} wrapped={false} filters={[filter({})]} />
    )
    expect(screen.queryAllByText('Category').length).toBe(0)
  })

  it('renders nothing when no search, no usable filter, and no toggles remain', () => {
    const { container } = renderWithTheme(
      <GameSearchFilterPanel showSearch={false} wrapped={false} filters={[filter({})]} />
    )
    expect(container).toBeEmptyDOMElement()
  })

  it('keeps a usable filter while dropping a single-option sibling', () => {
    renderWithTheme(
      <GameSearchFilterPanel
        showSearch={false}
        wrapped={false}
        filters={[
          filter({}),
          filter({
            key: 'show',
            label: 'Show',
            options: [
              { value: '', label: 'All content' },
              { value: 'featured', label: 'Featured only' },
            ],
          }),
        ]}
      />
    )
    expect(screen.queryAllByText('Category').length).toBe(0)
    expect(screen.queryAllByText('Show').length).toBeGreaterThan(0)
  })

  it('still renders when search is present even if all filters are dropped', () => {
    renderWithTheme(
      <GameSearchFilterPanel
        showSearch
        onSearchChange={vi.fn()}
        searchPlaceholder="Search ecosystems..."
        wrapped={false}
        filters={[filter({})]}
      />
    )
    expect(screen.getByPlaceholderText('Search ecosystems...')).toBeInTheDocument()
  })
})
