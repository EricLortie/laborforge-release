import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameMetricCard } from '../GameMetricCard'
import type { GameMetricSize, GameMetricTrend } from '../GameMetricCard'

/**
 * Tests for GameMetricCard component
 *
 * Tests metric card functionality:
 * - Size presets (sm, md, lg)
 * - Trend indicators (up, down, flat, none)
 * - Value formatting (currency, percentage, K/M suffixes)
 * - Icon display
 * - Clickable behavior
 * - Tooltip
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameMetricCard', () => {
  describe('Basic Rendering', () => {
    it('renders value and label', () => {
      renderWithTheme(<GameMetricCard value={100} label="Total Users" animated={false} />)
      expect(screen.getByText('100')).toBeInTheDocument()
      expect(screen.getByText('Total Users')).toBeInTheDocument()
    })

    it('renders string value', () => {
      renderWithTheme(<GameMetricCard value="N/A" label="Status" />)
      expect(screen.getByText('N/A')).toBeInTheDocument()
    })
  })

  describe('Sizes', () => {
    const sizes: GameMetricSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" size={size} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" />
      )
      const card = container.querySelector('[data-size="md"]')
      expect(card).toBeInTheDocument()
    })

    it('applies size data attribute', () => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" size="lg" />
      )
      const card = container.querySelector('[data-size="lg"]')
      expect(card).toBeInTheDocument()
    })
  })

  describe('Trend Indicators', () => {
    const trends: GameMetricTrend[] = ['up', 'down', 'flat', 'none']

    it.each(trends)('renders %s trend without crashing', (trend) => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" trend={trend} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('shows trend value when provided', () => {
      renderWithTheme(
        <GameMetricCard
          value={100}
          label="Metric"
          trend="up"
          trendValue="+12%"
        />
      )
      expect(screen.getByText('+12%')).toBeInTheDocument()
    })

    it('does not show trend badge for none trend', () => {
      renderWithTheme(
        <GameMetricCard
          value={100}
          label="Metric"
          trend="none"
          trendValue="+12%"
        />
      )
      expect(screen.queryByText('+12%')).not.toBeInTheDocument()
    })

    it('shows trend badge without trendValue', () => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" trend="up" />
      )
      // Badge should not appear without trendValue
      expect(container.querySelector('[data-trend="up"]')).toBeInTheDocument()
    })

    it('applies trend data attribute', () => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" trend="down" />
      )
      const card = container.querySelector('[data-trend="down"]')
      expect(card).toBeInTheDocument()
    })
  })

  describe('Value Formatting', () => {
    it('formats currency values', () => {
      renderWithTheme(
        <GameMetricCard value={1500} label="Revenue" currency animated={false} />
      )
      expect(screen.getByText('$1,500')).toBeInTheDocument()
    })

    it('formats percentage values', () => {
      renderWithTheme(
        <GameMetricCard value={85.5} label="Rate" percentage animated={false} />
      )
      expect(screen.getByText('85.5%')).toBeInTheDocument()
    })

    it('adds suffix to values', () => {
      renderWithTheme(
        <GameMetricCard value={150} label="Latency" suffix="ms" animated={false} />
      )
      expect(screen.getByText('150ms')).toBeInTheDocument()
    })

    it('adds prefix to values', () => {
      renderWithTheme(
        <GameMetricCard value={42} label="Order" prefix="#" animated={false} />
      )
      expect(screen.getByText('#42')).toBeInTheDocument()
    })

    it('formats thousands as K', () => {
      renderWithTheme(
        <GameMetricCard value={5000} label="Users" animated={false} />
      )
      expect(screen.getByText('5.0K')).toBeInTheDocument()
    })

    it('formats millions as M', () => {
      renderWithTheme(
        <GameMetricCard value={2500000} label="Events" animated={false} />
      )
      expect(screen.getByText('2.5M')).toBeInTheDocument()
    })
  })

  describe('Icon', () => {
    it('renders icon when provided', () => {
      renderWithTheme(
        <GameMetricCard
          value={100}
          label="Metric"
          icon={<span data-testid="metric-icon">📊</span>}
        />
      )
      expect(screen.getByTestId('metric-icon')).toBeInTheDocument()
    })

    it('renders without icon', () => {
      renderWithTheme(<GameMetricCard value={100} label="Metric" animated={false} />)
      expect(screen.getByText('100')).toBeInTheDocument()
    })
  })

  describe('Clickable Behavior', () => {
    it('calls onClick when clicked', () => {
      const onClick = vi.fn()
      renderWithTheme(
        <GameMetricCard value={100} label="Metric" onClick={onClick} animated={false} />
      )

      fireEvent.click(screen.getByText('100'))
      expect(onClick).toHaveBeenCalledTimes(1)
    })

    it('has button role when clickable', () => {
      renderWithTheme(
        <GameMetricCard value={100} label="Metric" onClick={() => {}} />
      )
      expect(screen.getByRole('button')).toBeInTheDocument()
    })

    it('does not have button role when not clickable', () => {
      renderWithTheme(<GameMetricCard value={100} label="Metric" />)
      expect(screen.queryByRole('button')).not.toBeInTheDocument()
    })

    it('is focusable when clickable', () => {
      renderWithTheme(
        <GameMetricCard value={100} label="Metric" onClick={() => {}} />
      )
      expect(screen.getByRole('button')).toHaveAttribute('tabIndex', '0')
    })
  })

  describe('Tooltip', () => {
    it('renders with tooltip', () => {
      renderWithTheme(
        <GameMetricCard
          value={100}
          label="Metric"
          tooltip="More information about this metric"
          animated={false}
        />
      )
      expect(screen.getByText('100')).toBeInTheDocument()
    })
  })

  describe('Animation', () => {
    it('can disable animation', () => {
      renderWithTheme(
        <GameMetricCard value={500} label="Metric" animated={false} />
      )
      expect(screen.getByText('500')).toBeInTheDocument()
    })

    it('accepts custom animation duration', () => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" animationDuration={1000} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" glowColor="#ff00ff" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      const { container } = renderWithTheme(
        <GameMetricCard
          value={100}
          label="Metric"
          agentId="metric-1"
          agentName="User Count"
        />
      )

      const card = container.querySelector('[data-game-component="metric-card"]')
      expect(card).toHaveAttribute('data-agent-id', 'metric-1')
      expect(card).toHaveAttribute('data-agent-name', 'User Count')
    })

    it('applies game component data attribute', () => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" />
      )
      const card = container.querySelector('[data-game-component="metric-card"]')
      expect(card).toBeInTheDocument()
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to card element', () => {
      const ref = vi.fn()
      renderWithTheme(<GameMetricCard value={100} label="Metric" ref={ref} />)

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })

  describe('className Prop', () => {
    it('applies custom className', () => {
      const { container } = renderWithTheme(
        <GameMetricCard value={100} label="Metric" className="custom-metric" />
      )
      const card = container.querySelector('.custom-metric')
      expect(card).toBeInTheDocument()
    })
  })

  describe('Edge Cases', () => {
    it('handles zero value', () => {
      renderWithTheme(
        <GameMetricCard value={0} label="Count" animated={false} />
      )
      expect(screen.getByText('0')).toBeInTheDocument()
    })

    it('handles negative value', () => {
      renderWithTheme(
        <GameMetricCard value={-50} label="Change" animated={false} />
      )
      expect(screen.getByText('-50')).toBeInTheDocument()
    })

    it('handles decimal value', () => {
      renderWithTheme(
        <GameMetricCard value={3.14} label="Pi" animated={false} />
      )
      expect(screen.getByText('3.14')).toBeInTheDocument()
    })

    it('handles empty string value', () => {
      renderWithTheme(<GameMetricCard value="" label="Status" />)
      expect(screen.getByText('Status')).toBeInTheDocument()
    })
  })
})
