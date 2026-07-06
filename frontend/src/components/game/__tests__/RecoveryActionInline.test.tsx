import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { RecoveryActionInline } from '../RecoveryActionInline'
import type { RecoveryActionKey } from '../RecoveryActionInline'

/**
 * Tests for RecoveryActionInline (Phase 6.6).
 *
 * Each known action key resolves to a default label + icon + variant; this
 * test pins those defaults so the operator-facing vocabulary stays stable.
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const actionDefaults: Array<[RecoveryActionKey, string]> = [
  ['run_sync', 'Run sync'],
  ['reset_breaker', 'Reset breaker'],
  ['topup_credits', 'Top up credits'],
  ['reenable', 'Re-enable'],
  ['reconfigure', 'Reconfigure'],
  ['restart', 'Restart'],
  ['clear_cache', 'Clear cache'],
  ['contact_operator', 'Escalate to operator'],
]

describe('RecoveryActionInline', () => {
  describe('Default labels', () => {
    it.each(actionDefaults)('uses the default label for %s', (action, label) => {
      renderWithTheme(<RecoveryActionInline action={action} />)
      expect(screen.getByText(label)).toBeInTheDocument()
    })
  })

  describe('Custom label override', () => {
    it('uses the custom label when provided', () => {
      renderWithTheme(<RecoveryActionInline action="run_sync" label="Catalog sync" />)
      expect(screen.getByText('Catalog sync')).toBeInTheDocument()
    })
  })

  describe('Click handler', () => {
    it('fires onClick when clicked', () => {
      const onClick = vi.fn()
      renderWithTheme(<RecoveryActionInline action="reset_breaker" onClick={onClick} />)
      fireEvent.click(screen.getByText('Reset breaker'))
      expect(onClick).toHaveBeenCalledTimes(1)
    })

    it('does not fire onClick when loading', () => {
      const onClick = vi.fn()
      renderWithTheme(
        <RecoveryActionInline action="reset_breaker" onClick={onClick} loading />,
      )
      // The button itself is disabled while loading; clicking should be a no-op.
      const button = screen.getByRole('button')
      fireEvent.click(button)
      expect(onClick).not.toHaveBeenCalled()
    })

    it('does not fire onClick when disabled', () => {
      const onClick = vi.fn()
      renderWithTheme(
        <RecoveryActionInline action="reset_breaker" onClick={onClick} disabled />,
      )
      fireEvent.click(screen.getByRole('button'))
      expect(onClick).not.toHaveBeenCalled()
    })
  })

  describe('Data attributes', () => {
    it('marks the action key on the rendered element', () => {
      const { container } = renderWithTheme(<RecoveryActionInline action="topup_credits" />)
      const btn = container.querySelector('[data-action="topup_credits"]')
      expect(btn).toBeInTheDocument()
    })
  })
})
