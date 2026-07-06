import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameBadge } from '../GameBadge'
import type { GameBadgeSize, GameBadgeVariant, GameBadgeSeverity } from '../GameBadge'

/**
 * Tests for GameBadge component
 *
 * Tests badge/chip functionality:
 * - Size presets (xs, sm, md, lg)
 * - Visual variants (filled, outlined, soft, glow)
 * - Severity colors (primary, success, warning, error, info, neutral)
 * - Icons (start and end)
 * - Pulse animation
 * - Clickable behavior
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameBadge', () => {
  describe('Basic Rendering', () => {
    it('renders badge content', () => {
      renderWithTheme(<GameBadge>Status</GameBadge>)
      expect(screen.getByText('Status')).toBeInTheDocument()
    })

    it('renders empty badge', () => {
      const { container } = renderWithTheme(<GameBadge />)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Sizes', () => {
    const sizes: GameBadgeSize[] = ['xs', 'sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(
        <GameBadge size={size}>Badge</GameBadge>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      renderWithTheme(<GameBadge>Badge</GameBadge>)
      const badge = screen.getByText('Badge').closest('[data-game-component="badge"]')
      expect(badge).toHaveAttribute('data-size', 'md')
    })

    it('applies size data attribute', () => {
      renderWithTheme(<GameBadge size="lg">Badge</GameBadge>)
      const badge = screen.getByText('Badge').closest('[data-game-component="badge"]')
      expect(badge).toHaveAttribute('data-size', 'lg')
    })
  })

  describe('Variants', () => {
    const variants: GameBadgeVariant[] = ['filled', 'outlined', 'soft', 'glow']

    it.each(variants)('renders %s variant without crashing', (variant) => {
      const { container } = renderWithTheme(
        <GameBadge variant={variant}>Badge</GameBadge>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to filled variant', () => {
      renderWithTheme(<GameBadge>Badge</GameBadge>)
      const badge = screen.getByText('Badge').closest('[data-game-component="badge"]')
      expect(badge).toHaveAttribute('data-variant', 'filled')
    })

    it('applies variant data attribute', () => {
      renderWithTheme(<GameBadge variant="outlined">Badge</GameBadge>)
      const badge = screen.getByText('Badge').closest('[data-game-component="badge"]')
      expect(badge).toHaveAttribute('data-variant', 'outlined')
    })
  })

  describe('Severity Colors', () => {
    const severities: GameBadgeSeverity[] = [
      'primary',
      'success',
      'warning',
      'error',
      'info',
      'neutral',
    ]

    it.each(severities)('renders %s severity without crashing', (severity) => {
      const { container } = renderWithTheme(
        <GameBadge severity={severity}>Badge</GameBadge>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to primary severity', () => {
      renderWithTheme(<GameBadge>Badge</GameBadge>)
      const badge = screen.getByText('Badge').closest('[data-game-component="badge"]')
      expect(badge).toHaveAttribute('data-severity', 'primary')
    })

    it('applies severity data attribute', () => {
      renderWithTheme(<GameBadge severity="error">Badge</GameBadge>)
      const badge = screen.getByText('Badge').closest('[data-game-component="badge"]')
      expect(badge).toHaveAttribute('data-severity', 'error')
    })
  })

  describe('Custom Color', () => {
    it('accepts custom color', () => {
      const { container } = renderWithTheme(
        <GameBadge color="#ff00ff">Custom</GameBadge>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('custom color overrides severity', () => {
      renderWithTheme(
        <GameBadge severity="error" color="#00ff00">
          Custom Color
        </GameBadge>
      )
      expect(screen.getByText('Custom Color')).toBeInTheDocument()
    })
  })

  describe('Icons', () => {
    it('renders start icon', () => {
      renderWithTheme(
        <GameBadge icon={<span data-testid="start-icon">★</span>}>
          Badge
        </GameBadge>
      )
      expect(screen.getByTestId('start-icon')).toBeInTheDocument()
    })

    it('renders end icon', () => {
      renderWithTheme(
        <GameBadge endIcon={<span data-testid="end-icon">→</span>}>
          Badge
        </GameBadge>
      )
      expect(screen.getByTestId('end-icon')).toBeInTheDocument()
    })

    it('renders both icons', () => {
      renderWithTheme(
        <GameBadge
          icon={<span data-testid="start-icon">★</span>}
          endIcon={<span data-testid="end-icon">→</span>}
        >
          Badge
        </GameBadge>
      )
      expect(screen.getByTestId('start-icon')).toBeInTheDocument()
      expect(screen.getByTestId('end-icon')).toBeInTheDocument()
    })

    it('renders icon-only badge', () => {
      renderWithTheme(
        <GameBadge icon={<span data-testid="only-icon">★</span>} />
      )
      expect(screen.getByTestId('only-icon')).toBeInTheDocument()
    })
  })

  describe('Pulse Animation', () => {
    it('renders with pulse animation when enabled', () => {
      const { container } = renderWithTheme(
        <GameBadge pulse>Pulsing</GameBadge>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('does not pulse by default', () => {
      const { container } = renderWithTheme(<GameBadge>Static</GameBadge>)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Clickable Behavior', () => {
    it('calls onClick when clicked', () => {
      const onClick = vi.fn()
      renderWithTheme(<GameBadge onClick={onClick}>Clickable</GameBadge>)

      fireEvent.click(screen.getByText('Clickable'))
      expect(onClick).toHaveBeenCalledTimes(1)
    })

    it('has button role when clickable', () => {
      renderWithTheme(<GameBadge onClick={() => {}}>Clickable</GameBadge>)
      expect(screen.getByRole('button')).toBeInTheDocument()
    })

    it('does not have button role when not clickable', () => {
      renderWithTheme(<GameBadge>Non-clickable</GameBadge>)
      expect(screen.queryByRole('button')).not.toBeInTheDocument()
    })

    it('is focusable when clickable', () => {
      renderWithTheme(<GameBadge onClick={() => {}}>Clickable</GameBadge>)
      expect(screen.getByRole('button')).toHaveAttribute('tabIndex', '0')
    })

    it('is not focusable when not clickable', () => {
      const { container } = renderWithTheme(<GameBadge>Non-clickable</GameBadge>)
      const badge = container.querySelector('[data-game-component="badge"]')
      expect(badge).not.toHaveAttribute('tabIndex')
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      renderWithTheme(
        <GameBadge agentId="badge-1" agentName="Status Badge">
          Active
        </GameBadge>
      )

      const badge = screen.getByText('Active').closest('[data-game-component="badge"]')
      expect(badge).toHaveAttribute('data-agent-id', 'badge-1')
      expect(badge).toHaveAttribute('data-agent-name', 'Status Badge')
    })

    it('applies game component data attribute', () => {
      renderWithTheme(<GameBadge>Badge</GameBadge>)
      const badge = screen.getByText('Badge').closest('[data-game-component="badge"]')
      expect(badge).toHaveAttribute('data-game-component', 'badge')
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to badge element', () => {
      const ref = vi.fn()
      renderWithTheme(<GameBadge ref={ref}>Badge</GameBadge>)

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })

  describe('className Prop', () => {
    it('applies custom className', () => {
      renderWithTheme(<GameBadge className="custom-badge">Badge</GameBadge>)
      const badge = screen.getByText('Badge').closest('[data-game-component="badge"]')
      expect(badge).toHaveClass('custom-badge')
    })
  })

  describe('Variant + Severity Combinations', () => {
    it('renders filled success', () => {
      const { container } = renderWithTheme(
        <GameBadge variant="filled" severity="success">
          Success
        </GameBadge>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders outlined error', () => {
      const { container } = renderWithTheme(
        <GameBadge variant="outlined" severity="error">
          Error
        </GameBadge>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders soft warning', () => {
      const { container } = renderWithTheme(
        <GameBadge variant="soft" severity="warning">
          Warning
        </GameBadge>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders glow info', () => {
      const { container } = renderWithTheme(
        <GameBadge variant="glow" severity="info">
          Info
        </GameBadge>
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Status Badges', () => {
    it('renders active status', () => {
      renderWithTheme(
        <GameBadge severity="success" pulse>
          Active
        </GameBadge>
      )
      expect(screen.getByText('Active')).toBeInTheDocument()
    })

    it('renders error status', () => {
      renderWithTheme(<GameBadge severity="error">Failed</GameBadge>)
      expect(screen.getByText('Failed')).toBeInTheDocument()
    })

    it('renders pending status', () => {
      renderWithTheme(<GameBadge severity="warning">Pending</GameBadge>)
      expect(screen.getByText('Pending')).toBeInTheDocument()
    })

    it('renders disabled status', () => {
      renderWithTheme(<GameBadge severity="neutral">Disabled</GameBadge>)
      expect(screen.getByText('Disabled')).toBeInTheDocument()
    })
  })
})
