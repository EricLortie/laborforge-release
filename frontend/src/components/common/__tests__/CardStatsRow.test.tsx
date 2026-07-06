import PeopleIcon from '@mui/icons-material/People'
import StarIcon from '@mui/icons-material/Star'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { CardStatsRow, STAT_PRESETS, formatStatValue } from '../CardStatsRow'
import type { StatItem } from '../CardStatsRow'
/**
 * Tests for CardStatsRow component
 *
 * Tests the unified stats display row for card footers.
 * Run with: npm test
 */



const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('CardStatsRow', () => {
  const mockStats: StatItem[] = [
    { icon: <StarIcon data-testid="star-icon" />, value: 42, label: 'Stars' },
    { icon: <PeopleIcon data-testid="people-icon" />, value: '1.2k', label: 'Users' },
  ]

  describe('Rendering', () => {
    it('renders all stats', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} />)
      expect(screen.getByText('42')).toBeInTheDocument()
      expect(screen.getByText('1.2k')).toBeInTheDocument()
    })

    it('renders stat icons', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} />)
      expect(screen.getByTestId('star-icon')).toBeInTheDocument()
      expect(screen.getByTestId('people-icon')).toBeInTheDocument()
    })

    it('renders labels by default (showLabels defaults to true)', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} />)
      expect(screen.getByText('Stars')).toBeInTheDocument()
      expect(screen.getByText('Users')).toBeInTheDocument()
    })

    it('does not render labels when showLabels is false', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} showLabels={false} />)
      expect(screen.queryByText('Stars')).not.toBeInTheDocument()
      expect(screen.queryByText('Users')).not.toBeInTheDocument()
    })

    it('returns null when stats array is empty', () => {
      const { container } = renderWithTheme(<CardStatsRow stats={[]} />)
      expect(container.firstChild).toBeNull()
    })
  })

  describe('hideIfZero behavior', () => {
    it('hides stats with zero value when hideIfZero is true', () => {
      const statsWithZero: StatItem[] = [
        { icon: <StarIcon />, value: 0, label: 'Stars', hideIfZero: true },
        { icon: <PeopleIcon />, value: 5, label: 'Users' },
      ]
      renderWithTheme(<CardStatsRow stats={statsWithZero} />)
      expect(screen.queryByText('Stars')).not.toBeInTheDocument()
      expect(screen.getByText('Users')).toBeInTheDocument()
    })

    it('shows stats with zero value when hideIfZero is false', () => {
      const statsWithZero: StatItem[] = [
        { icon: <StarIcon />, value: 0, label: 'Stars', hideIfZero: false },
      ]
      renderWithTheme(<CardStatsRow stats={statsWithZero} />)
      expect(screen.getByText('Stars')).toBeInTheDocument()
      expect(screen.getByText('0')).toBeInTheDocument()
    })

    it('shows stats with zero value by default (hideIfZero undefined)', () => {
      const statsWithZero: StatItem[] = [
        { icon: <StarIcon />, value: 0, label: 'Stars' },
      ]
      renderWithTheme(<CardStatsRow stats={statsWithZero} />)
      expect(screen.getByText('Stars')).toBeInTheDocument()
    })

    it('returns null when all stats are hidden by hideIfZero', () => {
      const statsAllZero: StatItem[] = [
        { icon: <StarIcon />, value: 0, label: 'Stars', hideIfZero: true },
        { icon: <PeopleIcon />, value: 0, label: 'Users', hideIfZero: true },
      ]
      const { container } = renderWithTheme(<CardStatsRow stats={statsAllZero} />)
      expect(container.firstChild).toBeNull()
    })
  })

  describe('Variants', () => {
    it('renders with flex-start variant', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} variant="flex-start" />)
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('renders with space-around variant', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} variant="space-around" />)
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('renders with space-between variant', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} variant="space-between" />)
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('renders with center variant', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} variant="center" />)
      expect(screen.getByRole('group')).toBeInTheDocument()
    })
  })

  describe('Border and padding options', () => {
    it('renders with border top by default', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} />)
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('renders without border top when borderTop is false', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} borderTop={false} />)
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('accepts custom padding', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} padding={2} />)
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('accepts custom gap', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} gap={4} />)
      expect(screen.getByRole('group')).toBeInTheDocument()
    })
  })

  describe('Custom styling', () => {
    it('accepts sx prop', () => {
      renderWithTheme(
        <CardStatsRow stats={mockStats} sx={{ backgroundColor: 'red' }} />
      )
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('renders stats with custom color', () => {
      const statsWithColor: StatItem[] = [
        { icon: <StarIcon />, value: 42, color: 'var(--game-success)' },
      ]
      renderWithTheme(<CardStatsRow stats={statsWithColor} />)
      expect(screen.getByText('42')).toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('has proper role', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} />)
      expect(screen.getByRole('group')).toBeInTheDocument()
    })

    it('has accessible aria-label', () => {
      renderWithTheme(<CardStatsRow stats={mockStats} />)
      expect(screen.getByRole('group')).toHaveAttribute('aria-label', 'Statistics')
    })
  })
})

describe('formatStatValue', () => {
  describe('Number formatting', () => {
    it('returns small numbers formatted with locale', () => {
      expect(formatStatValue(0)).toBe('0')
      expect(formatStatValue(1)).toBe('1')
      expect(formatStatValue(999)).toBe('999')
    })

    it('formats thousands with k suffix and decimal', () => {
      expect(formatStatValue(1000)).toBe('1.0k')
      expect(formatStatValue(1500)).toBe('1.5k')
      expect(formatStatValue(9999)).toBe('10.0k')
    })

    it('formats millions with M suffix and decimal', () => {
      expect(formatStatValue(1000000)).toBe('1.0M')
      expect(formatStatValue(1500000)).toBe('1.5M')
    })

    it('handles various thousand values', () => {
      expect(formatStatValue(2500)).toBe('2.5k')
      expect(formatStatValue(10000)).toBe('10.0k')
      expect(formatStatValue(100000)).toBe('100.0k')
    })
  })

  describe('Edge cases', () => {
    it('handles zero', () => {
      expect(formatStatValue(0)).toBe('0')
    })

    it('handles decimal numbers under 1000', () => {
      // toLocaleString will format these
      expect(formatStatValue(1.5)).toBe('1.5')
    })
  })
})

describe('STAT_PRESETS', () => {
  it('has common stat preset functions', () => {
    expect(STAT_PRESETS).toHaveProperty('executions')
    expect(STAT_PRESETS).toHaveProperty('forks')
    expect(STAT_PRESETS).toHaveProperty('views')
    expect(STAT_PRESETS).toHaveProperty('chats')
    expect(STAT_PRESETS).toHaveProperty('tools')
  })

  it('each preset is a function', () => {
    Object.values(STAT_PRESETS).forEach((preset) => {
      expect(typeof preset).toBe('function')
    })
  })

  it('preset functions return stat items', () => {
    const icon = <StarIcon />
    const executionStat = STAT_PRESETS.executions(100, icon)

    expect(executionStat).toHaveProperty('icon')
    expect(executionStat).toHaveProperty('value')
    expect(executionStat).toHaveProperty('label')
    expect(executionStat.value).toBe(100)
  })

  it('presets can be used with CardStatsRow', () => {
    const icon = <StarIcon />
    const stats: StatItem[] = [
      STAT_PRESETS.executions(100, icon),
      STAT_PRESETS.tools(5, icon),
    ]
    renderWithTheme(<CardStatsRow stats={stats} />)
    expect(screen.getByText('100')).toBeInTheDocument()
    expect(screen.getByText('5')).toBeInTheDocument()
  })
})
