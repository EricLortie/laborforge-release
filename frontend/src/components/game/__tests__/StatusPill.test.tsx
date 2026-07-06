import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { StatusPill } from '../StatusPill'
import type { StatusPillSeverity, StatusPillSize, StatusPillVariant } from '../StatusPill'

/**
 * Tests for StatusPill — canonical lifecycle severity primitive (Phase 6.6).
 *
 * Coverage:
 * - All 5 severities (matches modules/lifecycle/states.py LifecycleState)
 * - All 4 sizes (mirrors GameBadge)
 * - All 4 variants
 * - Default label / tooltip per severity
 * - Custom label / tooltip overrides
 * - Clickable behavior
 * - Pulse animation flag
 * - Agent accessibility data attributes
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('StatusPill', () => {
  const severities: StatusPillSeverity[] = [
    'healthy',
    'degraded',
    'blocked',
    'disabled',
    'unknown',
  ]
  const sizes: StatusPillSize[] = ['xs', 'sm', 'md', 'lg']
  const variants: StatusPillVariant[] = ['filled', 'outlined', 'soft', 'glow']

  describe('Basic Rendering', () => {
    it('renders the default label for each severity', () => {
      const expected: Record<StatusPillSeverity, string> = {
        healthy: 'Healthy',
        degraded: 'Degraded',
        blocked: 'Blocked',
        disabled: 'Disabled',
        unknown: 'Unknown',
      }
      severities.forEach((sev) => {
        const { unmount } = renderWithTheme(<StatusPill severity={sev} />)
        expect(screen.getByText(expected[sev])).toBeInTheDocument()
        unmount()
      })
    })

    it('renders a custom label override', () => {
      renderWithTheme(<StatusPill severity="degraded" label="Provider degraded" />)
      expect(screen.getByText('Provider degraded')).toBeInTheDocument()
    })
  })

  describe('Severities', () => {
    it.each(severities)('applies data-severity attribute for %s', (sev) => {
      const { container } = renderWithTheme(<StatusPill severity={sev} />)
      const pill = container.querySelector('[data-game-component="status-pill"]')
      expect(pill).toHaveAttribute('data-severity', sev)
    })

    it.each(severities)('renders %s without crashing', (sev) => {
      const { container } = renderWithTheme(<StatusPill severity={sev} />)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Sizes', () => {
    it.each(sizes)('renders %s size with correct data attribute', (size) => {
      const { container } = renderWithTheme(<StatusPill severity="healthy" size={size} />)
      const pill = container.querySelector('[data-game-component="status-pill"]')
      expect(pill).toHaveAttribute('data-size', size)
    })

    it('defaults to md size', () => {
      const { container } = renderWithTheme(<StatusPill severity="healthy" />)
      const pill = container.querySelector('[data-game-component="status-pill"]')
      expect(pill).toHaveAttribute('data-size', 'md')
    })
  })

  describe('Variants', () => {
    it.each(variants)('renders %s variant with correct data attribute', (variant) => {
      const { container } = renderWithTheme(
        <StatusPill severity="healthy" variant={variant} />,
      )
      const pill = container.querySelector('[data-game-component="status-pill"]')
      expect(pill).toHaveAttribute('data-variant', variant)
    })

    it('defaults to soft variant', () => {
      const { container } = renderWithTheme(<StatusPill severity="healthy" />)
      const pill = container.querySelector('[data-game-component="status-pill"]')
      expect(pill).toHaveAttribute('data-variant', 'soft')
    })
  })

  describe('Accessibility', () => {
    it('exposes a status role by default', () => {
      renderWithTheme(<StatusPill severity="healthy" />)
      expect(screen.getByRole('status')).toBeInTheDocument()
    })

    it('uses a button role when clickable', () => {
      renderWithTheme(<StatusPill severity="degraded" onClick={() => {}} />)
      expect(screen.getByRole('button')).toBeInTheDocument()
    })

    it('aria-label includes default label and tooltip text', () => {
      renderWithTheme(<StatusPill severity="blocked" />)
      const pill = screen.getByRole('status')
      expect(pill.getAttribute('aria-label')).toContain('Blocked')
      expect(pill.getAttribute('aria-label')).toContain('operator action required')
    })
  })

  describe('Clickable Behavior', () => {
    it('calls onClick when clicked', () => {
      const onClick = vi.fn()
      renderWithTheme(<StatusPill severity="degraded" onClick={onClick} />)
      fireEvent.click(screen.getByText('Degraded'))
      expect(onClick).toHaveBeenCalledTimes(1)
    })

    it('has tabIndex 0 when clickable', () => {
      renderWithTheme(<StatusPill severity="degraded" onClick={() => {}} />)
      expect(screen.getByRole('button')).toHaveAttribute('tabIndex', '0')
    })

    it('does not have tabIndex when not clickable', () => {
      const { container } = renderWithTheme(<StatusPill severity="healthy" />)
      const pill = container.querySelector('[data-game-component="status-pill"]')
      expect(pill).not.toHaveAttribute('tabIndex')
    })
  })

  describe('Icon handling', () => {
    it('hides the icon when hideIcon is true', () => {
      const { container } = renderWithTheme(
        <StatusPill severity="healthy" hideIcon />,
      )
      // No SVG icon child
      expect(container.querySelector('svg')).toBeNull()
    })

    it('renders a custom icon when provided', () => {
      renderWithTheme(
        <StatusPill severity="healthy" icon={<span data-testid="custom-icon">!</span>} />,
      )
      expect(screen.getByTestId('custom-icon')).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      const { container } = renderWithTheme(
        <StatusPill severity="degraded" agentId="agent-1" agentName="Provider Status" />,
      )
      const pill = container.querySelector('[data-game-component="status-pill"]')
      expect(pill).toHaveAttribute('data-agent-id', 'agent-1')
      expect(pill).toHaveAttribute('data-agent-name', 'Provider Status')
    })
  })
})
