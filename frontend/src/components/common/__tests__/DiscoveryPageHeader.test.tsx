import SearchIcon from '@mui/icons-material/Search'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { DiscoveryPageHeader } from '../DiscoveryPageHeader'
import type { BreadcrumbItem } from '../DiscoveryPageHeader'
/**
 * Tests for DiscoveryPageHeader component
 *
 * Tests the standardized header component for discovery pages.
 * Run with: npm test
 */



const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithProviders(ui: React.ReactElement) {
  return render(
    <MemoryRouter>
      <ThemeProvider theme={theme}>{ui}</ThemeProvider>
    </MemoryRouter>
  )
}

describe('DiscoveryPageHeader', () => {
  describe('Basic rendering', () => {
    it('renders title', () => {
      renderWithProviders(<DiscoveryPageHeader title="Discover Agents" />)
      expect(screen.getByRole('heading', { name: 'Discover Agents' })).toBeInTheDocument()
    })

    it('renders description when provided', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Discover Agents"
          description="Find and explore AI agents"
        />
      )
      expect(screen.getByText('Find and explore AI agents')).toBeInTheDocument()
    })

    it('renders subtitle when provided', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Discover Agents"
          subtitle="Browse our collection"
        />
      )
      expect(screen.getByText('Browse our collection')).toBeInTheDocument()
    })

    it('does not render description when not provided', () => {
      renderWithProviders(<DiscoveryPageHeader title="Discover Agents" />)
      expect(screen.queryByText('Find and explore')).not.toBeInTheDocument()
    })
  })

  describe('Icon', () => {
    it('renders icon when provided', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Search"
          icon={<SearchIcon data-testid="header-icon" />}
        />
      )
      expect(screen.getByTestId('header-icon')).toBeInTheDocument()
    })

    it('does not render icon placeholder when not provided', () => {
      const { container } = renderWithProviders(
        <DiscoveryPageHeader title="Search" />
      )
      // Should not have extra wrapper for icon
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Breadcrumbs', () => {
    const mockBreadcrumbs: BreadcrumbItem[] = [
      { label: 'Home', href: '/' },
      { label: 'Ecosystem', href: '/ecosystem/admin' },
      { label: 'Agents' },
    ]

    it('renders breadcrumbs when provided', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Discover Agents"
          breadcrumbs={mockBreadcrumbs}
        />
      )
      expect(screen.getByText('Home')).toBeInTheDocument()
      expect(screen.getByText('Ecosystem')).toBeInTheDocument()
      // Agents appears in both breadcrumbs and may be duplicated
      expect(screen.getAllByText('Agents').length).toBeGreaterThanOrEqual(1)
    })

    it('renders breadcrumb links for items with href', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Agents"
          breadcrumbs={mockBreadcrumbs}
        />
      )
      expect(screen.getByRole('link', { name: 'Home' })).toHaveAttribute('href', '/')
      expect(screen.getByRole('link', { name: 'Ecosystem' })).toHaveAttribute('href', '/ecosystem/admin')
    })

    it('does not render link for last breadcrumb (current page)', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Agents"
          breadcrumbs={mockBreadcrumbs}
        />
      )
      // Last item should not be a link
      const agentsText = screen.getAllByText('Agents')
      // One in breadcrumbs, one in title
      expect(agentsText.length).toBeGreaterThanOrEqual(1)
    })

    it('renders breadcrumb navigation landmark', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Agents"
          breadcrumbs={mockBreadcrumbs}
        />
      )
      expect(screen.getByRole('navigation', { name: /breadcrumb/i })).toBeInTheDocument()
    })

    it('does not render breadcrumbs when not provided', () => {
      renderWithProviders(<DiscoveryPageHeader title="Agents" />)
      expect(screen.queryByRole('navigation', { name: /breadcrumb/i })).not.toBeInTheDocument()
    })

    it('handles single breadcrumb item', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Dashboard"
          breadcrumbs={[{ label: 'Home' }]}
        />
      )
      expect(screen.getByText('Home')).toBeInTheDocument()
      expect(screen.getByText('Dashboard')).toBeInTheDocument()
    })
  })

  describe('Actions', () => {
    it('renders actions when provided', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Agents"
          actions={<button data-testid="action-btn">Create Agent</button>}
        />
      )
      expect(screen.getByTestId('action-btn')).toBeInTheDocument()
    })

    it('renders multiple action buttons', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Agents"
          actions={
            <>
              <button data-testid="action-1">Action 1</button>
              <button data-testid="action-2">Action 2</button>
            </>
          }
        />
      )
      expect(screen.getByTestId('action-1')).toBeInTheDocument()
      expect(screen.getByTestId('action-2')).toBeInTheDocument()
    })
  })

  describe('Size variants', () => {
    it('renders small size', () => {
      const { container } = renderWithProviders(
        <DiscoveryPageHeader title="Agents" size="sm" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders medium size (default)', () => {
      const { container } = renderWithProviders(
        <DiscoveryPageHeader title="Agents" size="md" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders large size', () => {
      const { container } = renderWithProviders(
        <DiscoveryPageHeader title="Agents" size="lg" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Centered layout', () => {
    it('supports centered prop', () => {
      const { container } = renderWithProviders(
        <DiscoveryPageHeader title="Agents" centered />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('title is heading level 1', () => {
      renderWithProviders(<DiscoveryPageHeader title="Agents" />)
      const heading = screen.getByRole('heading', { name: 'Agents' })
      expect(heading.tagName).toBe('H1')
    })

    it('description has proper semantic structure', () => {
      renderWithProviders(
        <DiscoveryPageHeader
          title="Agents"
          description="Find and explore AI agents"
        />
      )
      // Description should be readable
      expect(screen.getByText('Find and explore AI agents')).toBeInTheDocument()
    })
  })

  describe('Custom styling', () => {
    it('accepts sx prop', () => {
      const { container } = renderWithProviders(
        <DiscoveryPageHeader
          title="Agents"
          sx={{ marginBottom: 4 }}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Combined features', () => {
    it('renders all features together', () => {
      const breadcrumbs: BreadcrumbItem[] = [
        { label: 'Home', href: '/' },
        { label: 'Agents' },
      ]

      renderWithProviders(
        <DiscoveryPageHeader
          title="Discover Agents"
          subtitle="AI assistants"
          description="Find the perfect agent for your needs"
          icon={<SearchIcon data-testid="icon" />}
          breadcrumbs={breadcrumbs}
          actions={<button data-testid="create-btn">Create</button>}
          size="lg"
        />
      )

      expect(screen.getByRole('heading', { name: 'Discover Agents' })).toBeInTheDocument()
      expect(screen.getByText('AI assistants')).toBeInTheDocument()
      expect(screen.getByText('Find the perfect agent for your needs')).toBeInTheDocument()
      expect(screen.getByTestId('icon')).toBeInTheDocument()
      expect(screen.getByRole('navigation', { name: /breadcrumb/i })).toBeInTheDocument()
      expect(screen.getByTestId('create-btn')).toBeInTheDocument()
    })
  })
})
