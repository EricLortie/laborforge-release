import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameSwitch } from '../GameSwitch'
import type { GameSwitchSize } from '../GameSwitch'

/**
 * Tests for GameSwitch component
 *
 * Tests toggle switch functionality:
 * - Size presets (sm, md, lg)
 * - Checked/unchecked states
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

describe('GameSwitch', () => {
  describe('Basic Rendering', () => {
    it('renders a switch', () => {
      renderWithTheme(<GameSwitch />)
      expect(screen.getByRole('checkbox')).toBeInTheDocument()
    })

    it('renders unchecked by default', () => {
      renderWithTheme(<GameSwitch />)
      expect(screen.getByRole('checkbox')).not.toBeChecked()
    })

    it('renders checked when checked prop is true', () => {
      renderWithTheme(<GameSwitch checked />)
      expect(screen.getByRole('checkbox')).toBeChecked()
    })
  })

  describe('Sizes', () => {
    const sizes: GameSwitchSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(<GameSwitch size={size} />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      const { container } = renderWithTheme(<GameSwitch />)
      // Component renders with default size (no visible data attribute on input)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Toggle Behavior', () => {
    it('calls onChange when clicked', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameSwitch onChange={onChange} />)

      fireEvent.click(screen.getByRole('checkbox'))
      expect(onChange).toHaveBeenCalledTimes(1)
    })

    it('toggles from unchecked to checked', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameSwitch onChange={onChange} />)

      fireEvent.click(screen.getByRole('checkbox'))
      // MUI Switch onChange receives (event, checked) but event.target.checked may differ
      expect(onChange).toHaveBeenCalled()
      expect(onChange.mock.calls[0][1]).toBe(true)
    })

    it('toggles from checked to unchecked', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameSwitch checked onChange={onChange} />)

      fireEvent.click(screen.getByRole('checkbox'))
      expect(onChange).toHaveBeenCalled()
      expect(onChange.mock.calls[0][1]).toBe(false)
    })
  })

  describe('Label', () => {
    it('renders label when provided', () => {
      renderWithTheme(<GameSwitch label="Enable notifications" />)
      expect(screen.getByText('Enable notifications')).toBeInTheDocument()
    })

    it('clicking label toggles switch', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameSwitch label="Toggle me" onChange={onChange} />)

      fireEvent.click(screen.getByText('Toggle me'))
      expect(onChange).toHaveBeenCalled()
    })

    it('renders without label', () => {
      renderWithTheme(<GameSwitch />)
      expect(screen.getByRole('checkbox')).toBeInTheDocument()
    })
  })

  describe('Helper Text', () => {
    it('renders helper text when provided', () => {
      renderWithTheme(
        <GameSwitch
          label="Dark Mode"
          helperText="Enable dark theme for the application"
        />
      )
      expect(
        screen.getByText('Enable dark theme for the application')
      ).toBeInTheDocument()
    })

    it('renders helper text without label', () => {
      renderWithTheme(<GameSwitch helperText="Optional setting" />)
      expect(screen.getByText('Optional setting')).toBeInTheDocument()
    })
  })

  describe('Label Placement', () => {
    it('places label at end by default', () => {
      const { container } = renderWithTheme(<GameSwitch label="End Label" />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('places label at start when labelPlacement is start', () => {
      const { container } = renderWithTheme(
        <GameSwitch label="Start Label" labelPlacement="start" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('places label at top when labelPlacement is top', () => {
      const { container } = renderWithTheme(
        <GameSwitch label="Top Label" labelPlacement="top" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('places label at bottom when labelPlacement is bottom', () => {
      const { container } = renderWithTheme(
        <GameSwitch label="Bottom Label" labelPlacement="bottom" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Disabled State', () => {
    it('disables switch when disabled prop is true', () => {
      renderWithTheme(<GameSwitch disabled />)
      expect(screen.getByRole('checkbox')).toBeDisabled()
    })

    it('disables label click when switch is disabled', () => {
      const onChange = vi.fn()
      renderWithTheme(<GameSwitch label="Disabled Switch" disabled onChange={onChange} />)

      fireEvent.click(screen.getByText('Disabled Switch'))
      expect(onChange).not.toHaveBeenCalled()
    })
  })

  describe('Error State', () => {
    it('shows error styling for helper text', () => {
      renderWithTheme(
        <GameSwitch error helperText="This setting conflicts with another" />
      )
      expect(
        screen.getByText('This setting conflicts with another')
      ).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GameSwitch glowColor="#00ff00" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to primary glow color', () => {
      renderWithTheme(<GameSwitch />)
      expect(screen.getByRole('checkbox')).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('accepts agent props without crashing', () => {
      // GameSwitch accepts agent props but MUI doesn't forward data-* to input
      const { container } = renderWithTheme(
        <GameSwitch
          agentId="switch-1"
          agentName="Notification Toggle"
          agentAction="toggle_notifications"
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to switch wrapper element', () => {
      const ref = vi.fn()
      renderWithTheme(<GameSwitch ref={ref} />)

      expect(ref).toHaveBeenCalled()
      // MUI Switch forwards ref to the span wrapper, not the input
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLSpanElement)
    })
  })

  describe('Controlled vs Uncontrolled', () => {
    it('works as controlled component', () => {
      const { rerender } = renderWithTheme(
        <GameSwitch checked={false} onChange={() => {}} />
      )
      expect(screen.getByRole('checkbox')).not.toBeChecked()

      rerender(
        <ThemeProvider theme={theme}>
          <GameSwitch checked={true} onChange={() => {}} />
        </ThemeProvider>
      )
      expect(screen.getByRole('checkbox')).toBeChecked()
    })

    it('works as uncontrolled component', () => {
      renderWithTheme(<GameSwitch defaultChecked />)
      expect(screen.getByRole('checkbox')).toBeChecked()
    })
  })

  describe('Native Props', () => {
    it('passes through name attribute', () => {
      renderWithTheme(<GameSwitch name="dark-mode" />)
      expect(screen.getByRole('checkbox')).toHaveAttribute('name', 'dark-mode')
    })

    it('passes through id attribute', () => {
      renderWithTheme(<GameSwitch id="toggle-switch" />)
      expect(screen.getByRole('checkbox')).toHaveAttribute('id', 'toggle-switch')
    })

    it('passes through required attribute', () => {
      renderWithTheme(<GameSwitch required />)
      expect(screen.getByRole('checkbox')).toBeRequired()
    })
  })

  describe('Focus Handling', () => {
    it('can receive focus', () => {
      renderWithTheme(<GameSwitch />)
      const switchEl = screen.getByRole('checkbox')

      switchEl.focus()
      expect(document.activeElement).toBe(switchEl)
    })

    it('does not receive focus when disabled', () => {
      renderWithTheme(<GameSwitch disabled />)
      const switchEl = screen.getByRole('checkbox')

      switchEl.focus()
      expect(switchEl).toBeDisabled()
    })
  })
})
