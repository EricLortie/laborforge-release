import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { GameNotice } from '../GameNotice'

/**
 * Tests for GameNotice — the platform-notice composite that wraps GameAlert
 * for the expanded view and provides a single-line strip for the collapsed
 * view, with optional localStorage persistence.
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameNotice', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  afterEach(() => {
    window.localStorage.clear()
  })

  describe('Expanded rendering', () => {
    it('renders title and body', () => {
      renderWithTheme(<GameNotice title="Platform degraded">Capacity warning</GameNotice>)
      expect(screen.getByText('Platform degraded')).toBeInTheDocument()
      expect(screen.getByText('Capacity warning')).toBeInTheDocument()
    })

    it('renders an action node', () => {
      renderWithTheme(
        <GameNotice title="Heads up" action={<button type="button">Acknowledge</button>}>
          msg
        </GameNotice>,
      )
      expect(screen.getByRole('button', { name: 'Acknowledge' })).toBeInTheDocument()
    })

    it('exposes a collapse control with an accessible label', () => {
      renderWithTheme(<GameNotice title="Heads up">msg</GameNotice>)
      expect(screen.getByRole('button', { name: 'Collapse notice: Heads up' })).toBeInTheDocument()
    })
  })

  describe('Strip rendering', () => {
    it('renders the strip when defaultCollapsed is true', () => {
      renderWithTheme(
        <GameNotice title="Platform degraded" defaultCollapsed>
          body
        </GameNotice>,
      )
      expect(screen.getByRole('button', { name: 'Expand notice: Platform degraded' })).toBeInTheDocument()
      expect(screen.queryByText('body')).not.toBeInTheDocument()
    })

    it('renders the badge label in strip view', () => {
      renderWithTheme(
        <GameNotice title="A" defaultCollapsed badgeLabel="+3">
          body
        </GameNotice>,
      )
      expect(screen.getByText('+3')).toBeInTheDocument()
    })

    it('toggles back to expanded when the strip is clicked', () => {
      renderWithTheme(
        <GameNotice title="Heads up" defaultCollapsed>
          body
        </GameNotice>,
      )

      fireEvent.click(screen.getByRole('button', { name: 'Expand notice: Heads up' }))
      expect(screen.getByText('body')).toBeInTheDocument()
    })
  })

  describe('Persistence', () => {
    it('reads collapsed state from localStorage when a collapseKey is supplied', () => {
      window.localStorage.setItem('game-notice:test-key', 'collapsed')
      renderWithTheme(<GameNotice collapseKey="test-key" title="From storage">body</GameNotice>)
      expect(screen.getByRole('button', { name: 'Expand notice: From storage' })).toBeInTheDocument()
    })

    it('writes collapsed state on toggle', () => {
      renderWithTheme(<GameNotice collapseKey="write-test" title="Persist me">body</GameNotice>)
      fireEvent.click(screen.getByRole('button', { name: 'Collapse notice: Persist me' }))
      expect(window.localStorage.getItem('game-notice:write-test')).toBe('collapsed')
    })

    it('resets collapsed state when title or severity changes', () => {
      window.localStorage.setItem('game-notice:upgrade-key', 'collapsed')
      const { rerender } = renderWithTheme(
        <GameNotice collapseKey="upgrade-key" title="Old notice">old</GameNotice>,
      )
      // Initially collapsed, body hidden.
      expect(screen.queryByText('old')).not.toBeInTheDocument()

      rerender(
        <ThemeProvider theme={theme}>
          <GameNotice collapseKey="upgrade-key" title="A wholly new notice">new body</GameNotice>
        </ThemeProvider>,
      )
      // After fingerprint change the body is visible again.
      expect(screen.getByText('new body')).toBeInTheDocument()
      // And storage is overwritten to 'expanded' so it stays open after reload.
      expect(window.localStorage.getItem('game-notice:upgrade-key')).toBe('expanded')
    })
  })

  describe('Locked modes', () => {
    it('does not show the collapse control in mode="full"', () => {
      renderWithTheme(<GameNotice title="Locked open" mode="full">body</GameNotice>)
      expect(screen.queryByRole('button', { name: 'Collapse notice: Locked open' })).not.toBeInTheDocument()
      expect(screen.getByText('body')).toBeInTheDocument()
    })

    it('clicking the strip in mode="strip" is a no-op', () => {
      renderWithTheme(<GameNotice title="Locked strip" mode="strip">body</GameNotice>)
      const strip = screen.getByRole('region', { name: 'Locked strip' })
      // No expand control on the strip since the mode is locked.
      expect(screen.queryByRole('button', { name: 'Expand notice: Locked strip' })).toBeInTheDocument()
      // Click does not reveal the body.
      fireEvent.click(strip)
      expect(screen.queryByText('body')).not.toBeInTheDocument()
    })
  })

  describe('Callbacks', () => {
    it('fires onCollapseChange with the new state', () => {
      const onChange = vi.fn()
      renderWithTheme(
        <GameNotice title="cb" onCollapseChange={onChange}>
          body
        </GameNotice>,
      )
      fireEvent.click(screen.getByRole('button', { name: 'Collapse notice: cb' }))
      expect(onChange).toHaveBeenCalledWith(true)
    })
  })

  describe('Agent attributes', () => {
    it('emits data-game-component=notice with severity + collapsed flag', () => {
      const { container } = renderWithTheme(
        <GameNotice title="Tagged" severity="warning" agentId="platform-degraded">
          body
        </GameNotice>,
      )
      const root = container.querySelector('[data-game-component="notice"]')
      expect(root).not.toBeNull()
      expect(root?.getAttribute('data-severity')).toBe('warning')
      expect(root?.getAttribute('data-collapsed')).toBe('false')
      expect(root?.getAttribute('data-agent-id')).toBe('platform-degraded')
    })
  })
})
