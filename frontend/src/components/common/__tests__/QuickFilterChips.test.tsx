import StarIcon from '@mui/icons-material/Star'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { QuickFilterPreset } from '../discoveryConstants'
import { FilterToggle, QuickFilterChips } from '../QuickFilterChips'
/**
 * Tests for QuickFilterChips component
 *
 * Tests the quick filter toggle chips for discovery pages.
 * Run with: npm test
 */



const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const mockFilters: QuickFilterPreset[] = [
  { key: 'featured', label: 'Featured', description: 'Show featured items' },
  { key: 'verified', label: 'Verified', description: 'Show verified items' },
  { key: 'popular', label: 'Popular', description: 'Show popular items' },
]

describe('QuickFilterChips', () => {
  describe('Rendering', () => {
    it('renders all filter chips', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={() => {}}
        />
      )
      expect(screen.getByText('Featured')).toBeInTheDocument()
      expect(screen.getByText('Verified')).toBeInTheDocument()
      expect(screen.getByText('Popular')).toBeInTheDocument()
    })

    it('renders with label when provided', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={() => {}}
          label="Filters"
        />
      )
      expect(screen.getByText('Filters:')).toBeInTheDocument()
    })

    it('does not render label when not provided', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={() => {}}
        />
      )
      expect(screen.queryByText('Filters:')).not.toBeInTheDocument()
    })

    it('renders empty when no filters provided', () => {
      const { container } = renderWithTheme(
        <QuickFilterChips
          filters={[]}
          activeFilters={[]}
          onToggle={() => {}}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Active state', () => {
    it('marks active filters with aria-pressed true', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={['featured']}
          onToggle={() => {}}
        />
      )
      const featuredChip = screen.getByText('Featured').closest('[role="button"]')
      expect(featuredChip).toHaveAttribute('aria-pressed', 'true')
    })

    it('marks inactive filters with aria-pressed false', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={['featured']}
          onToggle={() => {}}
        />
      )
      const verifiedChip = screen.getByText('Verified').closest('[role="button"]')
      expect(verifiedChip).toHaveAttribute('aria-pressed', 'false')
    })

    it('supports multiple active filters', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={['featured', 'verified']}
          onToggle={() => {}}
        />
      )
      const featuredChip = screen.getByText('Featured').closest('[role="button"]')
      const verifiedChip = screen.getByText('Verified').closest('[role="button"]')
      expect(featuredChip).toHaveAttribute('aria-pressed', 'true')
      expect(verifiedChip).toHaveAttribute('aria-pressed', 'true')
    })
  })

  describe('Toggle behavior', () => {
    it('calls onToggle with filter key when chip is clicked', () => {
      const onToggle = vi.fn()
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={onToggle}
        />
      )
      fireEvent.click(screen.getByText('Featured'))
      expect(onToggle).toHaveBeenCalledWith('featured')
    })

    it('calls onToggle for each chip clicked', () => {
      const onToggle = vi.fn()
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={onToggle}
        />
      )
      fireEvent.click(screen.getByText('Featured'))
      fireEvent.click(screen.getByText('Verified'))
      expect(onToggle).toHaveBeenCalledTimes(2)
      expect(onToggle).toHaveBeenCalledWith('featured')
      expect(onToggle).toHaveBeenCalledWith('verified')
    })
  })

  describe('Clear all button', () => {
    it('shows clear all button when there are active filters', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={['featured']}
          onToggle={() => {}}
          onClearAll={() => {}}
          showClearAll
        />
      )
      expect(screen.getByText('Clear')).toBeInTheDocument()
    })

    it('does not show clear all button when no active filters', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={() => {}}
          onClearAll={() => {}}
          showClearAll
        />
      )
      expect(screen.queryByText('Clear')).not.toBeInTheDocument()
    })

    it('does not show clear all button when showClearAll is false', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={['featured']}
          onToggle={() => {}}
          onClearAll={() => {}}
          showClearAll={false}
        />
      )
      expect(screen.queryByText('Clear')).not.toBeInTheDocument()
    })

    it('calls onClearAll when clear button is clicked', () => {
      const onClearAll = vi.fn()
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={['featured']}
          onToggle={() => {}}
          onClearAll={onClearAll}
          showClearAll
        />
      )
      fireEvent.click(screen.getByText('Clear'))
      expect(onClearAll).toHaveBeenCalledTimes(1)
    })
  })

  describe('Keyboard navigation', () => {
    it('toggles filter on Enter key', () => {
      const onToggle = vi.fn()
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={onToggle}
        />
      )
      const chip = screen.getByText('Featured')
      fireEvent.keyDown(chip, { key: 'Enter' })
      expect(onToggle).toHaveBeenCalledWith('featured')
    })

    it('toggles filter on Space key', () => {
      const onToggle = vi.fn()
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={onToggle}
        />
      )
      const chip = screen.getByText('Featured')
      fireEvent.keyDown(chip, { key: ' ' })
      expect(onToggle).toHaveBeenCalledWith('featured')
    })

    it('does not toggle on other keys', () => {
      const onToggle = vi.fn()
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={onToggle}
        />
      )
      const chip = screen.getByText('Featured')
      fireEvent.keyDown(chip, { key: 'Tab' })
      expect(onToggle).not.toHaveBeenCalled()
    })
  })

  describe('Size variants', () => {
    it('renders small size', () => {
      const { container } = renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={() => {}}
          size="small"
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders medium size', () => {
      const { container } = renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={() => {}}
          size="medium"
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('has proper role for filter group', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={() => {}}
        />
      )
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('has accessible aria-label', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={() => {}}
          label="Category filters"
        />
      )
      const group = screen.getByRole('group')
      expect(group).toHaveAttribute('aria-label', 'Category filters')
    })

    it('chips are focusable', () => {
      renderWithTheme(
        <QuickFilterChips
          filters={mockFilters}
          activeFilters={[]}
          onToggle={() => {}}
        />
      )
      // The Chip component (with role="button") has the tabindex, not the label text
      const chip = screen.getByText('Featured').closest('[role="button"]')
      expect(chip).toHaveAttribute('tabindex', '0')
    })
  })
})

