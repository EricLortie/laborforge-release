import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { PAGE_SIZE_OPTIONS } from '../discoveryConstants'
import { PageSizeInline, PageSizeSelector } from '../PageSizeSelector'
/**
 * Tests for PageSizeSelector component
 *
 * Tests the page size selector dropdown and inline variants.
 * Run with: npm test
 */



const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('PageSizeSelector', () => {
  describe('Rendering', () => {
    it('renders with current value', () => {
      renderWithTheme(
        <PageSizeSelector value={12} onChange={() => {}} />
      )
      // The select should show the current value
      expect(screen.getByRole('combobox')).toBeInTheDocument()
    })

    it('renders label in full variant', () => {
      renderWithTheme(
        <PageSizeSelector value={12} onChange={() => {}} variant="full" />
      )
      expect(screen.getByText('Show')).toBeInTheDocument()
      expect(screen.getByText('per page')).toBeInTheDocument()
    })

    it('does not render label in compact variant', () => {
      renderWithTheme(
        <PageSizeSelector value={12} onChange={() => {}} variant="compact" />
      )
      expect(screen.queryByText('Show')).not.toBeInTheDocument()
      expect(screen.queryByText('per page')).not.toBeInTheDocument()
    })

    it('renders with custom label', () => {
      renderWithTheme(
        <PageSizeSelector
          value={12}
          onChange={() => {}}
          variant="full"
          label="Display"
        />
      )
      expect(screen.getByText('Display')).toBeInTheDocument()
    })
  })

  describe('Options', () => {
    it('uses default PAGE_SIZE_OPTIONS', () => {
      renderWithTheme(
        <PageSizeSelector value={12} onChange={() => {}} />
      )
      const select = screen.getByRole('combobox')
      fireEvent.mouseDown(select)

      // Check that default options are available
      PAGE_SIZE_OPTIONS.forEach((option) => {
        expect(screen.getByRole('option', { name: option.label })).toBeInTheDocument()
      })
    })

    it('uses custom options when provided', () => {
      const customOptions = [
        { value: 5, label: '5 items' },
        { value: 10, label: '10 items' },
      ]
      renderWithTheme(
        <PageSizeSelector value={5} onChange={() => {}} options={customOptions} />
      )
      const select = screen.getByRole('combobox')
      fireEvent.mouseDown(select)

      expect(screen.getByRole('option', { name: '5 items' })).toBeInTheDocument()
      expect(screen.getByRole('option', { name: '10 items' })).toBeInTheDocument()
    })
  })

  describe('Selection behavior', () => {
    it('calls onChange with new value when option is selected', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <PageSizeSelector value={12} onChange={onChange} />
      )
      const select = screen.getByRole('combobox')
      fireEvent.mouseDown(select)

      // Find and click a different option
      const option24 = screen.getByRole('option', { name: /24/ })
      fireEvent.click(option24)

      expect(onChange).toHaveBeenCalledWith(24)
    })

    it('passes numeric value to onChange', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <PageSizeSelector value={12} onChange={onChange} />
      )
      const select = screen.getByRole('combobox')
      fireEvent.mouseDown(select)

      const option = screen.getByRole('option', { name: /48/ })
      fireEvent.click(option)

      expect(onChange).toHaveBeenCalledWith(48)
      expect(typeof onChange.mock.calls[0][0]).toBe('number')
    })
  })

  describe('Disabled state', () => {
    it('disables select when disabled is true', () => {
      renderWithTheme(
        <PageSizeSelector value={12} onChange={() => {}} disabled />
      )
      const select = screen.getByRole('combobox')
      expect(select).toHaveAttribute('aria-disabled', 'true')
    })

    it('does not open dropdown when disabled', () => {
      renderWithTheme(
        <PageSizeSelector value={12} onChange={() => {}} disabled />
      )
      const select = screen.getByRole('combobox')
      fireEvent.mouseDown(select)

      // Options should not be visible
      expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('has accessible aria-label', () => {
      renderWithTheme(
        <PageSizeSelector value={12} onChange={() => {}} />
      )
      const select = screen.getByRole('combobox')
      expect(select).toHaveAttribute('aria-label', 'Results per page')
    })
  })

  describe('Custom styling', () => {
    it('accepts sx prop', () => {
      const { container } = renderWithTheme(
        <PageSizeSelector
          value={12}
          onChange={() => {}}
          sx={{ marginTop: 2 }}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })
})

describe('PageSizeInline', () => {
  describe('Rendering', () => {
    it('renders all option buttons', () => {
      renderWithTheme(
        <PageSizeInline value={12} onChange={() => {}} />
      )
      expect(screen.getByText('12')).toBeInTheDocument()
      expect(screen.getByText('24')).toBeInTheDocument()
      expect(screen.getByText('48')).toBeInTheDocument()
    })

    it('renders custom options', () => {
      renderWithTheme(
        <PageSizeInline
          value={10}
          onChange={() => {}}
          options={[10, 20, 50]}
        />
      )
      expect(screen.getByText('10')).toBeInTheDocument()
      expect(screen.getByText('20')).toBeInTheDocument()
      expect(screen.getByText('50')).toBeInTheDocument()
    })
  })

  describe('Selection state', () => {
    it('marks current value as selected', () => {
      renderWithTheme(
        <PageSizeInline value={24} onChange={() => {}} />
      )
      const button24 = screen.getByText('24')
      expect(button24).toHaveAttribute('aria-pressed', 'true')
    })

    it('marks other values as not selected', () => {
      renderWithTheme(
        <PageSizeInline value={24} onChange={() => {}} />
      )
      const button12 = screen.getByText('12')
      const button48 = screen.getByText('48')
      expect(button12).toHaveAttribute('aria-pressed', 'false')
      expect(button48).toHaveAttribute('aria-pressed', 'false')
    })
  })

  describe('Selection behavior', () => {
    it('calls onChange when option is clicked', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <PageSizeInline value={12} onChange={onChange} />
      )
      fireEvent.click(screen.getByText('24'))
      expect(onChange).toHaveBeenCalledWith(24)
    })

    it('calls onChange with correct value for each option', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <PageSizeInline value={12} onChange={onChange} />
      )

      fireEvent.click(screen.getByText('24'))
      expect(onChange).toHaveBeenCalledWith(24)

      fireEvent.click(screen.getByText('48'))
      expect(onChange).toHaveBeenCalledWith(48)

      fireEvent.click(screen.getByText('12'))
      expect(onChange).toHaveBeenCalledWith(12)
    })
  })

  describe('Accessibility', () => {
    it('has role group', () => {
      renderWithTheme(
        <PageSizeInline value={12} onChange={() => {}} />
      )
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('has accessible aria-label', () => {
      renderWithTheme(
        <PageSizeInline value={12} onChange={() => {}} />
      )
      const group = screen.getByRole('group')
      expect(group).toHaveAttribute('aria-label', 'Results per page')
    })

    it('buttons are focusable', () => {
      renderWithTheme(
        <PageSizeInline value={12} onChange={() => {}} />
      )
      const button = screen.getByText('12')
      button.focus()
      expect(document.activeElement).toBe(button)
    })
  })

  describe('Custom styling', () => {
    it('accepts sx prop', () => {
      const { container } = renderWithTheme(
        <PageSizeInline
          value={12}
          onChange={() => {}}
          sx={{ marginTop: 2 }}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })
})
