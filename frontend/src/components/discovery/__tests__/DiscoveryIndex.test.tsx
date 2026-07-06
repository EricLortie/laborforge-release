import React from 'react'
import { ThemeProvider, createTheme } from '@mui/material/styles'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, screen } from '@testing-library/react'
import { BrowserRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { DiscoveryIndex, type DiscoveryDescriptor } from '../DiscoveryIndex'

// SEO + WebMCP are side-effect hooks irrelevant to render assertions. Partial
// mock of seo so generateDiscoverHubMeta (used by the template) stays real.
vi.mock('../../../utils/seo', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../utils/seo')>()),
  setPageMeta: vi.fn(),
  clearPageMeta: vi.fn(),
}))
vi.mock('../../../webmcp', () => ({ useWebMCP: vi.fn() }))
// useSession is strict (throws without a SessionProvider); stub it unauthenticated.
vi.mock('../../SessionManager', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../SessionManager')>()
  return { ...actual, useSession: () => ({ isAuthenticated: false }) }
})

interface DemoItem {
  id: number
  name: string
}

type DemoTab = { sortBy: string }

function makeDescriptor(
  overrides: Partial<DiscoveryDescriptor<DemoItem, DemoTab>> = {},
): DiscoveryDescriptor<DemoItem, DemoTab> {
  return {
    entityKey: 'job',
    title: 'Demo Catalog',
    description: 'A demo discovery index',
    seo: { title: 'Demo', description: 'demo', canonicalPath: '/discover/demo' },
    webMcpScope: 'discover-demo',
    searchPlaceholder: 'Search demo...',
    sortTabs: [
      { value: 'alpha', label: 'Alpha' },
      { value: 'beta', label: 'Beta' },
    ],
    tabConfigMap: { alpha: { sortBy: 'a' }, beta: { sortBy: 'b' } },
    defaultTab: 'alpha',
    // Synchronous mock data hook — no network, no suspense.
    useData: () => ({
      results: [
        { id: 1, name: 'First Item' },
        { id: 2, name: 'Second Item' },
      ],
      total: 2,
    }),
    renderCard: (item, _index, _ctx) => <div data-testid="demo-card">{item.name}</div>,
    ...overrides,
  }
}

const theme = createTheme({ palette: { mode: 'dark' } })

function renderIndex(descriptor: DiscoveryDescriptor<DemoItem, DemoTab>) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>
        <BrowserRouter>
          <DiscoveryIndex descriptor={descriptor} />
        </BrowserRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  )
}

describe('DiscoveryIndex', () => {
  it('renders the descriptor title, search box, and cards from useData', async () => {
    await act(async () => {
      renderIndex(makeDescriptor())
    })
    expect(screen.getByText('Demo Catalog')).toBeInTheDocument()
    expect(screen.getByPlaceholderText('Search demo...')).toBeInTheDocument()
    expect(screen.getByText('First Item')).toBeInTheDocument()
    expect(screen.getByText('Second Item')).toBeInTheDocument()
  })

  it('renders one card per item returned by the descriptor', async () => {
    await act(async () => {
      renderIndex(makeDescriptor())
    })
    expect(screen.getAllByTestId('demo-card')).toHaveLength(2)
  })

  it('shows the empty state when the descriptor returns no items', async () => {
    await act(async () => {
      renderIndex(makeDescriptor({ useData: () => ({ results: [], total: 0 }) }))
    })
    // CatalogueDiscoverTemplate maps entityKey "job" -> "No jobs found".
    expect(screen.getByText('No jobs found')).toBeInTheDocument()
  })
})