describe('FilterToggle', () => {
  describe('Rendering', () => {
    it('renders with label', () => {
      renderWithTheme(
        <FilterToggle
          filterKey="test"
          label="Test Filter"
          active={false}
          onToggle={() => {}}
        />
      )
      expect(screen.getByText('Test Filter')).toBeInTheDocument()
    })

    it('renders with icon', () => {
      renderWithTheme(
        <FilterToggle
          filterKey="test"
          label="Test Filter"
          icon={<StarIcon data-testid="star-icon" />}
          active={false}
          onToggle={() => {}}
        />
      )
      expect(screen.getByTestId('star-icon')).toBeInTheDocument()
    })
  })

  describe('Active state', () => {
    it('has aria-pressed true when active', () => {
      renderWithTheme(
        <FilterToggle
          filterKey="test"
          label="Test Filter"
          active={true}
          onToggle={() => {}}
        />
      )
      const chip = screen.getByText('Test Filter').closest('[role="button"]')
      expect(chip).toHaveAttribute('aria-pressed', 'true')
    })

    it('has aria-pressed false when inactive', () => {
      renderWithTheme(
        <FilterToggle
          filterKey="test"
          label="Test Filter"
          active={false}
          onToggle={() => {}}
        />
      )
      const chip = screen.getByText('Test Filter').closest('[role="button"]')
      expect(chip).toHaveAttribute('aria-pressed', 'false')
    })
  })

  describe('Toggle behavior', () => {
    it('calls onToggle when clicked', () => {
      const onToggle = vi.fn()
      renderWithTheme(
        <FilterToggle
          filterKey="test"
          label="Test Filter"
          active={false}
          onToggle={onToggle}
        />
      )
      fireEvent.click(screen.getByText('Test Filter'))
      expect(onToggle).toHaveBeenCalledTimes(1)
    })
  })

  describe('Tooltip', () => {
    it('renders with description tooltip', () => {
      const { container } = renderWithTheme(
        <FilterToggle
          filterKey="test"
          label="Test Filter"
          description="This is a test filter"
          active={false}
          onToggle={() => {}}
        />
      )
      // Tooltip wrapper should be present
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Size variants', () => {
    it('renders small size', () => {
      const { container } = renderWithTheme(
        <FilterToggle
          filterKey="test"
          label="Test"
          active={false}
          onToggle={() => {}}
          size="small"
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders medium size', () => {
      const { container } = renderWithTheme(
        <FilterToggle
          filterKey="test"
          label="Test"
          active={false}
          onToggle={() => {}}
          size="medium"
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })
})
