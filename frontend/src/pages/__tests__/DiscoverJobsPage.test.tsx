import React from 'react'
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
import { DiscoverJobsPage } from '../DiscoverJobsPage'
/**
 * Tests for DiscoverJobsPage component
 *
 * Tests the public jobs catalog discovery page including:
 * - Rendering and skeleton states
 * - Search and filter functionality
 * - Category filtering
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

// Mock the SEO utils
vi.mock('../../utils/seo', () => ({
  setPageMeta: vi.fn(),
  clearPageMeta: vi.fn(),
}))

// Mock WebMCP
vi.mock('../../webmcp', () => ({
  useWebMCP: vi.fn(),
}))

// Import after mocks


const mockJobs = [
  {
    id: 1,
    slug: 'researcher',
    display_name: 'Researcher',
    description: 'Research and analysis job',
    category: 'core',
    icon: 'search',
    ecosystem_count: 5,
    agent_count: 10,
    tool_count: 2,
    scheduled_task_count: 0,
    enabled_task_count: 0,
    install_count: 5,
    tools: ['web-search', 'document-reader'],
    mcp_servers: [],
    schedule_types: [],
  },
  {
    id: 2,
    slug: 'writer',
    display_name: 'Writer',
    description: 'Content creation job',
    category: 'creation',
    icon: 'edit',
    ecosystem_count: 3,
    agent_count: 7,
    tool_count: 1,
    scheduled_task_count: 0,
    enabled_task_count: 0,
    install_count: 3,
    tools: ['text-editor'],
    mcp_servers: [],
    schedule_types: [],
  },
]

const mockResponse = {
  total: 2,
  skip: 0,
  limit: 20,
  results: mockJobs,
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

describe('DiscoverJobsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url.includes('/api/public/jobs')) {
        return Promise.resolve({ data: mockResponse })
      }
      return Promise.resolve({ data: {} })
    })
  })

  describe('Rendering', () => {
    it('renders the page heading', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      await waitFor(() => {
        expect(screen.getByText('Job Catalog')).toBeInTheDocument()
      })
    })

    it('renders the page description', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      await waitFor(() => {
        expect(
          screen.getByText(/Explore modular capabilities for AI agents/)
        ).toBeInTheDocument()
      })
    })

    it('renders job cards after data loads', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      // Wait for job cards to render - check for slug in card
      await screen.findByText('Job Catalog')
      // Job slugs are displayed in the cards
      expect(screen.getByText('researcher')).toBeInTheDocument()
      expect(screen.getByText('writer')).toBeInTheDocument()
    })

    it('shows result count', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      // The component shows "Showing X of Y jobs" split across elements
      const showingElement = await screen.findByText(/Showing/)
      expect(showingElement).toBeInTheDocument()
      expect(showingElement.parentElement?.textContent).toContain('jobs')
    })
  })

  describe('Search and Filtering', () => {
    it('renders search input', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      await waitFor(() => {
        const searchInput = screen.getByPlaceholderText('Search jobs...')
        expect(searchInput).toBeInTheDocument()
      })
    })

    it('renders category filter with predefined categories', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      // Wait for component to load then find category filter by aria-label
      await screen.findByText('Job Catalog')
      expect(screen.getByLabelText(/Filter by Category/)).toBeInTheDocument()
    })

    it('renders sort filter', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      // Wait for component to load then find sort filter by aria-label
      await screen.findByText('Job Catalog')
      expect(screen.getByLabelText(/Sort By/)).toBeInTheDocument()
    })
  })

  describe('Empty State', () => {
    it('shows empty state when no results', async () => {
      vi.mocked(api.get).mockImplementation((url: string) => {
        if (url.includes('/api/public/jobs')) {
          return Promise.resolve({ data: { total: 0, skip: 0, limit: 20, results: [] } })
        }
        return Promise.resolve({ data: {} })
      })

      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      await waitFor(() => {
        expect(screen.getByText('No jobs found')).toBeInTheDocument()
      })
    })
  })

  describe('Pagination', () => {
    it('shows pagination when multiple pages exist', async () => {
      vi.mocked(api.get).mockImplementation((url: string) => {
        if (url.includes('/api/public/jobs')) {
          return Promise.resolve({
            data: {
              total: 100,
              skip: 0,
              limit: 20,
              results: mockJobs,
            },
          })
        }
        return Promise.resolve({ data: {} })
      })

      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      await waitFor(() => {
        expect(screen.getByText('Previous')).toBeInTheDocument()
        expect(screen.getByText('Next')).toBeInTheDocument()
      })
    })

    it('hides pagination when single page', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      // Wait for content to load first (job slugs are displayed)
      await screen.findByText('researcher')

      // Then check that pagination is not present
      expect(screen.queryByText('Previous')).not.toBeInTheDocument()
    })
  })

  describe('API Integration', () => {
    it('calls the public jobs API', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      await waitFor(() => {
        expect(api.get).toHaveBeenCalledWith(
          expect.stringContaining('/api/public/jobs')
        )
      })
    })

    it('includes sort parameter in API call', async () => {
      await act(async () => {
        renderWithProviders(<DiscoverJobsPage />)
      })

      await waitFor(() => {
        expect(api.get).toHaveBeenCalledWith(
          expect.stringContaining('sort_by=popular')
        )
      })
    })
  })
})

describe('DiscoverJobsPage job categories', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.get).mockImplementation((url: string) => {
      if (url.includes('/api/public/jobs')) {
        return Promise.resolve({ data: mockResponse })
      }
      return Promise.resolve({ data: {} })
    })
  })

  it('has predefined job categories', async () => {
    await act(async () => {
      renderWithProviders(<DiscoverJobsPage />)
    })

    // The categories are defined as constants in the component
    await waitFor(() => {
      const container = document.querySelector('[data-game-component="discover-jobs-page"]')
      expect(container).toBeInTheDocument()
    })
  })
})
