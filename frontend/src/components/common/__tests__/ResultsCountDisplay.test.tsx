import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { NoResultsDisplay, ResultsCountDisplay } from '../ResultsCountDisplay'
/**
 * Tests for ResultsCountDisplay component
 *
 * Tests the results count display and no results display components.
 * Run with: npm test
 */



const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('ResultsCountDisplay', () => {
  describe('Basic rendering', () => {
    it('renders current and total counts', () => {
      renderWithTheme(
        <ResultsCountDisplay current={10} total={100} entityName="items" />
      )
      // Use getAllByText since values appear in multiple places
      expect(screen.getAllByText('10').length).toBeGreaterThanOrEqual(1)
      expect(screen.getAllByText('100').length).toBeGreaterThanOrEqual(1)
    })

    it('renders entity name', () => {
      renderWithTheme(
        <ResultsCountDisplay current={5} total={50} entityName="agents" />
      )
      expect(screen.getByText(/agents/)).toBeInTheDocument()
    })

    it('displays "Showing X of Y" format', () => {
      renderWithTheme(
        <ResultsCountDisplay current={5} total={50} entityName="agents" />
      )
      expect(screen.getByRole('status')).toHaveTextContent(/Showing.*5.*of.*50.*agents/)
    })
  })

  describe('Loading state', () => {
    it('shows skeleton when isLoading is true', () => {
      const { container } = renderWithTheme(
        <ResultsCountDisplay
          current={0}
          total={0}
          entityName="items"
          isLoading
        />
      )
      // Should show skeleton element
      expect(container.querySelector('.MuiSkeleton-root')).toBeInTheDocument()
    })

    it('does not show text content when loading', () => {
      renderWithTheme(
        <ResultsCountDisplay
          current={10}
          total={100}
          entityName="items"
          isLoading
        />
      )
      expect(screen.queryByRole('status')).not.toBeInTheDocument()
    })

    it('does not show clear filters when loading', () => {
      const onClearFilters = vi.fn()
      renderWithTheme(
        <ResultsCountDisplay
          current={0}
          total={0}
          entityName="items"
          isLoading
          hasActiveFilters
          onClearFilters={onClearFilters}
        />
      )
      expect(screen.queryByText(/Clear/)).not.toBeInTheDocument()
    })
  })

  describe('Active filters', () => {
    it('shows clear filters button when hasActiveFilters is true', () => {
      const onClearFilters = vi.fn()
      renderWithTheme(
        <ResultsCountDisplay
          current={5}
          total={50}
          entityName="items"
          hasActiveFilters
          onClearFilters={onClearFilters}
        />
      )
      expect(screen.getByText(/Clear filters/i)).toBeInTheDocument()
    })

    it('calls onClearFilters when clear button is clicked', () => {
      const onClearFilters = vi.fn()
      renderWithTheme(
        <ResultsCountDisplay
          current={5}
          total={50}
          entityName="items"
          hasActiveFilters
          onClearFilters={onClearFilters}
        />
      )
      fireEvent.click(screen.getByText(/Clear filters/i))
      expect(onClearFilters).toHaveBeenCalledTimes(1)
    })

    it('does not show clear button when hasActiveFilters is false', () => {
      renderWithTheme(
        <ResultsCountDisplay
          current={5}
          total={50}
          entityName="items"
          hasActiveFilters={false}
        />
      )
      expect(screen.queryByText(/Clear/i)).not.toBeInTheDocument()
    })

    it('does not show clear button when onClearFilters is not provided', () => {
      renderWithTheme(
        <ResultsCountDisplay
          current={5}
          total={50}
          entityName="items"
          hasActiveFilters
        />
      )
      expect(screen.queryByText(/Clear/i)).not.toBeInTheDocument()
    })
  })

  describe('Variants', () => {
    it('renders standard variant with full text', () => {
      renderWithTheme(
        <ResultsCountDisplay
          current={10}
          total={100}
          entityName="items"
          variant="standard"
        />
      )
      expect(screen.getByRole('status')).toHaveTextContent(/Showing.*of.*items/)
    })

    it('renders compact variant with minimal text', () => {
      renderWithTheme(
        <ResultsCountDisplay
          current={10}
          total={100}
          entityName="items"
          variant="compact"
        />
      )
      const status = screen.getByRole('status')
      expect(status).toHaveTextContent(/items/)
    })

    it('renders detailed variant with filter indicator', () => {
      renderWithTheme(
        <ResultsCountDisplay
          current={10}
          total={100}
          entityName="items"
          variant="detailed"
          hasActiveFilters
        />
      )
      expect(screen.getByText(/filtered/i)).toBeInTheDocument()
    })
  })

  describe('Edge cases', () => {
    it('handles zero results', () => {
      renderWithTheme(
        <ResultsCountDisplay current={0} total={0} entityName="items" />
      )
      expect(screen.getByRole('status')).toBeInTheDocument()
    })

    it('handles current equal to total', () => {
      renderWithTheme(
        <ResultsCountDisplay current={50} total={50} entityName="items" />
      )
      expect(screen.getByRole('status')).toHaveTextContent(/Showing.*50.*of.*50/)
    })

    it('accepts custom sx prop', () => {
      const { container } = renderWithTheme(
        <ResultsCountDisplay
          current={10}
          total={100}
          entityName="items"
          sx={{ marginTop: 2 }}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('has status role', () => {
      renderWithTheme(
        <ResultsCountDisplay current={10} total={100} entityName="items" />
      )
      expect(screen.getByRole('status')).toBeInTheDocument()
    })

    it('has aria-live polite', () => {
      renderWithTheme(
        <ResultsCountDisplay current={10} total={100} entityName="items" />
      )
      expect(screen.getByRole('status')).toHaveAttribute('aria-live', 'polite')
    })
  })
})

describe('NoResultsDisplay', () => {
  describe('Basic rendering', () => {
    it('renders no results message', () => {
      renderWithTheme(<NoResultsDisplay entityName="agents" />)
      expect(screen.getByText(/No agents available/i)).toBeInTheDocument()
    })

    it('shows filter message when hasActiveFilters is true', () => {
      renderWithTheme(
        <NoResultsDisplay entityName="agents" hasActiveFilters />
      )
      expect(screen.getByText(/No agents match your filters/i)).toBeInTheDocument()
    })

    it('shows search query in message when provided', () => {
      renderWithTheme(
        <NoResultsDisplay
          entityName="agents"
          hasActiveFilters
          searchQuery="test"
        />
      )
      expect(screen.getByText(/No agents match "test"/i)).toBeInTheDocument()
    })
  })

  describe('Clear filters', () => {
    it('shows clear filters button when hasActiveFilters is true', () => {
      const onClearFilters = vi.fn()
      renderWithTheme(
        <NoResultsDisplay
          entityName="items"
          hasActiveFilters
          onClearFilters={onClearFilters}
        />
      )
      expect(screen.getByText(/Clear filters/i)).toBeInTheDocument()
    })

    it('calls onClearFilters when clear button is clicked', () => {
      const onClearFilters = vi.fn()
      renderWithTheme(
        <NoResultsDisplay
          entityName="items"
          hasActiveFilters
          onClearFilters={onClearFilters}
        />
      )
      fireEvent.click(screen.getByText(/Clear filters/i))
      expect(onClearFilters).toHaveBeenCalledTimes(1)
    })

    it('does not show clear button without filters', () => {
      renderWithTheme(<NoResultsDisplay entityName="items" />)
      expect(screen.queryByText(/Clear/i)).not.toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('has status role', () => {
      renderWithTheme(<NoResultsDisplay entityName="agents" />)
      expect(screen.getByRole('status')).toBeInTheDocument()
    })
  })

  describe('Styling', () => {
    it('accepts custom sx prop', () => {
      const { container } = renderWithTheme(
        <NoResultsDisplay entityName="agents" sx={{ padding: 4 }} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })
})
