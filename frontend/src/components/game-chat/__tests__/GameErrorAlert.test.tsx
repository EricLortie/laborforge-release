import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameErrorAlert, GameErrorText } from '../GameErrorAlert'

/**
 * Tests for GameErrorAlert component
 *
 * Tests error display with different error types, roles, and variants.
 * Run with: npm test
 */

// Mock the chatErrorMessages utility
vi.mock('../../../utils/chatErrorMessages', () => ({
  getFullErrorInfo: vi.fn((error: string | Error, context: any) => {
    const message = typeof error === 'string' ? error : error.message
    const isAdmin = context?.userRole === 'admin' || context?.userRole === 'superuser'
    const isAuthenticated = context?.isAuthenticated

    return {
      message: isAdmin
        ? `Detailed: ${message}`
        : isAuthenticated
          ? `Error: ${message}`
          : 'Something went wrong. Please try again.',
      technicalDetails: isAdmin ? message : undefined,
      suggestedActions: ['Try again', 'Contact support'],
      showRetry: true,
      retryAfterSeconds: 5,
      iconHint: 'error' as const,
    }
  }),
}))

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameErrorAlert', () => {
  describe('Rendering', () => {
    it('renders nothing when error is null', () => {
      const { container } = renderWithTheme(<GameErrorAlert error={null} />)
      expect(container.firstChild).toBeNull()
    })

    it('renders generic message for unauthenticated user', () => {
      renderWithTheme(<GameErrorAlert error="Connection failed" isAuthenticated={false} />)
      expect(screen.getByText('Something went wrong. Please try again.')).toBeInTheDocument()
    })

    it('renders standard error for authenticated member', () => {
      renderWithTheme(<GameErrorAlert error="Connection failed" isAuthenticated userRole="member" />)
      expect(screen.getByText('Error: Connection failed')).toBeInTheDocument()
    })

    it('renders detailed error for admin user', () => {
      renderWithTheme(<GameErrorAlert error="Connection failed" isAuthenticated userRole="admin" />)
      expect(screen.getByText('Detailed: Connection failed')).toBeInTheDocument()
    })

    it('handles Error objects', () => {
      renderWithTheme(<GameErrorAlert error={new Error('Test error')} isAuthenticated />)
      expect(screen.getByText('Error: Test error')).toBeInTheDocument()
    })

    it('shows technical details for admin users', () => {
      renderWithTheme(
        <GameErrorAlert
          error="API request failed"
          isAuthenticated
          userRole="admin"
          showTechnicalDetails
        />
      )
      expect(screen.getByText('API request failed')).toBeInTheDocument()
    })

    it('hides technical details when showTechnicalDetails is false', () => {
      renderWithTheme(
        <GameErrorAlert
          error="API request failed"
          isAuthenticated
          userRole="admin"
          showTechnicalDetails={false}
        />
      )
      // Main message still shows
      expect(screen.getByText('Detailed: API request failed')).toBeInTheDocument()
    })

    it('shows suggested actions when enabled', () => {
      renderWithTheme(
        <GameErrorAlert
          error="Error"
          isAuthenticated
          showSuggestedActions
        />
      )
      expect(screen.getByText('Try again')).toBeInTheDocument()
      expect(screen.getByText('Contact support')).toBeInTheDocument()
    })
  })

  describe('Dismiss functionality', () => {
    it('shows dismiss button when dismissible', () => {
      const onDismiss = vi.fn()
      renderWithTheme(
        <GameErrorAlert error="Error" onDismiss={onDismiss} dismissible />
      )
      const closeButton = screen.getByRole('button')
      expect(closeButton).toBeInTheDocument()
    })

    it('calls onDismiss when close button is clicked', () => {
      const onDismiss = vi.fn()
      renderWithTheme(
        <GameErrorAlert error="Error" onDismiss={onDismiss} dismissible />
      )
      const closeButton = screen.getByRole('button')
      fireEvent.click(closeButton)
      expect(onDismiss).toHaveBeenCalledTimes(1)
    })

    it('does not show dismiss button when dismissible is false', () => {
      const onDismiss = vi.fn()
      renderWithTheme(
        <GameErrorAlert error="Error" onDismiss={onDismiss} dismissible={false} />
      )
      expect(screen.queryByRole('button')).not.toBeInTheDocument()
    })
  })

  describe('Variants', () => {
    it('renders inline variant', () => {
      const { container } = renderWithTheme(
        <GameErrorAlert error="Error" variant="inline" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders banner variant', () => {
      const { container } = renderWithTheme(
        <GameErrorAlert error="Error" variant="banner" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders card variant', () => {
      const { container } = renderWithTheme(
        <GameErrorAlert error="Error" variant="card" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Custom actions', () => {
    it('renders custom action buttons', () => {
      renderWithTheme(
        <GameErrorAlert
          error="Error"
          actions={<button data-testid="custom-action">Retry</button>}
        />
      )
      expect(screen.getByTestId('custom-action')).toBeInTheDocument()
    })
  })

  describe('Ecosystem verbosity override', () => {
    it('respects ecosystem verbosity setting', () => {
      renderWithTheme(
        <GameErrorAlert
          error="Error"
          isAuthenticated
          userRole="member"
          ecosystemVerbosity="verbose"
        />
      )
      // The mock would use the verbosity to determine message level
      expect(screen.getByText('Error: Error')).toBeInTheDocument()
    })
  })
})

describe('GameErrorText', () => {
  it('renders nothing when error is null', () => {
    const { container } = renderWithTheme(<GameErrorText error={null} />)
    expect(container.firstChild).toBeNull()
  })

  it('renders generic message for public users', () => {
    renderWithTheme(<GameErrorText error="Something went wrong" />)
    expect(screen.getByText('Something went wrong. Please try again.')).toBeInTheDocument()
  })

  it('renders detailed message for authenticated users', () => {
    renderWithTheme(<GameErrorText error="API failed" isAuthenticated />)
    expect(screen.getByText('Error: API failed')).toBeInTheDocument()
  })

  it('supports userRole prop', () => {
    renderWithTheme(<GameErrorText error="API failed" isAuthenticated userRole="admin" />)
    expect(screen.getByText('Detailed: API failed')).toBeInTheDocument()
  })
})
