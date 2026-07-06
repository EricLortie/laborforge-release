import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { HealthMetricCard, scoreToSeverity } from '../HealthMetricCard'

/**
 * Tests for HealthMetricCard (Phase 6.6).
 *
 * Covers:
 * - scoreToSeverity threshold rules
 * - Severity derivation drives the data-severity attribute
 * - Null score renders as unknown / "—"
 * - Sparkline appears only when >= 2 samples are provided
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('scoreToSeverity', () => {
  it('maps high scores to healthy', () => {
    expect(scoreToSeverity(100)).toBe('healthy')
    expect(scoreToSeverity(90)).toBe('healthy')
  })

  it('maps mid scores to degraded', () => {
    expect(scoreToSeverity(89)).toBe('degraded')
    expect(scoreToSeverity(70)).toBe('degraded')
  })

  it('maps low scores to blocked', () => {
    expect(scoreToSeverity(69)).toBe('blocked')
    expect(scoreToSeverity(0)).toBe('blocked')
  })

  it('maps null / undefined / NaN to unknown', () => {
    expect(scoreToSeverity(null)).toBe('unknown')
    expect(scoreToSeverity(undefined)).toBe('unknown')
    expect(scoreToSeverity(NaN)).toBe('unknown')
  })
})

describe('HealthMetricCard', () => {
  describe('Severity derivation', () => {
    it('applies data-severity for a healthy score', () => {
      const { container } = renderWithTheme(
        <HealthMetricCard label="Platform Health" score={95} />,
      )
      const wrapper = container.querySelector('[data-game-component="health-metric-card"]')
      expect(wrapper).toHaveAttribute('data-severity', 'healthy')
    })

    it('applies data-severity for a degraded score', () => {
      const { container } = renderWithTheme(
        <HealthMetricCard label="Platform Health" score={80} />,
      )
      const wrapper = container.querySelector('[data-game-component="health-metric-card"]')
      expect(wrapper).toHaveAttribute('data-severity', 'degraded')
    })

    it('applies data-severity for a blocked score', () => {
      const { container } = renderWithTheme(
        <HealthMetricCard label="Platform Health" score={20} />,
      )
      const wrapper = container.querySelector('[data-game-component="health-metric-card"]')
      expect(wrapper).toHaveAttribute('data-severity', 'blocked')
    })

    it('allows explicit severity override (disabled)', () => {
      const { container } = renderWithTheme(
        <HealthMetricCard label="Platform Health" score={95} severity="disabled" />,
      )
      const wrapper = container.querySelector('[data-game-component="health-metric-card"]')
      expect(wrapper).toHaveAttribute('data-severity', 'disabled')
    })
  })

  describe('Null score', () => {
    it('renders unknown severity and an em-dash for null', () => {
      const { container } = renderWithTheme(
        <HealthMetricCard label="Platform Health" score={null} />,
      )
      const wrapper = container.querySelector('[data-game-component="health-metric-card"]')
      expect(wrapper).toHaveAttribute('data-severity', 'unknown')
      expect(screen.getByText('—')).toBeInTheDocument()
    })
  })

  describe('Sparkline', () => {
    it('does NOT render a sparkline when fewer than 2 samples', () => {
      const { container } = renderWithTheme(
        <HealthMetricCard label="Platform Health" score={95} sparkline={[95]} />,
      )
      expect(container.querySelector('svg')).toBeNull()
    })

    it('renders a sparkline svg when 2+ samples are provided', () => {
      const { container } = renderWithTheme(
        <HealthMetricCard
          label="Platform Health"
          score={95}
          sparkline={[80, 85, 90, 95]}
        />,
      )
      expect(container.querySelector('svg')).toBeInTheDocument()
    })
  })
})
