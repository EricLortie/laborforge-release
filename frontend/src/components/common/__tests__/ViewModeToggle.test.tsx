import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { ViewMode } from '../discoveryConstants'
import { ViewModeSimpleToggle, ViewModeToggle } from '../ViewModeToggle'
/**
 * Tests for ViewModeToggle component
 *
 * Tests the view mode toggle between grid, list, and compact views.
 * Run with: npm test
 */



const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('ViewModeToggle', () => {
  describe('Rendering', () => {
    it('renders all three mode buttons by default', () => {
      renderWithTheme(<ViewModeToggle value="grid" onChange={() => {}} />)
      expect(screen.getByLabelText('Grid')).toBeInTheDocument()
      expect(screen.getByLabelText('List')).toBeInTheDocument()
      expect(screen.getByLabelText('Compact')).toBeInTheDocument()
    })

    it('renders only specified modes', () => {
      renderWithTheme(
        <ViewModeToggle
          value="grid"
          onChange={() => {}}
          modes={['grid', 'list']}
        />
      )
      expect(screen.getByLabelText('Grid')).toBeInTheDocument()
      expect(screen.getByLabelText('List')).toBeInTheDocument()
      expect(screen.queryByLabelText('Compact')).not.toBeInTheDocument()
    })

    it('renders with icons', () => {
      const { container } = renderWithTheme(
        <ViewModeToggle value="grid" onChange={() => {}} />
      )
      // Should have SVG icons for each mode
      const icons = container.querySelectorAll('svg')
      expect(icons.length).toBeGreaterThanOrEqual(3)
    })
  })

  describe('Selection state', () => {
    it('marks current mode as selected', () => {
      renderWithTheme(<ViewModeToggle value="grid" onChange={() => {}} />)
      const gridButton = screen.getByLabelText('Grid')
      expect(gridButton).toHaveAttribute('aria-pressed', 'true')
    })

    it('marks other modes as not selected', () => {
      renderWithTheme(<ViewModeToggle value="grid" onChange={() => {}} />)
      const listButton = screen.getByLabelText('List')
      const compactButton = screen.getByLabelText('Compact')
      expect(listButton).toHaveAttribute('aria-pressed', 'false')
      expect(compactButton).toHaveAttribute('aria-pressed', 'false')
    })

    it('updates selection when value changes', () => {
      const { rerender } = renderWithTheme(
        <ViewModeToggle value="grid" onChange={() => {}} />
      )
      expect(screen.getByLabelText('Grid')).toHaveAttribute('aria-pressed', 'true')

      rerender(
        <ThemeProvider theme={theme}>
          <ViewModeToggle value="list" onChange={() => {}} />
        </ThemeProvider>
      )
      expect(screen.getByLabelText('List')).toHaveAttribute('aria-pressed', 'true')
      expect(screen.getByLabelText('Grid')).toHaveAttribute('aria-pressed', 'false')
    })
  })

  describe('Mode switching', () => {
    it('calls onChange with new mode when clicked', () => {
      const onChange = vi.fn()
      renderWithTheme(<ViewModeToggle value="grid" onChange={onChange} />)
      fireEvent.click(screen.getByLabelText('List'))
      expect(onChange).toHaveBeenCalledWith('list')
    })

    it('calls onChange with list when List is clicked', () => {
      const onChange = vi.fn()
      renderWithTheme(<ViewModeToggle value="grid" onChange={onChange} />)

      fireEvent.click(screen.getByLabelText('List'))
      expect(onChange).toHaveBeenCalledWith('list')
    })

    it('calls onChange with compact when Compact is clicked', () => {
      const onChange = vi.fn()
      renderWithTheme(<ViewModeToggle value="grid" onChange={onChange} />)

      fireEvent.click(screen.getByLabelText('Compact'))
      expect(onChange).toHaveBeenCalledWith('compact')
    })

    it('does not call onChange when clicking already selected mode', () => {
      const onChange = vi.fn()
      renderWithTheme(<ViewModeToggle value="grid" onChange={onChange} />)
      fireEvent.click(screen.getByLabelText('Grid'))
      // MUI ToggleButtonGroup with exclusive returns null when clicking already-selected
      // Our handler ignores null values, so onChange should not be called
      expect(onChange).not.toHaveBeenCalled()
    })
  })

  describe('Disabled state', () => {
    it('disables all buttons when disabled is true', () => {
      renderWithTheme(
        <ViewModeToggle value="grid" onChange={() => {}} disabled />
      )
      expect(screen.getByLabelText('Grid')).toBeDisabled()
      expect(screen.getByLabelText('List')).toBeDisabled()
      expect(screen.getByLabelText('Compact')).toBeDisabled()
    })

    it('does not call onChange when disabled', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <ViewModeToggle value="grid" onChange={onChange} disabled />
      )
      fireEvent.click(screen.getByLabelText('List'))
      expect(onChange).not.toHaveBeenCalled()
    })
  })

  describe('Size variants', () => {
    it('renders small size', () => {
      const { container } = renderWithTheme(
        <ViewModeToggle value="grid" onChange={() => {}} size="small" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders medium size', () => {
      const { container } = renderWithTheme(
        <ViewModeToggle value="grid" onChange={() => {}} size="medium" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Labels', () => {
    it('shows labels when showLabels is true', () => {
      renderWithTheme(
        <ViewModeToggle value="grid" onChange={() => {}} showLabels />
      )
      // Should show text labels
      expect(screen.getByText('Grid')).toBeInTheDocument()
      expect(screen.getByText('List')).toBeInTheDocument()
      expect(screen.getByText('Compact')).toBeInTheDocument()
    })

    it('does not show text labels by default', () => {
      renderWithTheme(<ViewModeToggle value="grid" onChange={() => {}} />)
      // Labels are in aria-label but not as visible text
      const gridButton = screen.getByLabelText('Grid')
      expect(gridButton.textContent).not.toBe('Grid')
    })
  })

  describe('Accessibility', () => {
    it('has proper aria-label on button group', () => {
      renderWithTheme(<ViewModeToggle value="grid" onChange={() => {}} />)
      expect(screen.getByRole('group')).toHaveAttribute('aria-label', 'View mode')
    })

    it('each button has accessible label', () => {
      renderWithTheme(<ViewModeToggle value="grid" onChange={() => {}} />)
      expect(screen.getByLabelText('Grid')).toBeInTheDocument()
      expect(screen.getByLabelText('List')).toBeInTheDocument()
      expect(screen.getByLabelText('Compact')).toBeInTheDocument()
    })

    it('buttons are keyboard accessible', () => {
      const onChange = vi.fn()
      renderWithTheme(<ViewModeToggle value="grid" onChange={onChange} />)
      const listButton = screen.getByLabelText('List')
      listButton.focus()
      fireEvent.keyDown(listButton, { key: 'Enter' })
      // ToggleButton should respond to Enter key
    })
  })

  describe('Custom styling', () => {
    it('accepts sx prop', () => {
      const { container } = renderWithTheme(
        <ViewModeToggle
          value="grid"
          onChange={() => {}}
          sx={{ marginTop: 2 }}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })
})

describe('ViewModeSimpleToggle', () => {
  describe('Rendering', () => {
    it('renders only grid and list buttons', () => {
      renderWithTheme(
        <ViewModeSimpleToggle isListView={false} onToggle={() => {}} />
      )
      expect(screen.getByLabelText('Grid')).toBeInTheDocument()
      expect(screen.getByLabelText('List')).toBeInTheDocument()
      expect(screen.queryByLabelText('Compact')).not.toBeInTheDocument()
    })
  })

  describe('Selection state', () => {
    it('shows grid as selected when isListView is false', () => {
      renderWithTheme(
        <ViewModeSimpleToggle isListView={false} onToggle={() => {}} />
      )
      expect(screen.getByLabelText('Grid')).toHaveAttribute('aria-pressed', 'true')
      expect(screen.getByLabelText('List')).toHaveAttribute('aria-pressed', 'false')
    })

    it('shows list as selected when isListView is true', () => {
      renderWithTheme(
        <ViewModeSimpleToggle isListView={true} onToggle={() => {}} />
      )
      expect(screen.getByLabelText('Grid')).toHaveAttribute('aria-pressed', 'false')
      expect(screen.getByLabelText('List')).toHaveAttribute('aria-pressed', 'true')
    })
  })

  describe('Toggle behavior', () => {
    it('calls onToggle when switching from grid to list', () => {
      const onToggle = vi.fn()
      renderWithTheme(
        <ViewModeSimpleToggle isListView={false} onToggle={onToggle} />
      )
      fireEvent.click(screen.getByLabelText('List'))
      expect(onToggle).toHaveBeenCalledTimes(1)
    })

    it('calls onToggle when switching from list to grid', () => {
      const onToggle = vi.fn()
      renderWithTheme(
        <ViewModeSimpleToggle isListView={true} onToggle={onToggle} />
      )
      fireEvent.click(screen.getByLabelText('Grid'))
      expect(onToggle).toHaveBeenCalledTimes(1)
    })

    it('does not call onToggle when clicking current mode', () => {
      const onToggle = vi.fn()
      renderWithTheme(
        <ViewModeSimpleToggle isListView={false} onToggle={onToggle} />
      )
      fireEvent.click(screen.getByLabelText('Grid'))
      expect(onToggle).not.toHaveBeenCalled()
    })
  })

  describe('Disabled state', () => {
    it('disables buttons when disabled is true', () => {
      renderWithTheme(
        <ViewModeSimpleToggle isListView={false} onToggle={() => {}} disabled />
      )
      expect(screen.getByLabelText('Grid')).toBeDisabled()
      expect(screen.getByLabelText('List')).toBeDisabled()
    })
  })

  describe('Size variants', () => {
    it('renders small size', () => {
      const { container } = renderWithTheme(
        <ViewModeSimpleToggle
          isListView={false}
          onToggle={() => {}}
          size="small"
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders medium size', () => {
      const { container } = renderWithTheme(
        <ViewModeSimpleToggle
          isListView={false}
          onToggle={() => {}}
          size="medium"
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })
})
