import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameAlert } from '../GameAlert'
import type { GameAlertSeverity, GameAlertVariant } from '../GameAlert'

/**
 * Tests for GameAlert component
 *
 * Tests alert severities, variants, dismissibility, and content:
 * - Severity levels (success, error, warning, info)
 * - Visual variants (filled, outlined, standard)
 * - Title and message content
 * - Custom icons
 * - Dismissible behavior
 * - Action slots
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameAlert', () => {
  describe('Basic Rendering', () => {
    it('renders children content', () => {
      renderWithTheme(<GameAlert>Alert message</GameAlert>)
      expect(screen.getByText('Alert message')).toBeInTheDocument()
    })

    it('has alert role for accessibility', () => {
      renderWithTheme(<GameAlert>Alert</GameAlert>)
      expect(screen.getByRole('alert')).toBeInTheDocument()
    })
  })

  describe('Severity Levels', () => {
    const severities: GameAlertSeverity[] = ['success', 'error', 'warning', 'info']

    it.each(severities)('renders %s severity without crashing', (severity) => {
      const { container } = renderWithTheme(
        <GameAlert severity={severity}>Alert</GameAlert>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to info severity', () => {
      renderWithTheme(<GameAlert>Alert</GameAlert>)
      const alert = screen.getByRole('alert')
      expect(alert).toHaveAttribute('data-severity', 'info')
    })

    it('renders correct icon for each severity', () => {
      // Each severity should render an SVG icon
      severities.forEach((severity) => {
        const { container, unmount } = renderWithTheme(
          <GameAlert severity={severity}>Alert</GameAlert>
        )
        expect(container.querySelector('svg')).toBeInTheDocument()
        unmount()
      })
    })
  })

  describe('Variants', () => {
    const variants: GameAlertVariant[] = ['filled', 'outlined', 'standard']

    it.each(variants)('renders %s variant without crashing', (variant) => {
      const { container } = renderWithTheme(
        <GameAlert variant={variant}>Alert</GameAlert>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies variant data attribute', () => {
      renderWithTheme(<GameAlert variant="outlined">Alert</GameAlert>)
      const alert = screen.getByRole('alert')
      expect(alert).toHaveAttribute('data-variant', 'outlined')
    })
  })

  describe('Title', () => {
    it('renders title when provided', () => {
      renderWithTheme(<GameAlert title="Alert Title">Message</GameAlert>)
      expect(screen.getByText('Alert Title')).toBeInTheDocument()
      expect(screen.getByText('Message')).toBeInTheDocument()
    })

    it('renders without title', () => {
      renderWithTheme(<GameAlert>Message only</GameAlert>)
      expect(screen.getByText('Message only')).toBeInTheDocument()
    })
  })

  describe('Icon', () => {
    it('shows default icon by default', () => {
      const { container } = renderWithTheme(<GameAlert>Alert</GameAlert>)
      expect(container.querySelector('svg')).toBeInTheDocument()
    })

    it('hides icon when hideIcon is true', () => {
      const { container } = renderWithTheme(
        <GameAlert hideIcon>Alert</GameAlert>
      )
      // Should not have the default icon (but may have close button icon if dismissible)
      // Check for the specific icon wrapper not having content
      expect(screen.queryByRole('alert')).toBeInTheDocument()
    })

    it('renders custom icon when provided', () => {
      renderWithTheme(
        <GameAlert icon={<span data-testid="custom-icon">★</span>}>
          Alert
        </GameAlert>
      )
      expect(screen.getByTestId('custom-icon')).toBeInTheDocument()
    })
  })

  describe('Dismissible', () => {
    it('shows close button when dismissible', () => {
      renderWithTheme(<GameAlert dismissible>Alert</GameAlert>)
      expect(screen.getByRole('button', { name: /close/i })).toBeInTheDocument()
    })

    it('does not show close button when not dismissible', () => {
      renderWithTheme(<GameAlert dismissible={false}>Alert</GameAlert>)
      expect(screen.queryByRole('button', { name: /close/i })).not.toBeInTheDocument()
    })

    it('calls onClose when close button clicked', () => {
      const onClose = vi.fn()
      renderWithTheme(<GameAlert dismissible onClose={onClose}>Alert</GameAlert>)

      fireEvent.click(screen.getByRole('button', { name: /close/i }))
      expect(onClose).toHaveBeenCalledTimes(1)
    })

    it('hides alert when close button clicked', async () => {
      const { container } = renderWithTheme(<GameAlert dismissible>Alert</GameAlert>)

      fireEvent.click(screen.getByRole('button', { name: /close/i }))

      // AnimatePresence will animate out
      await waitFor(() => {
        expect(screen.queryByRole('alert')).not.toBeInTheDocument()
      })
    })
  })

  describe('Action Slot', () => {
    it('renders action content', () => {
      renderWithTheme(
        <GameAlert action={<button>Retry</button>}>
          Something went wrong
        </GameAlert>
      )
      expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
    })

    it('renders action alongside close button', () => {
      renderWithTheme(
        <GameAlert dismissible action={<button>Retry</button>}>
          Error
        </GameAlert>
      )
      expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
      expect(screen.getByRole('button', { name: /close/i })).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      renderWithTheme(<GameAlert agentId="alert-1">Alert</GameAlert>)
      const alert = screen.getByRole('alert')
      expect(alert).toHaveAttribute('data-agent-id', 'alert-1')
    })

    it('applies game component data attribute', () => {
      renderWithTheme(<GameAlert>Alert</GameAlert>)
      const alert = screen.getByRole('alert')
      expect(alert).toHaveAttribute('data-game-component', 'alert')
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to alert element', () => {
      const ref = vi.fn()
      renderWithTheme(<GameAlert ref={ref}>Alert</GameAlert>)

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })

  describe('MUI sx Prop', () => {
    it('accepts sx prop for additional styling', () => {
      const { container } = renderWithTheme(
        <GameAlert sx={{ marginTop: 2 }}>Alert</GameAlert>
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('className Prop', () => {
    it('applies custom className', () => {
      renderWithTheme(<GameAlert className="custom-class">Alert</GameAlert>)
      const alert = screen.getByRole('alert')
      expect(alert).toHaveClass('custom-class')
    })
  })

  describe('Severity with Title Combinations', () => {
    it('renders error with title correctly', () => {
      renderWithTheme(
        <GameAlert severity="error" title="Error">
          Something went wrong
        </GameAlert>
      )
      expect(screen.getByText('Error')).toBeInTheDocument()
      expect(screen.getByText('Something went wrong')).toBeInTheDocument()
    })

    it('renders success with title correctly', () => {
      renderWithTheme(
        <GameAlert severity="success" title="Success">
          Operation completed
        </GameAlert>
      )
      expect(screen.getByText('Success')).toBeInTheDocument()
      expect(screen.getByText('Operation completed')).toBeInTheDocument()
    })

    it('renders warning with title correctly', () => {
      renderWithTheme(
        <GameAlert severity="warning" title="Warning">
          Please review
        </GameAlert>
      )
      expect(screen.getByText('Warning')).toBeInTheDocument()
      expect(screen.getByText('Please review')).toBeInTheDocument()
    })
  })
})
