import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { GlobalSearchPalette } from '../GlobalSearchPalette'
import { useGlobalSearchStore } from '../../../stores/globalSearchStore'
import type { SearchEnvelope } from '../../../api/search'

// --- Mocks ---------------------------------------------------------------
const navigateMock = vi.fn()
vi.mock('react-router-dom', async (orig) => ({
  ...(await orig<typeof import('react-router-dom')>()),
  useNavigate: () => navigateMock,
}))

let mockEnvelope: SearchEnvelope
vi.mock('../../../hooks/useGlobalSearch', () => ({
  useGlobalSearch: () => ({ data: mockEnvelope, isFetching: false }),
}))

const theme = createTheme({ palette: { mode: 'dark' } })

function renderPalette() {
  return render(
    <ThemeProvider theme={theme}>
      <GlobalSearchPalette />
    </ThemeProvider>,
  )
}

function envelope(overrides: Partial<SearchEnvelope> = {}): SearchEnvelope {
  return {
    query: 'a',
    total: 2,
    degraded: false,
    degradationReason: null,
    tookMs: 5,
    groups: [
      {
        group: 'Navigation',
        items: [{ type: 'nav', id: 'dashboard', title: 'Dashboard', url: '/ecosystem/admin/dashboard', group: 'Navigation', source: 'nav', score: 1 }],
      },
      {
        group: 'Agents',
        items: [{ type: 'agent', id: 7, title: 'Researcher', snippet: 'A research agent', url: '/ecosystem/admin/agent/researcher', group: 'Agents', source: 'keyword', score: 0.9 }],
      },
    ],
    ...overrides,
  }
}

beforeAll(() => {
  if (!window.matchMedia) {
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: false, media: query, onchange: null,
      addListener: vi.fn(), removeListener: vi.fn(),
      addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(),
    })) as any
  }
})

afterEach(() => {
  navigateMock.mockReset()
  useGlobalSearchStore.setState({ isOpen: false, query: '' })
})

describe('GlobalSearchPalette', () => {
  it('renders grouped results when open', () => {
    mockEnvelope = envelope()
    useGlobalSearchStore.setState({ isOpen: true, query: 'a' })
    renderPalette()
    // Group labels appear in both the filter pill and the section header.
    expect(screen.getAllByText('Navigation').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Agents').length).toBeGreaterThan(0)
    expect(screen.getByText('Researcher')).toBeInTheDocument()
    expect(screen.getByText('A research agent')).toBeInTheDocument()
  })

  it('renders a filter pill per result group', () => {
    mockEnvelope = envelope()
    useGlobalSearchStore.setState({ isOpen: true, query: 'a' })
    renderPalette()
    expect(screen.getByRole('button', { name: /Navigation/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Agents/i })).toBeInTheDocument()
  })

  it('toggling a filter pill hides that group', () => {
    mockEnvelope = envelope()
    useGlobalSearchStore.setState({ isOpen: true, query: 'a' })
    renderPalette()
    expect(screen.getByText('Researcher')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Agents/i }))
    expect(screen.queryByText('Researcher')).not.toBeInTheDocument()
    // Navigation group is unaffected.
    expect(screen.getByText('Dashboard')).toBeInTheDocument()
  })

  it('navigates to the selected item on Enter (arrow-down to the second row)', () => {
    mockEnvelope = envelope()
    useGlobalSearchStore.setState({ isOpen: true, query: 'a' })
    renderPalette()
    const input = screen.getByPlaceholderText(/Search agents/i)
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(navigateMock).toHaveBeenCalledWith('/ecosystem/admin/agent/researcher')
    // closing the palette is part of navigating
    expect(useGlobalSearchStore.getState().isOpen).toBe(false)
  })

  it('navigates to the first result by default on Enter', () => {
    mockEnvelope = envelope()
    useGlobalSearchStore.setState({ isOpen: true, query: 'a' })
    renderPalette()
    const input = screen.getByPlaceholderText(/Search agents/i)
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(navigateMock).toHaveBeenCalledWith('/ecosystem/admin/dashboard')
  })

  it('closes on Escape', () => {
    mockEnvelope = envelope()
    useGlobalSearchStore.setState({ isOpen: true, query: 'a' })
    renderPalette()
    const input = screen.getByPlaceholderText(/Search agents/i)
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(useGlobalSearchStore.getState().isOpen).toBe(false)
  })

  it('clicking a row navigates to it', () => {
    mockEnvelope = envelope()
    useGlobalSearchStore.setState({ isOpen: true, query: 'a' })
    renderPalette()
    fireEvent.click(screen.getByText('Researcher'))
    expect(navigateMock).toHaveBeenCalledWith('/ecosystem/admin/agent/researcher')
  })

  it('shows the degraded banner when semantic search is down', () => {
    mockEnvelope = envelope({ degraded: true })
    useGlobalSearchStore.setState({ isOpen: true, query: 'a' })
    renderPalette()
    expect(screen.getByText(/Semantic results are temporarily unavailable/i)).toBeInTheDocument()
  })
})
