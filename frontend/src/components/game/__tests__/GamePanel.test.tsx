import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GamePanel } from '../GamePanel'
import type { GamePanelVariant, GamePanelTab } from '../GamePanel'

/**
 * Tests for GamePanel component
 *
 * Tests panel container functionality:
 * - Visual variants (default, elevated, sunken, bordered)
 * - Header with title, subtitle, icon, actions
 * - Collapsible behavior
 * - Tabs
 * - Loading state
 * - Footer
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const defaultTabs: GamePanelTab[] = [
  { id: 'tab1', label: 'Tab 1' },
  { id: 'tab2', label: 'Tab 2' },
  { id: 'tab3', label: 'Tab 3' },
]

const tabsWithDisabled: GamePanelTab[] = [
  { id: 'active', label: 'Active' },
  { id: 'disabled', label: 'Disabled', disabled: true },
]

describe('GamePanel', () => {
  describe('Basic Rendering', () => {
    it('renders children content', () => {
      renderWithTheme(<GamePanel>Panel Content</GamePanel>)
      expect(screen.getByText('Panel Content')).toBeInTheDocument()
    })

    it('has region role', () => {
      renderWithTheme(<GamePanel title="Test Panel">Content</GamePanel>)
      expect(screen.getByRole('region')).toBeInTheDocument()
    })

    it('uses title as aria-label', () => {
      renderWithTheme(<GamePanel title="Settings">Content</GamePanel>)
      expect(screen.getByRole('region')).toHaveAttribute('aria-label', 'Settings')
    })
  })

  describe('Variants', () => {
    const variants: GamePanelVariant[] = ['default', 'elevated', 'sunken', 'bordered']

    it.each(variants)('renders %s variant without crashing', (variant) => {
      const { container } = renderWithTheme(
        <GamePanel variant={variant}>Content</GamePanel>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies variant data attribute', () => {
      const { container } = renderWithTheme(
        <GamePanel variant="elevated">Content</GamePanel>
      )
      const panel = container.querySelector('[data-variant="elevated"]')
      expect(panel).toBeInTheDocument()
    })

    it('defaults to default variant', () => {
      const { container } = renderWithTheme(<GamePanel>Content</GamePanel>)
      const panel = container.querySelector('[data-variant="default"]')
      expect(panel).toBeInTheDocument()
    })
  })

  describe('Header', () => {
    it('renders title when provided', () => {
      renderWithTheme(<GamePanel title="Panel Title">Content</GamePanel>)
      expect(screen.getByText('Panel Title')).toBeInTheDocument()
    })

    it('renders subtitle when provided', () => {
      renderWithTheme(
        <GamePanel title="Title" subtitle="Subtitle text">
          Content
        </GamePanel>
      )
      expect(screen.getByText('Subtitle text')).toBeInTheDocument()
    })

    it('renders icon when provided', () => {
      renderWithTheme(
        <GamePanel title="Panel" icon={<span data-testid="panel-icon">📋</span>}>
          Content
        </GamePanel>
      )
      expect(screen.getByTestId('panel-icon')).toBeInTheDocument()
    })

    it('renders actions when provided', () => {
      renderWithTheme(
        <GamePanel title="Panel" actions={<button>Action</button>}>
          Content
        </GamePanel>
      )
      expect(screen.getByRole('button', { name: 'Action' })).toBeInTheDocument()
    })

    it('hides header when showHeader is false', () => {
      renderWithTheme(
        <GamePanel title="Hidden Title" showHeader={false}>
          Content
        </GamePanel>
      )
      expect(screen.queryByText('Hidden Title')).not.toBeInTheDocument()
    })
  })

  describe('Collapsible Behavior', () => {
    it('shows collapse button when collapsible', () => {
      renderWithTheme(
        <GamePanel title="Collapsible Panel" collapsible>
          Content
        </GamePanel>
      )
      expect(screen.getByRole('button')).toBeInTheDocument()
    })

    it('collapses content when collapse button clicked', () => {
      renderWithTheme(
        <GamePanel title="Panel" collapsible>
          <span>Content to hide</span>
        </GamePanel>
      )

      // Content should be visible initially
      expect(screen.getByText('Content to hide')).toBeInTheDocument()

      // Click collapse button
      fireEvent.click(screen.getByRole('button'))

      // Content should be hidden
      expect(screen.queryByText('Content to hide')).not.toBeInTheDocument()
    })

    it('expands content when collapse button clicked again', () => {
      renderWithTheme(
        <GamePanel title="Panel" collapsible defaultCollapsed>
          <span>Content to show</span>
        </GamePanel>
      )

      // Content should be hidden initially
      expect(screen.queryByText('Content to show')).not.toBeInTheDocument()

      // Click expand button
      fireEvent.click(screen.getByRole('button'))

      // Content should be visible
      expect(screen.getByText('Content to show')).toBeInTheDocument()
    })

    it('respects defaultCollapsed prop', () => {
      renderWithTheme(
        <GamePanel title="Panel" collapsible defaultCollapsed>
          <span>Hidden Content</span>
        </GamePanel>
      )

      expect(screen.queryByText('Hidden Content')).not.toBeInTheDocument()
    })

    it('calls onCollapsedChange when state changes', () => {
      const onCollapsedChange = vi.fn()
      renderWithTheme(
        <GamePanel title="Panel" collapsible onCollapsedChange={onCollapsedChange}>
          Content
        </GamePanel>
      )

      fireEvent.click(screen.getByRole('button'))
      expect(onCollapsedChange).toHaveBeenCalledWith(true)
    })

    it('respects controlled collapsed prop', () => {
      const { rerender } = renderWithTheme(
        <GamePanel title="Panel" collapsible collapsed={false}>
          <span>Content</span>
        </GamePanel>
      )

      expect(screen.getByText('Content')).toBeInTheDocument()

      rerender(
        <ThemeProvider theme={theme}>
          <GamePanel title="Panel" collapsible collapsed={true}>
            <span>Content</span>
          </GamePanel>
        </ThemeProvider>
      )

      expect(screen.queryByText('Content')).not.toBeInTheDocument()
    })

    it('sets aria-expanded based on collapsed state', () => {
      renderWithTheme(
        <GamePanel title="Panel" collapsible>
          Content
        </GamePanel>
      )

      const panel = screen.getByRole('region')
      expect(panel).toHaveAttribute('aria-expanded', 'true')

      fireEvent.click(screen.getByRole('button'))
      expect(panel).toHaveAttribute('aria-expanded', 'false')
    })

    it('applies collapsed data attribute', () => {
      const { container } = renderWithTheme(
        <GamePanel title="Panel" collapsible defaultCollapsed>
          Content
        </GamePanel>
      )

      expect(container.querySelector('[data-collapsed="true"]')).toBeInTheDocument()
    })
  })

  describe('Tabs', () => {
    it('renders tabs when provided', () => {
      renderWithTheme(
        <GamePanel tabs={defaultTabs} activeTab="tab1">
          Content
        </GamePanel>
      )

      expect(screen.getByText('Tab 1')).toBeInTheDocument()
      expect(screen.getByText('Tab 2')).toBeInTheDocument()
      expect(screen.getByText('Tab 3')).toBeInTheDocument()
    })

    it('marks active tab', () => {
      renderWithTheme(
        <GamePanel tabs={defaultTabs} activeTab="tab2">
          Content
        </GamePanel>
      )

      const activeTab = screen.getByText('Tab 2').closest('[role="tab"]')
      expect(activeTab).toHaveAttribute('aria-selected', 'true')
    })

    it('calls onTabChange when tab clicked', () => {
      const onTabChange = vi.fn()
      renderWithTheme(
        <GamePanel tabs={defaultTabs} activeTab="tab1" onTabChange={onTabChange}>
          Content
        </GamePanel>
      )

      fireEvent.click(screen.getByText('Tab 2'))
      expect(onTabChange).toHaveBeenCalledWith('tab2')
    })

    it('does not call onTabChange for disabled tab', () => {
      const onTabChange = vi.fn()
      renderWithTheme(
        <GamePanel
          tabs={tabsWithDisabled}
          activeTab="active"
          onTabChange={onTabChange}
        >
          Content
        </GamePanel>
      )

      fireEvent.click(screen.getByText('Disabled'))
      expect(onTabChange).not.toHaveBeenCalled()
    })

    it('renders tab icons', () => {
      const tabsWithIcons: GamePanelTab[] = [
        { id: 'tab1', label: 'Tab', icon: <span data-testid="tab-icon">📌</span> },
      ]
      renderWithTheme(
        <GamePanel tabs={tabsWithIcons} activeTab="tab1">
          Content
        </GamePanel>
      )

      expect(screen.getByTestId('tab-icon')).toBeInTheDocument()
    })

    it('hides tabs when collapsed', () => {
      renderWithTheme(
        <GamePanel
          title="Panel"
          tabs={defaultTabs}
          activeTab="tab1"
          collapsible
          defaultCollapsed
        >
          Content
        </GamePanel>
      )

      expect(screen.queryByText('Tab 1')).not.toBeInTheDocument()
    })

    it('applies active tab data attribute', () => {
      const { container } = renderWithTheme(
        <GamePanel tabs={defaultTabs} activeTab="tab2">
          Content
        </GamePanel>
      )

      expect(container.querySelector('[data-active-tab="tab2"]')).toBeInTheDocument()
    })
  })

  describe('Loading State', () => {
    it('shows loading skeleton when loading', () => {
      const { container } = renderWithTheme(
        <GamePanel loading>
          <span>Content</span>
        </GamePanel>
      )

      // Content should not be visible
      expect(screen.queryByText('Content')).not.toBeInTheDocument()
      // Skeletons should be rendered
      expect(container.querySelector('.MuiSkeleton-root')).toBeInTheDocument()
    })

    it('shows content when not loading', () => {
      renderWithTheme(
        <GamePanel loading={false}>
          <span>Visible Content</span>
        </GamePanel>
      )

      expect(screen.getByText('Visible Content')).toBeInTheDocument()
    })

    it('sets aria-busy when loading', () => {
      renderWithTheme(
        <GamePanel title="Loading Panel" loading>
          Content
        </GamePanel>
      )

      expect(screen.getByRole('region')).toHaveAttribute('aria-busy', 'true')
    })

    it('applies loading data attribute', () => {
      const { container } = renderWithTheme(<GamePanel loading>Content</GamePanel>)
      expect(container.querySelector('[data-loading="true"]')).toBeInTheDocument()
    })
  })

  describe('Footer', () => {
    it('renders footer when provided', () => {
      renderWithTheme(
        <GamePanel footer={<span>Footer Content</span>}>Body</GamePanel>
      )
      expect(screen.getByText('Footer Content')).toBeInTheDocument()
    })

    it('hides footer when collapsed', () => {
      renderWithTheme(
        <GamePanel
          title="Panel"
          footer={<span>Footer</span>}
          collapsible
          defaultCollapsed
        >
          Body
        </GamePanel>
      )

      expect(screen.queryByText('Footer')).not.toBeInTheDocument()
    })
  })

  describe('Padding', () => {
    it('removes padding when noPadding is true', () => {
      const { container } = renderWithTheme(
        <GamePanel noPadding>Content</GamePanel>
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Max Height', () => {
    it('accepts maxHeight as number', () => {
      const { container } = renderWithTheme(
        <GamePanel maxHeight={400}>Content</GamePanel>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('accepts maxHeight as string', () => {
      const { container } = renderWithTheme(
        <GamePanel maxHeight="50vh">Content</GamePanel>
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GamePanel title="Panel" glowColor="#ff00ff">
          Content
        </GamePanel>
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      const { container } = renderWithTheme(
        <GamePanel
          title="Panel"
          agentId="panel-1"
          agentName="Settings Panel"
          agentSection="configuration"
        >
          Content
        </GamePanel>
      )

      const panel = container.querySelector('[data-game-component="panel"]')
      expect(panel).toHaveAttribute('data-agent-id', 'panel-1')
      expect(panel).toHaveAttribute('data-agent-name', 'Settings Panel')
      expect(panel).toHaveAttribute('data-agent-section', 'configuration')
    })

    it('applies agent context data attributes', () => {
      const { container } = renderWithTheme(
        <GamePanel
          title="Panel"
          agentContext={{ page: 'dashboard', feature: 'metrics' }}
        >
          Content
        </GamePanel>
      )

      const panel = container.querySelector('[data-game-component="panel"]')
      expect(panel).toHaveAttribute('data-agent-page', 'dashboard')
      expect(panel).toHaveAttribute('data-agent-feature', 'metrics')
    })

    it('applies game component data attribute', () => {
      const { container } = renderWithTheme(<GamePanel>Content</GamePanel>)
      const panel = container.querySelector('[data-game-component="panel"]')
      expect(panel).toBeInTheDocument()
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to panel element', () => {
      const ref = vi.fn()
      renderWithTheme(<GamePanel ref={ref}>Content</GamePanel>)

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })

  describe('Empty States', () => {
    it('renders without title or header content', () => {
      renderWithTheme(<GamePanel showHeader={false}>Content</GamePanel>)
      expect(screen.getByText('Content')).toBeInTheDocument()
    })

    it('renders empty panel', () => {
      const { container } = renderWithTheme(<GamePanel />)
      expect(container.firstChild).toBeInTheDocument()
    })
  })
})
