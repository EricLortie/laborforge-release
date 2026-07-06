import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GamePaginationControls } from '../GamePaginationControls'
/**
 * Tests for GamePaginationControls component
 *
 * Tests the game-themed pagination controls for discovery pages.
 * Run with: npm test
 *
 * Note: This component uses 0-indexed pages internally.
 */



const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GamePaginationControls', () => {
  describe('Basic rendering', () => {
    it('renders pagination controls', () => {
      renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={10}
          onPageChange={() => {}}
        />
      )
      expect(screen.getByRole('navigation', { name: 'Pagination' })).toBeInTheDocument()
    })

    it('renders previous and next buttons', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
        />
      )
      expect(screen.getByLabelText('Go to previous page')).toBeInTheDocument()
      expect(screen.getByLabelText('Go to next page')).toBeInTheDocument()
    })

    it('renders page info when showPageInfo is true', () => {
      renderWithTheme(
        <GamePaginationControls
          page={2}
          totalPages={10}
          onPageChange={() => {}}
          showPageInfo
        />
      )
      // Page is 0-indexed, so page 2 displays as "Page 3 of 10"
      expect(screen.getByText(/Page 3 of 10/)).toBeInTheDocument()
    })
  })

  describe('Button states', () => {
    it('disables previous button on first page', () => {
      renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={10}
          onPageChange={() => {}}
        />
      )
      expect(screen.getByLabelText('Go to previous page')).toBeDisabled()
    })

    it('enables previous button when not on first page', () => {
      renderWithTheme(
        <GamePaginationControls
          page={1}
          totalPages={10}
          onPageChange={() => {}}
        />
      )
      expect(screen.getByLabelText('Go to previous page')).not.toBeDisabled()
    })

    it('disables next button on last page', () => {
      renderWithTheme(
        <GamePaginationControls
          page={9}
          totalPages={10}
          onPageChange={() => {}}
        />
      )
      expect(screen.getByLabelText('Go to next page')).toBeDisabled()
    })

    it('enables next button when not on last page', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
        />
      )
      expect(screen.getByLabelText('Go to next page')).not.toBeDisabled()
    })

    it('disables both buttons on single page', () => {
      renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={1}
          onPageChange={() => {}}
          hideOnSinglePage={false}
        />
      )
      expect(screen.getByLabelText('Go to previous page')).toBeDisabled()
      expect(screen.getByLabelText('Go to next page')).toBeDisabled()
    })
  })

  describe('Page navigation', () => {
    it('calls onPageChange with previous page when previous is clicked', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      fireEvent.click(screen.getByLabelText('Go to previous page'))
      expect(onPageChange).toHaveBeenCalledWith(4)
    })

    it('calls onPageChange with next page when next is clicked', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      fireEvent.click(screen.getByLabelText('Go to next page'))
      expect(onPageChange).toHaveBeenCalledWith(6)
    })

    it('does not call onPageChange when previous is clicked on first page', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      fireEvent.click(screen.getByLabelText('Go to previous page'))
      expect(onPageChange).not.toHaveBeenCalled()
    })

    it('does not call onPageChange when next is clicked on last page', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={9}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      fireEvent.click(screen.getByLabelText('Go to next page'))
      expect(onPageChange).not.toHaveBeenCalled()
    })
  })

  describe('Keyboard navigation', () => {
    it('navigates to previous page on ArrowLeft key', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      const nav = screen.getByRole('navigation')
      fireEvent.keyDown(nav, { key: 'ArrowLeft' })
      expect(onPageChange).toHaveBeenCalledWith(4)
    })

    it('navigates to next page on ArrowRight key', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      const nav = screen.getByRole('navigation')
      fireEvent.keyDown(nav, { key: 'ArrowRight' })
      expect(onPageChange).toHaveBeenCalledWith(6)
    })

    it('navigates to first page on Home key', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      const nav = screen.getByRole('navigation')
      fireEvent.keyDown(nav, { key: 'Home' })
      expect(onPageChange).toHaveBeenCalledWith(0)
    })

    it('navigates to last page on End key', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      const nav = screen.getByRole('navigation')
      fireEvent.keyDown(nav, { key: 'End' })
      expect(onPageChange).toHaveBeenCalledWith(9)
    })

    it('does not navigate past first page', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      const nav = screen.getByRole('navigation')
      fireEvent.keyDown(nav, { key: 'ArrowLeft' })
      expect(onPageChange).not.toHaveBeenCalled()
    })

    it('does not navigate past last page', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={9}
          totalPages={10}
          onPageChange={onPageChange}
        />
      )
      const nav = screen.getByRole('navigation')
      fireEvent.keyDown(nav, { key: 'ArrowRight' })
      expect(onPageChange).not.toHaveBeenCalled()
    })
  })

  describe('Variants', () => {
    it('renders minimal variant', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          variant="minimal"
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
      // Minimal variant doesn't show page info
      expect(screen.queryByText(/Page/)).not.toBeInTheDocument()
    })

    it('renders standard variant (default)', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          variant="standard"
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
    })

    it('renders full variant', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          variant="full"
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
    })

    it('full variant shows first/last page buttons', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          variant="full"
        />
      )
      expect(screen.getByLabelText('Go to first page')).toBeInTheDocument()
      expect(screen.getByLabelText('Go to last page')).toBeInTheDocument()
    })

    it('full variant first/last buttons work correctly', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={onPageChange}
          variant="full"
        />
      )

      fireEvent.click(screen.getByLabelText('Go to first page'))
      expect(onPageChange).toHaveBeenCalledWith(0)

      onPageChange.mockClear()
      fireEvent.click(screen.getByLabelText('Go to last page'))
      expect(onPageChange).toHaveBeenCalledWith(9)
    })
  })

  describe('Size variants', () => {
    it('renders small size', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          size="sm"
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
    })

    it('renders medium size (default)', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          size="md"
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
    })

    it('renders large size', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          size="lg"
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
    })
  })

  describe('hideOnSinglePage', () => {
    it('hides controls when totalPages is 1 and hideOnSinglePage is true', () => {
      const { container } = renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={1}
          onPageChange={() => {}}
          hideOnSinglePage
        />
      )
      expect(container.firstChild).toBeNull()
    })

    it('shows controls when totalPages is 1 and hideOnSinglePage is false', () => {
      renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={1}
          onPageChange={() => {}}
          hideOnSinglePage={false}
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
    })

    it('shows controls when totalPages > 1 regardless of hideOnSinglePage', () => {
      renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={5}
          onPageChange={() => {}}
          hideOnSinglePage
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
    })
  })

  describe('Edge cases', () => {
    it('handles totalPages 0 gracefully', () => {
      const { container } = renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={0}
          onPageChange={() => {}}
          hideOnSinglePage
        />
      )
      // Should hide with 0 total pages
      expect(container.firstChild).toBeNull()
    })

    it('handles two pages correctly', () => {
      renderWithTheme(
        <GamePaginationControls
          page={0}
          totalPages={2}
          onPageChange={() => {}}
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
      expect(screen.getByText(/Page 1 of 2/)).toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('has proper navigation landmark', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
        />
      )
      expect(screen.getByRole('navigation', { name: 'Pagination' })).toBeInTheDocument()
    })

    it('buttons have accessible labels', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
        />
      )
      expect(screen.getByLabelText('Go to previous page')).toBeInTheDocument()
      expect(screen.getByLabelText('Go to next page')).toBeInTheDocument()
    })

    it('full variant buttons have accessible labels', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          variant="full"
        />
      )
      expect(screen.getByLabelText('Go to first page')).toBeInTheDocument()
      expect(screen.getByLabelText('Go to last page')).toBeInTheDocument()
    })

    it('navigation is focusable for keyboard navigation', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
        />
      )
      const nav = screen.getByRole('navigation')
      expect(nav).toHaveAttribute('tabindex', '0')
    })
  })

  describe('Custom styling', () => {
    it('accepts sx prop', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          sx={{ marginTop: 2 }}
        />
      )
      expect(screen.getByRole('navigation')).toBeInTheDocument()
    })
  })

  describe('Custom page info format', () => {
    it('uses custom pageInfoFormat when provided', () => {
      renderWithTheme(
        <GamePaginationControls
          page={2}
          totalPages={10}
          onPageChange={() => {}}
          pageInfoFormat={(page, total) => `${page}/${total}`}
        />
      )
      expect(screen.getByText('3/10')).toBeInTheDocument()
    })
  })

  describe('Disabled state', () => {
    it('disables all controls when disabled is true', () => {
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={() => {}}
          disabled
        />
      )
      expect(screen.getByLabelText('Go to previous page')).toBeDisabled()
      expect(screen.getByLabelText('Go to next page')).toBeDisabled()
    })

    it('does not call onPageChange when disabled', () => {
      const onPageChange = vi.fn()
      renderWithTheme(
        <GamePaginationControls
          page={5}
          totalPages={10}
          onPageChange={onPageChange}
          disabled
        />
      )
      const nav = screen.getByRole('navigation')
      fireEvent.keyDown(nav, { key: 'ArrowRight' })
      expect(onPageChange).not.toHaveBeenCalled()
    })
  })
})
