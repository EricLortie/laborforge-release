import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { StatusTimeline } from '../StatusTimeline'
import type { StatusTimelineItem } from '../StatusTimeline'

/**
 * Tests for StatusTimeline (Phase 6.6).
 *
 * Covers:
 * - Renders one StatusPill per item (both orientations)
 * - Empty state rendering
 * - Click handler wiring
 * - Orientation data attribute
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const sampleItems: StatusTimelineItem[] = [
  {
    state: 'healthy',
    started_at: '2026-05-17T12:00:00Z',
    ended_at: '2026-05-17T13:00:00Z',
    reason: 'All providers responding',
  },
  {
    state: 'degraded',
    started_at: '2026-05-17T13:00:00Z',
    ended_at: '2026-05-17T13:30:00Z',
    reason: 'OpenAI rate-limited',
  },
  {
    state: 'healthy',
    started_at: '2026-05-17T13:30:00Z',
    reason: 'Auto-recovered via probe',
  },
]

describe('StatusTimeline', () => {
  describe('Basic rendering', () => {
    it('renders one pill per item (horizontal)', () => {
      const { container } = renderWithTheme(<StatusTimeline items={sampleItems} />)
      const pills = container.querySelectorAll('[data-game-component="status-pill"]')
      expect(pills.length).toBe(sampleItems.length)
    })

    it('renders one pill per item (vertical)', () => {
      const { container } = renderWithTheme(
        <StatusTimeline items={sampleItems} orientation="vertical" />,
      )
      const pills = container.querySelectorAll('[data-game-component="status-pill"]')
      expect(pills.length).toBe(sampleItems.length)
    })

    it('renders the empty state when items is empty', () => {
      renderWithTheme(<StatusTimeline items={[]} emptyLabel="Nothing yet" />)
      expect(screen.getByText('Nothing yet')).toBeInTheDocument()
    })
  })

  describe('Data attributes', () => {
    it('marks horizontal orientation', () => {
      const { container } = renderWithTheme(
        <StatusTimeline items={sampleItems} orientation="horizontal" />,
      )
      const root = container.querySelector('[data-game-component="status-timeline"]')
      expect(root).toHaveAttribute('data-orientation', 'horizontal')
    })

    it('marks vertical orientation', () => {
      const { container } = renderWithTheme(
        <StatusTimeline items={sampleItems} orientation="vertical" />,
      )
      const root = container.querySelector('[data-game-component="status-timeline"]')
      expect(root).toHaveAttribute('data-orientation', 'vertical')
    })
  })

  describe('Click handler', () => {
    it('invokes onItemClick with the clicked item and index', () => {
      const onItemClick = vi.fn()
      const { container } = renderWithTheme(
        <StatusTimeline items={sampleItems} onItemClick={onItemClick} />,
      )
      const pills = container.querySelectorAll('[data-game-component="status-pill"]')
      fireEvent.click(pills[1])
      expect(onItemClick).toHaveBeenCalledTimes(1)
      expect(onItemClick).toHaveBeenCalledWith(sampleItems[1], 1)
    })
  })
})
