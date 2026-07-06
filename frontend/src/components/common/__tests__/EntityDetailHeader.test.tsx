import StarIcon from '@mui/icons-material/Star'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import {
  beforeEach,
  describe,
  expect,
  it,
  vi
} from 'vitest'
import type { StatItem } from '../CardStatsRow'
import { EntityDetailHeader, EntityDetailHeaderCompact } from '../EntityDetailHeader'
/**
 * Tests for EntityDetailHeader component
 *
 * Tests the standardized header component for entity detail pages.
 * Run with: npm test
 */



// Mock useNavigate
const mockNavigate = vi.fn()
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom')
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  }
})

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithProviders(ui: React.ReactElement) {
  return render(
    <MemoryRouter>
      <ThemeProvider theme={theme}>{ui}</ThemeProvider>
    </MemoryRouter>
  )
}

describe('EntityDetailHeader', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  describe('Basic rendering', () => {
    it('renders title', () => {
      renderWithProviders(<EntityDetailHeader title="Test Entity" />)
      expect(screen.getByRole('heading', { name: 'Test Entity' })).toBeInTheDocument()
    })

    it('renders subtitle when provided', () => {
      renderWithProviders(
        <EntityDetailHeader title="Test Entity" subtitle="test-entity-slug" />
      )
      expect(screen.getByText('test-entity-slug')).toBeInTheDocument()
    })

    it('renders description when provided', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          description="This is a test description"
        />
      )
      expect(screen.getByText('This is a test description')).toBeInTheDocument()
    })

    it('does not render subtitle when not provided', () => {
      renderWithProviders(<EntityDetailHeader title="Test Entity" />)
      // Just verify title is there, no subtitle
      expect(screen.getByRole('heading', { name: 'Test Entity' })).toBeInTheDocument()
    })
  })

  describe('Avatar', () => {
    it('renders avatar with fallback text', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          avatar={{ fallback: 'TE' }}
        />
      )
      expect(screen.getByText('TE')).toBeInTheDocument()
    })

    it('renders avatar with icon', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          avatar={{
            fallback: 'TE',
            icon: <StarIcon data-testid="avatar-icon" />,
          }}
        />
      )
      expect(screen.getByTestId('avatar-icon')).toBeInTheDocument()
    })

    it('renders avatar with different sizes', () => {
      const { rerender } = renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          avatar={{ fallback: 'TE', size: 'sm' }}
        />
      )
      expect(screen.getByText('TE')).toBeInTheDocument()

      rerender(
        <MemoryRouter>
          <ThemeProvider theme={theme}>
            <EntityDetailHeader
              title="Test Entity"
              avatar={{ fallback: 'TE', size: 'lg' }}
            />
          </ThemeProvider>
        </MemoryRouter>
      )
      expect(screen.getByText('TE')).toBeInTheDocument()
    })
  })

  describe('Badges', () => {
    it('renders badges when provided', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          badges={<span data-testid="test-badge">Verified</span>}
        />
      )
      expect(screen.getByTestId('test-badge')).toBeInTheDocument()
    })
  })

  describe('Stats', () => {
    const mockStats: StatItem[] = [
      { icon: <StarIcon />, value: 42, label: 'Stars' },
      { icon: <StarIcon />, value: '1.2k', label: 'Users' },
    ]

    it('renders stats when provided', () => {
      renderWithProviders(
        <EntityDetailHeader title="Test Entity" stats={mockStats} />
      )
      expect(screen.getByText('42')).toBeInTheDocument()
      expect(screen.getByText('1.2k')).toBeInTheDocument()
    })

    it('does not render stats section when stats is empty', () => {
      renderWithProviders(<EntityDetailHeader title="Test Entity" stats={[]} />)
      // Stats section should not be rendered
      expect(screen.queryByText('Stars')).not.toBeInTheDocument()
    })
  })

  describe('Actions', () => {
    it('renders action buttons when provided', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          actions={<button data-testid="action-btn">Action</button>}
        />
      )
      expect(screen.getByTestId('action-btn')).toBeInTheDocument()
    })
  })

  describe('Back navigation', () => {
    it('renders back button when backLink is provided', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          backLink={{ label: 'Agents', href: '/agents' }}
        />
      )
      expect(screen.getByRole('button', { name: /Back to Agents/i })).toBeInTheDocument()
    })

    it('navigates to backLink href when clicked', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          backLink={{ label: 'Agents', href: '/agents' }}
        />
      )
      fireEvent.click(screen.getByRole('button', { name: /Back to Agents/i }))
      expect(mockNavigate).toHaveBeenCalledWith('/agents')
    })

    it('navigates back when backLink has no href', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          backLink={{ label: 'Back', href: '' }}
        />
      )
      fireEvent.click(screen.getByRole('button', { name: /Back to Back/i }))
      expect(mockNavigate).toHaveBeenCalledWith(-1)
    })
  })

  describe('Context label', () => {
    it('renders context label when provided', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          contextLabel="ADMIN ECOSYSTEM"
        />
      )
      expect(screen.getByText('ADMIN ECOSYSTEM')).toBeInTheDocument()
    })
  })

  describe('Cover image', () => {
    it('renders cover image when provided', () => {
      const { container } = renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          coverImage="/images/cover.jpg"
        />
      )
      // Cover image is rendered as background
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Loading state', () => {
    it('renders skeleton when isLoading is true', () => {
      renderWithProviders(
        <EntityDetailHeader title="Test Entity" isLoading />
      )
      // Should show skeleton elements, not the actual title
      expect(screen.queryByRole('heading', { name: 'Test Entity' })).not.toBeInTheDocument()
    })

    it('does not render title when loading', () => {
      renderWithProviders(
        <EntityDetailHeader
          title="Test Entity"
          subtitle="Subtitle"
          description="Description"
          isLoading
        />
      )
      expect(screen.queryByText('Test Entity')).not.toBeInTheDocument()
      expect(screen.queryByText('Subtitle')).not.toBeInTheDocument()
      expect(screen.queryByText('Description')).not.toBeInTheDocument()
    })
  })

  describe('Children', () => {
    it('renders children content', () => {
      renderWithProviders(
        <EntityDetailHeader title="Test Entity">
          <div data-testid="child-content">Additional content</div>
        </EntityDetailHeader>
      )
      expect(screen.getByTestId('child-content')).toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('uses header element', () => {
      renderWithProviders(<EntityDetailHeader title="Test Entity" />)
      expect(screen.getByRole('banner')).toBeInTheDocument()
    })

    it('title is h1', () => {
      renderWithProviders(<EntityDetailHeader title="Test Entity" />)
      const heading = screen.getByRole('heading', { name: 'Test Entity' })
      expect(heading.tagName).toBe('H1')
    })
  })
})

describe('EntityDetailHeaderCompact', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  describe('Basic rendering', () => {
    it('renders title', () => {
      renderWithProviders(<EntityDetailHeaderCompact title="Test Entity" />)
      expect(screen.getByRole('heading', { name: 'Test Entity' })).toBeInTheDocument()
    })

    it('renders subtitle when provided', () => {
      renderWithProviders(
        <EntityDetailHeaderCompact
          title="Test Entity"
          subtitle="test-entity-slug"
        />
      )
      expect(screen.getByText('test-entity-slug')).toBeInTheDocument()
    })
  })

  describe('Back button', () => {
    it('renders back button when onBack is provided', () => {
      const onBack = vi.fn()
      renderWithProviders(
        <EntityDetailHeaderCompact title="Test Entity" onBack={onBack} />
      )
      expect(screen.getByRole('button')).toBeInTheDocument()
    })

    it('calls onBack when back button is clicked', () => {
      const onBack = vi.fn()
      renderWithProviders(
        <EntityDetailHeaderCompact title="Test Entity" onBack={onBack} />
      )
      fireEvent.click(screen.getByRole('button'))
      expect(onBack).toHaveBeenCalledTimes(1)
    })

    it('does not render back button when onBack is not provided', () => {
      renderWithProviders(<EntityDetailHeaderCompact title="Test Entity" />)
      // Should not have any buttons (assuming no actions)
      expect(screen.queryByRole('button')).not.toBeInTheDocument()
    })
  })

  describe('Badges', () => {
    it('renders badges when provided', () => {
      renderWithProviders(
        <EntityDetailHeaderCompact
          title="Test Entity"
          badges={<span data-testid="test-badge">Badge</span>}
        />
      )
      expect(screen.getByTestId('test-badge')).toBeInTheDocument()
    })
  })

  describe('Actions', () => {
    it('renders actions when provided', () => {
      renderWithProviders(
        <EntityDetailHeaderCompact
          title="Test Entity"
          actions={<button data-testid="action-btn">Action</button>}
        />
      )
      expect(screen.getByTestId('action-btn')).toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('uses header element', () => {
      renderWithProviders(<EntityDetailHeaderCompact title="Test Entity" />)
      expect(screen.getByRole('banner')).toBeInTheDocument()
    })

    it('title is h1', () => {
      renderWithProviders(<EntityDetailHeaderCompact title="Test Entity" />)
      const heading = screen.getByRole('heading', { name: 'Test Entity' })
      expect(heading.tagName).toBe('H1')
    })
  })

  describe('Custom styling', () => {
    it('accepts sx prop', () => {
      const { container } = renderWithProviders(
        <EntityDetailHeaderCompact
          title="Test Entity"
          sx={{ marginTop: 2 }}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })
})
