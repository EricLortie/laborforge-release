import React, { Suspense } from 'react'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { BrowserRouter } from 'react-router-dom'
import {
  beforeEach,
  describe,
  expect,
  it,
  vi
} from 'vitest'
import { api } from '../../api'
import { DiscoverPage } from '../DiscoverPage'
/**
 * Tests for DiscoverPage component
 *
 * Tests the public ecosystem discovery page including:
 * - Rendering and skeleton states
 * - Search and filter functionality
 * - Pagination
 * - Empty states
 *
 * Run with: npm test
 */


// Mock the API module
vi.mock('../../api', () => ({
  api: {
    get: vi.fn(),
  },
}))

// Mock the session manager
vi.mock('../../components/SessionManager', () => ({
  useSession: () => ({
    user: null,
    isAuthenticated: false,
  }),
}))

// Mock the SEO utils
vi.mock('../../utils/seo', () => ({
  setPageMeta: vi.fn(),
  generateDiscoverMeta: vi.fn(() => ({ title: 'Discover', description: 'Discover ecosystems' })),
  clearPageMeta: vi.fn(),
}))

// Mock WebMCP
vi.mock('../../webmcp', () => ({
  useWebMCP: vi.fn(),
}))

// Import after mocks


const mockEcosystems = [
  {
    id: 1,
    slug: 'test-eco',
    name: 'Test Ecosystem',
    description: 'A test ecosystem',
    tags: ['test'],
    categories: ['general'],
    verified: true,
    featured: true,
    access_level: 'public',
    listed: true,
    can_interact: true,
    can_fork: false,
    agent_count: 5,
  },
  {
    id: 2,
    slug: 'demo-eco',
    name: 'Demo Ecosystem',
    description: 'A demo ecosystem',
    tags: ['demo'],
    categories: ['demo'],
    verified: false,
    featured: false,
    access_level: 'public',
    listed: true,
    can_interact: true,
    can_fork: true,
    agent_count: 3,
  },
]

const mockResponse = {
  total: 2,
  skip: 0,
  limit: 12,
  results: mockEcosystems,
}

const createTestQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: 0,
      },
    },
  })

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithProviders(ui: React.ReactElement) {
  const queryClient = createTestQueryClient()
  return render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <BrowserRouter>{ui}</BrowserRouter>
      </ThemeProvider>
    </QueryClientProvider>
  )
}

describe('DiscoverPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    // Default API mock responses - return resolved promises immediately
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url.includes('/api/public/ecosystems')) {
        return Promise.resolve({ data: mockResponse })
      }
      if (url.includes('/api/public/categories')) {
        return Promise.resolve({ data: { categories: ['general', 'demo'] } })
      }
      if (url.includes('/api/ecosystems')) {
        return Promise.resolve({ data: [] })
      }
      return Promise.resolve({ data: {} })
    })
  })

  describe('Rendering', () => {
    it('renders the page heading', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      await waitFor(() => {
        expect(screen.getByText('Discover AI Ecosystems')).toBeInTheDocument()
      })
    })

    it('renders the page description', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      await waitFor(() => {
        expect(
          screen.getByText(/Autonomous agent workspaces/)
        ).toBeInTheDocument()
      })
    })

    it('renders ecosystem cards after data loads', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      await waitFor(() => {
        expect(screen.getByText('Test Ecosystem')).toBeInTheDocument()
        expect(screen.getByText('Demo Ecosystem')).toBeInTheDocument()
      })
    })

    it('shows result count', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      // The component shows "Showing X of Y ecosystems" split across elements
      const showingElement = await screen.findByText(/Showing/)
      expect(showingElement).toBeInTheDocument()
      // Also verify the ecosystems text appears somewhere in the results count section
      expect(showingElement.parentElement?.textContent).toContain('ecosystems')
    })
  })

  describe('Search and Filtering', () => {
    it('renders search input', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      await waitFor(() => {
        const searchInput = screen.getByPlaceholderText('Search ecosystems...')
        expect(searchInput).toBeInTheDocument()
      })
    })

    it('renders category filter', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      // Wait for component to load then find category label
      await screen.findByText('Discover AI Ecosystems')
      expect(screen.getByLabelText(/Filter by Category/)).toBeInTheDocument()
    })

    it('renders sort filter', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      // Wait for component to load then find sort label
      await screen.findByText('Discover AI Ecosystems')
      expect(screen.getByLabelText(/Sort By/)).toBeInTheDocument()
    })
  })

  describe('Empty State', () => {
    it('shows empty state when no results', async () => {
      vi.mocked(api.get).mockImplementation((url: string) => {
        if (url.includes('/api/public/ecosystems')) {
          return Promise.resolve({ data: { total: 0, skip: 0, limit: 12, results: [] } })
        }
        if (url.includes('/api/public/categories')) {
          return Promise.resolve({ data: { categories: [] } })
        }
        return Promise.resolve({ data: {} })
      })

      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      await waitFor(() => {
        expect(screen.getByText('No ecosystems found')).toBeInTheDocument()
      })
    })
  })

  describe('Pagination', () => {
    it('shows pagination when multiple pages exist', async () => {
      vi.mocked(api.get).mockImplementation((url: string) => {
        if (url.includes('/api/public/ecosystems')) {
          return Promise.resolve({
            data: {
              total: 50, // More than pageSize (12)
              skip: 0,
              limit: 12,
              results: mockEcosystems,
            },
          })
        }
        if (url.includes('/api/public/categories')) {
          return Promise.resolve({ data: { categories: [] } })
        }
        return Promise.resolve({ data: {} })
      })

      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      await waitFor(() => {
        expect(screen.getByText('Previous')).toBeInTheDocument()
        expect(screen.getByText('Next')).toBeInTheDocument()
      })
    })

    it('disables Previous button on first page', async () => {
      vi.mocked(api.get).mockImplementation((url: string) => {
        if (url.includes('/api/public/ecosystems')) {
          return Promise.resolve({
            data: { total: 50, skip: 0, limit: 12, results: mockEcosystems },
          })
        }
        return Promise.resolve({ data: { categories: [] } })
      })

      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      await waitFor(() => {
        const prevButton = screen.getByText('Previous').closest('button')
        // GameButton sets disabled attribute on the button element
        expect(prevButton).toHaveAttribute('disabled')
      })
    })
  })

  describe('API Integration', () => {
    it('calls the public ecosystems API', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      await waitFor(() => {
        expect(api.get).toHaveBeenCalledWith(
          expect.stringContaining('/api/public/ecosystems')
        )
      })
    })

    it('calls the categories API', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverPage />)
      })

      await waitFor(() => {
        expect(api.get).toHaveBeenCalledWith('/api/public/categories')
      })
    })
  })
})

describe('DiscoverPage accessibility', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url.includes('/api/public/ecosystems')) {
        return Promise.resolve({ data: mockResponse })
      }
      if (url.includes('/api/public/categories')) {
        return Promise.resolve({ data: { categories: [] } })
      }
      return Promise.resolve({ data: {} })
    })
  })

  it('has accessible search input', async () => {
    await act(async () => {
      renderWithProviders(<DiscoverPage />)
    })

    await waitFor(() => {
      const searchInput = screen.getByPlaceholderText('Search ecosystems...')
      expect(searchInput).toBeInTheDocument()
    })
  })

  it('has data-agent attributes for WebMCP integration', async () => {
    await act(async () => {
      renderWithProviders(<DiscoverPage />)
    })

    await waitFor(() => {
      const container = document.querySelector('[data-game-component="discover-page"]')
      expect(container).toBeInTheDocument()
    })
  })
})
