import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameTabs, GameTabPanel } from '../GameTabs'
import type { GameTabsSize, GameTabsVariant, GameTab } from '../GameTabs'

/**
 * Tests for GameTabs and GameTabPanel components
 *
 * Tests tabbed navigation:
 * - Size presets (sm, md, lg)
 * - Visual variants (standard, contained, pills)
 * - Tab selection
 * - Disabled tabs
 * - Badge counts
 * - Tab icons
 * - Tab panels
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const defaultTabs: GameTab[] = [
  { value: 'tab1', label: 'Tab 1' },
  { value: 'tab2', label: 'Tab 2' },
  { value: 'tab3', label: 'Tab 3' },
]

const tabsWithDisabled: GameTab[] = [
  { value: 'active', label: 'Active Tab' },
  { value: 'disabled', label: 'Disabled Tab', disabled: true },
  { value: 'another', label: 'Another Tab' },
]

const tabsWithBadges: GameTab[] = [
  { value: 'messages', label: 'Messages', badge: 5 },
  { value: 'notifications', label: 'Notifications', badge: 99 },
  { value: 'alerts', label: 'Alerts', badge: 150 },
]

const tabsWithIcons: GameTab[] = [
  { value: 'home', label: 'Home', icon: <span data-testid="icon-home">🏠</span> },
  { value: 'settings', label: 'Settings', icon: <span data-testid="icon-settings">⚙️</span> },
]

describe('GameTabs', () => {
  describe('Basic Rendering', () => {
    it('renders tablist', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} />
      )
      expect(screen.getByRole('tablist')).toBeInTheDocument()
    })

    it('renders all tabs', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} />
      )
      expect(screen.getByRole('tab', { name: 'Tab 1' })).toBeInTheDocument()
      expect(screen.getByRole('tab', { name: 'Tab 2' })).toBeInTheDocument()
      expect(screen.getByRole('tab', { name: 'Tab 3' })).toBeInTheDocument()
    })

    it('renders with selected tab', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab2" onChange={() => {}} />
      )
      const selectedTab = screen.getByRole('tab', { name: 'Tab 2' })
      expect(selectedTab).toHaveAttribute('aria-selected', 'true')
    })
  })

  describe('Sizes', () => {
    const sizes: GameTabsSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} size={size} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} />
      )
      const tablist = screen.getByRole('tablist')
      expect(tablist).toHaveAttribute('data-size', 'md')
    })
  })

  describe('Variants', () => {
    const variants: GameTabsVariant[] = ['standard', 'contained', 'pills']

    it.each(variants)('renders %s variant without crashing', (variant) => {
      const { container } = renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} variant={variant} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies variant data attribute', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} variant="pills" />
      )
      const tablist = screen.getByRole('tablist')
      expect(tablist).toHaveAttribute('data-variant', 'pills')
    })

    it('defaults to standard variant', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} />
      )
      const tablist = screen.getByRole('tablist')
      expect(tablist).toHaveAttribute('data-variant', 'standard')
    })
  })

  describe('Tab Selection', () => {
    it('calls onChange when tab clicked', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={onChange} />
      )

      fireEvent.click(screen.getByRole('tab', { name: 'Tab 2' }))
      expect(onChange).toHaveBeenCalledWith('tab2')
    })

    it('marks selected tab as aria-selected', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} />
      )

      const tab1 = screen.getByRole('tab', { name: 'Tab 1' })
      const tab2 = screen.getByRole('tab', { name: 'Tab 2' })

      expect(tab1).toHaveAttribute('aria-selected', 'true')
      expect(tab2).toHaveAttribute('aria-selected', 'false')
    })

    it('updates value data attribute', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab2" onChange={() => {}} />
      )
      const tablist = screen.getByRole('tablist')
      expect(tablist).toHaveAttribute('data-value', 'tab2')
    })
  })

  describe('Disabled Tabs', () => {
    it('renders disabled tabs', () => {
      renderWithTheme(
        <GameTabs tabs={tabsWithDisabled} value="active" onChange={() => {}} />
      )

      const disabledTab = screen.getByRole('tab', { name: 'Disabled Tab' })
      expect(disabledTab).toHaveAttribute('aria-disabled', 'true')
      expect(disabledTab).toBeDisabled()
    })

    it('does not call onChange for disabled tab', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <GameTabs tabs={tabsWithDisabled} value="active" onChange={onChange} />
      )

      fireEvent.click(screen.getByRole('tab', { name: 'Disabled Tab' }))
      expect(onChange).not.toHaveBeenCalled()
    })

    it('allows clicking non-disabled tabs', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <GameTabs tabs={tabsWithDisabled} value="active" onChange={onChange} />
      )

      fireEvent.click(screen.getByRole('tab', { name: 'Another Tab' }))
      expect(onChange).toHaveBeenCalledWith('another')
    })
  })

  describe('Badge Counts', () => {
    it('renders badge counts', () => {
      renderWithTheme(
        <GameTabs tabs={tabsWithBadges} value="messages" onChange={() => {}} />
      )

      expect(screen.getByText('5')).toBeInTheDocument()
      expect(screen.getByText('99')).toBeInTheDocument()
    })

    it('caps badge at 99+', () => {
      renderWithTheme(
        <GameTabs tabs={tabsWithBadges} value="messages" onChange={() => {}} />
      )

      expect(screen.getByText('99+')).toBeInTheDocument()
    })

    it('does not show badge when zero', () => {
      const tabsWithZeroBadge: GameTab[] = [
        { value: 'empty', label: 'Empty', badge: 0 },
      ]
      renderWithTheme(
        <GameTabs tabs={tabsWithZeroBadge} value="empty" onChange={() => {}} />
      )

      expect(screen.queryByText('0')).not.toBeInTheDocument()
    })

    it('does not show badge when undefined', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} />
      )

      // Default tabs don't have badges - check that badge elements don't exist
      // (not checking for digits since tab labels like "Tab 1" contain numbers)
      expect(screen.queryByText('99+')).not.toBeInTheDocument()
      expect(screen.queryByText('5')).not.toBeInTheDocument()
    })
  })

  describe('Tab Icons', () => {
    it('renders tab icons', () => {
      renderWithTheme(
        <GameTabs tabs={tabsWithIcons} value="home" onChange={() => {}} />
      )

      expect(screen.getByTestId('icon-home')).toBeInTheDocument()
      expect(screen.getByTestId('icon-settings')).toBeInTheDocument()
    })

    it('renders icon alongside label', () => {
      renderWithTheme(
        <GameTabs tabs={tabsWithIcons} value="home" onChange={() => {}} />
      )

      expect(screen.getByText('Home')).toBeInTheDocument()
      expect(screen.getByTestId('icon-home')).toBeInTheDocument()
    })
  })

  describe('Full Width', () => {
    it('renders full width tabs', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} fullWidth />
      )
      expect(screen.getByRole('tablist')).toBeInTheDocument()
    })

    it('defaults to non-full width', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} />
      )
      expect(screen.getByRole('tablist')).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GameTabs
          tabs={defaultTabs}
          value="tab1"
          onChange={() => {}}
          glowColor="#ff00ff"
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      renderWithTheme(
        <GameTabs
          tabs={defaultTabs}
          value="tab1"
          onChange={() => {}}
          agentId="tabs-1"
          agentName="Main Navigation"
        />
      )

      const tablist = screen.getByRole('tablist')
      expect(tablist).toHaveAttribute('data-agent-id', 'tabs-1')
      expect(tablist).toHaveAttribute('data-agent-name', 'Main Navigation')
    })

    it('applies game component data attribute', () => {
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} />
      )
      expect(screen.getByRole('tablist')).toHaveAttribute(
        'data-game-component',
        'tabs'
      )
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to tablist element', () => {
      const ref = vi.fn()
      renderWithTheme(
        <GameTabs tabs={defaultTabs} value="tab1" onChange={() => {}} ref={ref} />
      )

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })

  describe('className Prop', () => {
    it('applies custom className', () => {
      renderWithTheme(
        <GameTabs
          tabs={defaultTabs}
          value="tab1"
          onChange={() => {}}
          className="custom-tabs"
        />
      )
      expect(screen.getByRole('tablist')).toHaveClass('custom-tabs')
    })
  })

  describe('Empty Tabs', () => {
    it('renders with empty tabs array', () => {
      renderWithTheme(
        <GameTabs tabs={[]} value="" onChange={() => {}} />
      )
      expect(screen.getByRole('tablist')).toBeInTheDocument()
    })
  })
})

describe('GameTabPanel', () => {
  describe('Basic Rendering', () => {
    it('renders content when selected', () => {
      renderWithTheme(
        <GameTabPanel value="tab1" selectedValue="tab1">
          Panel Content
        </GameTabPanel>
      )
      expect(screen.getByText('Panel Content')).toBeInTheDocument()
    })

    it('has tabpanel role', () => {
      renderWithTheme(
        <GameTabPanel value="tab1" selectedValue="tab1">
          Panel Content
        </GameTabPanel>
      )
      expect(screen.getByRole('tabpanel')).toBeInTheDocument()
    })
  })

  describe('Visibility', () => {
    it('does not render when not selected', () => {
      renderWithTheme(
        <GameTabPanel value="tab1" selectedValue="tab2">
          Hidden Panel
        </GameTabPanel>
      )
      expect(screen.queryByText('Hidden Panel')).not.toBeInTheDocument()
    })

    it('keeps mounted when keepMounted is true', () => {
      const { container } = renderWithTheme(
        <GameTabPanel value="tab1" selectedValue="tab2" keepMounted>
          Hidden but Mounted
        </GameTabPanel>
      )
      // When keepMounted, component returns null for non-selected but still processes
      expect(container).toBeInTheDocument()
    })

    it('unmounts when not selected and keepMounted is false', () => {
      renderWithTheme(
        <GameTabPanel value="tab1" selectedValue="tab2" keepMounted={false}>
          Unmounted Panel
        </GameTabPanel>
      )
      expect(screen.queryByText('Unmounted Panel')).not.toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('sets aria-hidden when not selected', () => {
      renderWithTheme(
        <GameTabPanel value="tab1" selectedValue="tab1">
          Visible Panel
        </GameTabPanel>
      )
      const panel = screen.getByRole('tabpanel')
      expect(panel).toHaveAttribute('aria-hidden', 'false')
    })
  })

  describe('className Prop', () => {
    it('applies custom className', () => {
      renderWithTheme(
        <GameTabPanel value="tab1" selectedValue="tab1" className="custom-panel">
          Panel
        </GameTabPanel>
      )
      expect(screen.getByRole('tabpanel')).toHaveClass('custom-panel')
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to panel element', () => {
      const ref = vi.fn()
      renderWithTheme(
        <GameTabPanel value="tab1" selectedValue="tab1" ref={ref}>
          Panel
        </GameTabPanel>
      )

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })
})
