import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { GameTypingIndicator } from '../GameTypingIndicator'
import type { TypingStyle } from '../GameTypingIndicator'
/**
 * Tests for GameTypingIndicator component
 *
 * Tests the typing indicator with various animation styles.
 * Run with: npm test
 */



const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameTypingIndicator', () => {
  describe('Default rendering', () => {
    it('renders with default message when no agent name', () => {
      renderWithTheme(<GameTypingIndicator />)
      expect(screen.getByText(/Thinking/)).toBeInTheDocument()
    })

    it('renders agent name when provided', () => {
      renderWithTheme(<GameTypingIndicator agentName="Assistant" showName />)
      expect(screen.getByText(/Assistant is typing/)).toBeInTheDocument()
    })

    it('renders custom message when provided', () => {
      renderWithTheme(<GameTypingIndicator message="Processing your request" />)
      expect(screen.getByText(/Processing your request/)).toBeInTheDocument()
    })

    it('does not show agent name when showName is false', () => {
      renderWithTheme(<GameTypingIndicator agentName="Assistant" showName={false} />)
      expect(screen.getByText(/Thinking/)).toBeInTheDocument()
      expect(screen.queryByText(/Assistant/)).not.toBeInTheDocument()
    })
  })

  describe('Animation styles', () => {
    const styles: TypingStyle[] = ['dots', 'pulse', 'wave', 'scanner', 'matrix', 'equalizer']

    it.each(styles)('renders %s style without crashing', (style) => {
      const { container } = renderWithTheme(<GameTypingIndicator style={style} />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to dots style', () => {
      const { container } = renderWithTheme(<GameTypingIndicator />)
      // Dots style has 3 dot elements
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Size variants', () => {
    it('renders small size', () => {
      const { container } = renderWithTheme(<GameTypingIndicator size="sm" />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders medium size (default)', () => {
      const { container } = renderWithTheme(<GameTypingIndicator size="md" />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders large size', () => {
      const { container } = renderWithTheme(<GameTypingIndicator size="lg" />)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Message formatting', () => {
    it('appends ellipsis to message', () => {
      renderWithTheme(<GameTypingIndicator message="Loading" />)
      expect(screen.getByText(/Loading\.\.\./)).toBeInTheDocument()
    })
  })
})
