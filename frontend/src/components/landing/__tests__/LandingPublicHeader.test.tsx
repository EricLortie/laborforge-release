import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, useNavigate, useLocation } from 'react-router-dom'
import { describe, expect, it, vi, beforeEach } from 'vitest'

import { LandingPublicHeader } from '../LandingPublicHeader'

// =============================================================================
// MOCKS
// =============================================================================
//
// LandingPublicHeader depends on three external pieces: SessionManager
// (for isAuthenticated), navigateWithIntent (a thin wrapper around
// react-router's navigate that also records a "navigation pending" UI
// indicator), and react-router itself. Stubbing the inner three lets the
// component render in isolation without setting up a full provider stack.

vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom')
  return {
    ...actual,
    useNavigate: vi.fn(),
    useLocation: vi.fn(() => ({ pathname: '/' })),
  }
})

vi.mock('../../../utils/navigationLoading', () => ({
  navigateWithIntent: vi.fn((navigate: (path: string, options?: unknown) => void, path: string, options?: unknown) => {
    navigate(path, options)
  }),
}))

let mockAuthenticated = false
vi.mock('../../SessionManager', () => ({
  useSession: () => ({ isAuthenticated: mockAuthenticated }),
}))

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithProviders(ui: React.ReactElement) {
  return render(
    <ThemeProvider theme={theme}>
      <MemoryRouter>{ui}</MemoryRouter>
    </ThemeProvider>,
  )
}

describe('LandingPublicHeader', () => {
  const navigate = vi.fn()

  beforeEach(() => {
    navigate.mockReset()
    ;(useNavigate as unknown as ReturnType<typeof vi.fn>).mockReturnValue(navigate)
    ;(useLocation as unknown as ReturnType<typeof vi.fn>).mockReturnValue({ pathname: '/' })
    mockAuthenticated = false
  })

  it('renders Discover and Login CTAs when signed out', () => {
    renderWithProviders(<LandingPublicHeader />)
    expect(screen.getByRole('button', { name: /discover/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /login/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /my ecosystems/i })).not.toBeInTheDocument()
  })

  it('renders Discover and My Ecosystems CTAs when signed in', () => {
    mockAuthenticated = true
    renderWithProviders(<LandingPublicHeader />)
    expect(screen.getByRole('button', { name: /discover/i })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /my ecosystems/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^login$/i })).not.toBeInTheDocument()
  })

  it('navigates to /discover on Discover click', () => {
    renderWithProviders(<LandingPublicHeader />)
    fireEvent.click(screen.getByRole('button', { name: /discover/i }))
    expect(navigate).toHaveBeenCalledWith('/discover', undefined)
  })

  it('renders the wordmark as the brand anchor', () => {
    renderWithProviders(<LandingPublicHeader />)
    expect(screen.getByRole('link', { name: /laborforge home/i })).toBeInTheDocument()
  })

  it('routes Talk to an Agent into the guide-agent chat', () => {
    renderWithProviders(<LandingPublicHeader />)
    fireEvent.click(screen.getByRole('button', { name: /talk to an agent/i }))
    expect(navigate).toHaveBeenCalledWith('/discover/agents/the-manager', undefined)
  })

  it('navigates to /login with returnTo when signed out', () => {
    ;(useLocation as unknown as ReturnType<typeof vi.fn>).mockReturnValue({ pathname: '/welcome' })
    renderWithProviders(<LandingPublicHeader />)
    fireEvent.click(screen.getByRole('button', { name: /login/i }))
    expect(navigate).toHaveBeenCalledWith('/login', { state: { returnTo: '/welcome' } })
  })

  it('navigates to /my/ecosystems when signed in', () => {
    mockAuthenticated = true
    renderWithProviders(<LandingPublicHeader />)
    fireEvent.click(screen.getByRole('button', { name: /my ecosystems/i }))
    expect(navigate).toHaveBeenCalledWith('/my/ecosystems', undefined)
  })

  it('emits data-game-component for agent targeting', () => {
    const { container } = renderWithProviders(<LandingPublicHeader />)
    expect(container.querySelector('[data-game-component="landing-header"]')).not.toBeNull()
  })
})
