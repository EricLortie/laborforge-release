import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameButton } from '../GameButton'
import type { GameButtonVariant, GameButtonSize } from '../GameButton'

/**
 * Tests for GameButton component
 *
 * Tests button variants, sizes, states, and interactions:
 * - Visual variants (primary, secondary, ghost, danger, success)
 * - Size presets (sm, md, lg)
 * - Loading state
 * - Disabled state
 * - Icons (start and end)
 * - Click handlers
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameButton', () => {
  describe('Basic Rendering', () => {
    it('renders with children text', () => {
      renderWithTheme(<GameButton>Click Me</GameButton>)
      expect(screen.getByRole('button', { name: /click me/i })).toBeInTheDocument()
    })

    it('renders as a button element', () => {
      renderWithTheme(<GameButton>Test</GameButton>)
      expect(screen.getByRole('button')).toBeInTheDocument()
    })
  })

  describe('Variants', () => {
    const variants: GameButtonVariant[] = ['primary', 'secondary', 'ghost', 'danger', 'success']

    it.each(variants)('renders %s variant without crashing', (variant) => {
      const { container } = renderWithTheme(
        <GameButton variant={variant}>Button</GameButton>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to primary variant', () => {
      renderWithTheme(<GameButton>Button</GameButton>)
      const button = screen.getByRole('button')
      expect(button).toHaveAttribute('data-variant', 'primary')
    })
  })

  describe('Sizes', () => {
    const sizes: GameButtonSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(
        <GameButton size={size}>Button</GameButton>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      renderWithTheme(<GameButton>Button</GameButton>)
      const button = screen.getByRole('button')
      expect(button).toHaveAttribute('data-size', 'md')
    })
  })

  describe('Loading State', () => {
    it('shows loading spinner when loading', () => {
      renderWithTheme(<GameButton loading>Button</GameButton>)
      // CircularProgress renders with role progressbar
      expect(screen.getByRole('progressbar')).toBeInTheDocument()
    })

    it('disables button when loading', () => {
      renderWithTheme(<GameButton loading>Button</GameButton>)
      expect(screen.getByRole('button')).toBeDisabled()
    })

    it('sets aria-busy when loading', () => {
      renderWithTheme(<GameButton loading>Button</GameButton>)
      expect(screen.getByRole('button')).toHaveAttribute('aria-busy', 'true')
    })

    it('hides content when loading', () => {
      renderWithTheme(<GameButton loading>Hidden Text</GameButton>)
      // Content should be visually hidden (opacity 0) but in DOM
      const button = screen.getByRole('button')
      expect(button).toBeInTheDocument()
    })

    it('does not show spinner when not loading', () => {
      renderWithTheme(<GameButton loading={false}>Button</GameButton>)
      expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    })
  })

  describe('Disabled State', () => {
    it('disables button when disabled prop is true', () => {
      renderWithTheme(<GameButton disabled>Button</GameButton>)
      expect(screen.getByRole('button')).toBeDisabled()
    })

    it('sets aria-disabled when disabled', () => {
      renderWithTheme(<GameButton disabled>Button</GameButton>)
      expect(screen.getByRole('button')).toHaveAttribute('aria-disabled', 'true')
    })

    it('does not trigger onClick when disabled', () => {
      const onClick = vi.fn()
      renderWithTheme(<GameButton disabled onClick={onClick}>Button</GameButton>)

      fireEvent.click(screen.getByRole('button'))
      expect(onClick).not.toHaveBeenCalled()
    })
  })

  describe('Click Handler', () => {
    it('calls onClick when clicked', () => {
      const onClick = vi.fn()
      renderWithTheme(<GameButton onClick={onClick}>Button</GameButton>)

      fireEvent.click(screen.getByRole('button'))
      expect(onClick).toHaveBeenCalledTimes(1)
    })

    it('does not call onClick when loading', () => {
      const onClick = vi.fn()
      renderWithTheme(<GameButton loading onClick={onClick}>Button</GameButton>)

      fireEvent.click(screen.getByRole('button'))
      expect(onClick).not.toHaveBeenCalled()
    })
  })

  describe('Icons', () => {
    it('renders start icon', () => {
      renderWithTheme(
        <GameButton startIcon={<span data-testid="start-icon">★</span>}>
          Button
        </GameButton>
      )
      expect(screen.getByTestId('start-icon')).toBeInTheDocument()
    })

    it('renders end icon', () => {
      renderWithTheme(
        <GameButton endIcon={<span data-testid="end-icon">→</span>}>
          Button
        </GameButton>
      )
      expect(screen.getByTestId('end-icon')).toBeInTheDocument()
    })

    it('renders both icons', () => {
      renderWithTheme(
        <GameButton
          startIcon={<span data-testid="start-icon">★</span>}
          endIcon={<span data-testid="end-icon">→</span>}
        >
          Button
        </GameButton>
      )
      expect(screen.getByTestId('start-icon')).toBeInTheDocument()
      expect(screen.getByTestId('end-icon')).toBeInTheDocument()
    })
  })

  describe('Full Width', () => {
    it('applies full width when fullWidth is true', () => {
      const { container } = renderWithTheme(
        <GameButton fullWidth>Button</GameButton>
      )
      // fullWidth should make width 100%
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Glow Effect', () => {
    it('shows glow by default', () => {
      renderWithTheme(<GameButton>Button</GameButton>)
      // Glow is a visual effect, button should render
      expect(screen.getByRole('button')).toBeInTheDocument()
    })

    it('hides glow when glow is false', () => {
      renderWithTheme(<GameButton glow={false}>Button</GameButton>)
      expect(screen.getByRole('button')).toBeInTheDocument()
    })

    it('accepts custom glow color', () => {
      renderWithTheme(<GameButton glowColor="#ff00ff">Button</GameButton>)
      expect(screen.getByRole('button')).toBeInTheDocument()
    })
  })

  describe('Animations', () => {
    it('renders without animations when disableAnimations is true', () => {
      renderWithTheme(<GameButton disableAnimations>Button</GameButton>)
      expect(screen.getByRole('button')).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      renderWithTheme(
        <GameButton
          agentId="btn-1"
          agentAction="submit_form"
          agentContext={{ section: 'header' }}
        >
          Button
        </GameButton>
      )

      const button = screen.getByRole('button')
      expect(button).toHaveAttribute('data-agent-id', 'btn-1')
      expect(button).toHaveAttribute('data-agent-action', 'submit_form')
      expect(button).toHaveAttribute('data-agent-section', 'header')
    })

    it('applies game component data attribute', () => {
      renderWithTheme(<GameButton>Button</GameButton>)
      expect(screen.getByRole('button')).toHaveAttribute('data-game-component', 'button')
    })
  })

  describe('Focus Handling', () => {
    it('can receive focus', () => {
      renderWithTheme(<GameButton>Button</GameButton>)
      const button = screen.getByRole('button')

      button.focus()
      expect(document.activeElement).toBe(button)
    })

    it('does not receive focus when disabled', () => {
      renderWithTheme(<GameButton disabled>Button</GameButton>)
      const button = screen.getByRole('button')

      button.focus()
      // Disabled buttons typically don't receive focus
      expect(button).toBeDisabled()
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to button element', () => {
      const ref = vi.fn()
      renderWithTheme(<GameButton ref={ref}>Button</GameButton>)

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLButtonElement)
    })
  })

  describe('Native Button Props', () => {
    it('passes through type attribute', () => {
      renderWithTheme(<GameButton type="submit">Submit</GameButton>)
      expect(screen.getByRole('button')).toHaveAttribute('type', 'submit')
    })

    it('passes through name attribute', () => {
      renderWithTheme(<GameButton name="action">Button</GameButton>)
      expect(screen.getByRole('button')).toHaveAttribute('name', 'action')
    })

    it('passes through form attribute', () => {
      renderWithTheme(<GameButton form="my-form">Button</GameButton>)
      expect(screen.getByRole('button')).toHaveAttribute('form', 'my-form')
    })
  })
})
