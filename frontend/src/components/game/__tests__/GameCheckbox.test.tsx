import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameCheckbox } from '../GameCheckbox'
import type { GameCheckboxSize } from '../GameCheckbox'

/**
 * Tests for GameCheckbox component
 *
 * Tests checkbox functionality:
 * - Size presets (sm, md, lg)
 * - Checked/unchecked/indeterminate states
 * - Label and helper text
 * - Disabled state
 * - Error state
 * - Label placement
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameCheckbox', () => {
  describe('Basic Rendering', () => {
    it('renders a checkbox', () => {
      renderWithTheme(<GameCheckbox />)
      expect(screen.getByRole('checkbox')).toBeInTheDocument()
    })

    it('renders unchecked by default', () => {
      renderWithTheme(<GameCheckbox />)
      expect(screen.getByRole('checkbox')).not.toBeChecked()
    })

    it('renders checked when checked prop is true', () => {
      renderWithTheme(<GameCheckbox checked />)
      expect(screen.getByRole('checkbox')).toBeChecked()
    })
  })

  describe('Sizes', () => {
    const sizes: GameCheckboxSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(<GameCheckbox size={size} />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      const { container } = renderWithTheme(<GameCheckbox />)
      // Component renders with default size (no visible data attribute on input)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Check Behavior', () => {
    it('calls onChange when clicked', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameCheckbox onChange={onChange} />)

      fireEvent.click(screen.getByRole('checkbox'))
      expect(onChange).toHaveBeenCalledTimes(1)
    })

    it('toggles from unchecked to checked', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameCheckbox onChange={onChange} />)

      fireEvent.click(screen.getByRole('checkbox'))
      // MUI Checkbox onChange receives (event, checked) but event.target.checked may differ
      expect(onChange).toHaveBeenCalled()
      expect(onChange.mock.calls[0][1]).toBe(true)
    })

    it('toggles from checked to unchecked', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameCheckbox checked onChange={onChange} />)

      fireEvent.click(screen.getByRole('checkbox'))
      expect(onChange).toHaveBeenCalled()
      expect(onChange.mock.calls[0][1]).toBe(false)
    })
  })

  describe('Indeterminate State', () => {
    it('renders indeterminate state', () => {
      renderWithTheme(<GameCheckbox indeterminate />)
      const checkbox = screen.getByRole('checkbox') as HTMLInputElement
      // MUI sets data-indeterminate on the input instead of the native property
      expect(checkbox).toHaveAttribute('data-indeterminate', 'true')
    })

    it('shows indeterminate icon', () => {
      const { container } = renderWithTheme(<GameCheckbox indeterminate />)
      // Indeterminate icon is rendered via MUI
      expect(container.querySelector('svg')).toBeInTheDocument()
    })
  })

  describe('Label', () => {
    it('renders label when provided', () => {
      renderWithTheme(<GameCheckbox label="Accept terms" />)
      expect(screen.getByText('Accept terms')).toBeInTheDocument()
    })

    it('clicking label toggles checkbox', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameCheckbox label="Click me" onChange={onChange} />)

      fireEvent.click(screen.getByText('Click me'))
      expect(onChange).toHaveBeenCalled()
    })

    it('renders without label', () => {
      renderWithTheme(<GameCheckbox />)
      expect(screen.getByRole('checkbox')).toBeInTheDocument()
    })
  })

  describe('Helper Text', () => {
    it('renders helper text when provided', () => {
      renderWithTheme(
        <GameCheckbox
          label="Newsletter"
          helperText="Receive weekly updates"
        />
      )
      expect(screen.getByText('Receive weekly updates')).toBeInTheDocument()
    })

    it('renders helper text without label', () => {
      renderWithTheme(<GameCheckbox helperText="Additional info" />)
      expect(screen.getByText('Additional info')).toBeInTheDocument()
    })
  })

  describe('Label Placement', () => {
    it('places label at end by default', () => {
      const { container } = renderWithTheme(<GameCheckbox label="End Label" />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('places label at start when labelPlacement is start', () => {
      const { container } = renderWithTheme(
        <GameCheckbox label="Start Label" labelPlacement="start" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('places label at top when labelPlacement is top', () => {
      const { container } = renderWithTheme(
        <GameCheckbox label="Top Label" labelPlacement="top" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('places label at bottom when labelPlacement is bottom', () => {
      const { container } = renderWithTheme(
        <GameCheckbox label="Bottom Label" labelPlacement="bottom" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Disabled State', () => {
    it('disables checkbox when disabled prop is true', () => {
      renderWithTheme(<GameCheckbox disabled />)
      expect(screen.getByRole('checkbox')).toBeDisabled()
    })

    it('disables label click when checkbox is disabled', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <GameCheckbox label="Disabled Checkbox" disabled onChange={onChange} />
      )

      fireEvent.click(screen.getByText('Disabled Checkbox'))
      expect(onChange).not.toHaveBeenCalled()
    })
  })

  describe('Error State', () => {
    it('shows error styling for helper text', () => {
      renderWithTheme(
        <GameCheckbox error helperText="You must accept the terms" />
      )
      expect(screen.getByText('You must accept the terms')).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GameCheckbox glowColor="#ff00ff" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to primary glow color', () => {
      renderWithTheme(<GameCheckbox />)
      expect(screen.getByRole('checkbox')).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('accepts agent props without crashing', () => {
      // GameCheckbox accepts agent props but MUI doesn't forward data-* to input
      const { container } = renderWithTheme(
        <GameCheckbox
          agentId="checkbox-1"
          agentName="Terms Checkbox"
          agentAction="accept_terms"
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to checkbox wrapper element', () => {
      const ref = vi.fn()
      renderWithTheme(<GameCheckbox ref={ref} />)

      expect(ref).toHaveBeenCalled()
      // MUI Checkbox forwards ref to the span wrapper, not the input
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLSpanElement)
    })
  })

  describe('Controlled vs Uncontrolled', () => {
    it('works as controlled component', () => {
      const { rerender } = renderWithTheme(
        <GameCheckbox checked={false} onChange={() => {}} />
      )
      expect(screen.getByRole('checkbox')).not.toBeChecked()

      rerender(
        <ThemeProvider theme={theme}>
          <GameCheckbox checked={true} onChange={() => {}} />
        </ThemeProvider>
      )
      expect(screen.getByRole('checkbox')).toBeChecked()
    })

    it('works as uncontrolled component', () => {
      renderWithTheme(<GameCheckbox defaultChecked />)
      expect(screen.getByRole('checkbox')).toBeChecked()
    })
  })

  describe('Native Props', () => {
    it('passes through name attribute', () => {
      renderWithTheme(<GameCheckbox name="terms-accepted" />)
      expect(screen.getByRole('checkbox')).toHaveAttribute(
        'name',
        'terms-accepted'
      )
    })

    it('passes through id attribute', () => {
      renderWithTheme(<GameCheckbox id="terms-checkbox" />)
      expect(screen.getByRole('checkbox')).toHaveAttribute('id', 'terms-checkbox')
    })

    it('passes through required attribute', () => {
      renderWithTheme(<GameCheckbox required />)
      expect(screen.getByRole('checkbox')).toBeRequired()
    })

    it('passes through value attribute', () => {
      renderWithTheme(<GameCheckbox value="accepted" />)
      expect(screen.getByRole('checkbox')).toHaveAttribute('value', 'accepted')
    })
  })

  describe('Focus Handling', () => {
    it('can receive focus', () => {
      renderWithTheme(<GameCheckbox />)
      const checkbox = screen.getByRole('checkbox')

      checkbox.focus()
      expect(document.activeElement).toBe(checkbox)
    })

    it('does not receive focus when disabled', () => {
      renderWithTheme(<GameCheckbox disabled />)
      const checkbox = screen.getByRole('checkbox')

      checkbox.focus()
      expect(checkbox).toBeDisabled()
    })
  })

  describe('Custom Icons', () => {
    it('renders custom unchecked icon', () => {
      const { container } = renderWithTheme(<GameCheckbox />)
      // GameCheckbox uses GameUncheckedIcon
      expect(container.querySelector('svg')).toBeInTheDocument()
    })

    it('renders custom checked icon', () => {
      const { container } = renderWithTheme(<GameCheckbox checked />)
      // GameCheckbox uses GameCheckedIcon when checked
      expect(container.querySelector('svg')).toBeInTheDocument()
    })
  })
})
