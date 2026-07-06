import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { EntityHealthDetail } from '../EntityHealthDetail'
import type { EntityHealthIssue, EntityHealthScope } from '../EntityHealthDetail'

/**
 * Tests for EntityHealthDetail (Phase 6.6).
 *
 * Covers:
 * - All three scopes render
 * - Header shows title + severity pill
 * - Active issues render with their severity + summary
 * - Per-issue recovery action callback fires
 * - Empty issues list renders the empty-state label
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const scopes: EntityHealthScope[] = ['platform', 'ecosystem', 'agent']

describe('EntityHealthDetail', () => {
  describe('Scope', () => {
    it.each(scopes)('renders %s scope with data attribute', (scope) => {
      const { container } = renderWithTheme(
        <EntityHealthDetail scope={scope} title="Test" severity="healthy" />,
      )
      const root = container.querySelector('[data-game-component="entity-health-detail"]')
      expect(root).toHaveAttribute('data-scope', scope)
    })
  })

  describe('Header', () => {
    it('renders title and subtitle', () => {
      renderWithTheme(
        <EntityHealthDetail
          scope="agent"
          title="Test Agent"
          subtitle="agent-slug"
          severity="degraded"
        />,
      )
      expect(screen.getByText('Test Agent')).toBeInTheDocument()
      expect(screen.getByText('agent-slug')).toBeInTheDocument()
    })

    it('renders a StatusPill matching the entity severity', () => {
      const { container } = renderWithTheme(
        <EntityHealthDetail scope="agent" title="Test" severity="blocked" />,
      )
      const headerPill = container.querySelector(
        '[data-game-component="entity-health-detail"] [data-game-component="status-pill"]',
      )
      expect(headerPill).toHaveAttribute('data-severity', 'blocked')
    })
  })

  describe('Active issues', () => {
    it('renders the empty state when no issues are passed', () => {
      renderWithTheme(
        <EntityHealthDetail
          scope="agent"
          title="Test"
          severity="healthy"
          emptyIssuesLabel="All clear"
        />,
      )
      expect(screen.getByText('All clear')).toBeInTheDocument()
    })

    it('renders one row per issue with its summary', () => {
      const issues: EntityHealthIssue[] = [
        { id: 'i1', summary: 'First issue', severity: 'degraded' },
        { id: 'i2', summary: 'Second issue', severity: 'blocked' },
      ]
      renderWithTheme(
        <EntityHealthDetail
          scope="agent"
          title="Test"
          severity="degraded"
          issues={issues}
        />,
      )
      expect(screen.getByText('First issue')).toBeInTheDocument()
      expect(screen.getByText('Second issue')).toBeInTheDocument()
    })

    it('fires per-issue recovery action callback', () => {
      const onRecovery = vi.fn()
      const issues: EntityHealthIssue[] = [
        {
          id: 'i1',
          summary: 'Open breaker',
          severity: 'blocked',
          recoveryAction: 'reset_breaker',
          onRecoveryAction: onRecovery,
        },
      ]
      renderWithTheme(
        <EntityHealthDetail
          scope="ecosystem"
          title="Acme"
          severity="blocked"
          issues={issues}
        />,
      )
      fireEvent.click(screen.getByText('Reset breaker'))
      expect(onRecovery).toHaveBeenCalledTimes(1)
    })
  })

  describe('Top-level recovery actions', () => {
    it('renders top-level actions and fires their callbacks', () => {
      const onSync = vi.fn()
      renderWithTheme(
        <EntityHealthDetail
          scope="platform"
          title="Platform"
          severity="degraded"
          topLevelActions={[{ action: 'run_sync', onClick: onSync }]}
        />,
      )
      fireEvent.click(screen.getByText('Run sync'))
      expect(onSync).toHaveBeenCalledTimes(1)
    })
  })

  describe('Timeline', () => {
    it('renders a state-history section when timeline items are provided', () => {
      renderWithTheme(
        <EntityHealthDetail
          scope="agent"
          title="Test"
          severity="healthy"
          timeline={[
            { state: 'healthy', started_at: '2026-05-17T12:00:00Z' },
          ]}
        />,
      )
      expect(screen.getByText('State history')).toBeInTheDocument()
    })

    it('does not render state-history when timeline is empty', () => {
      renderWithTheme(
        <EntityHealthDetail
          scope="agent"
          title="Test"
          severity="healthy"
          timeline={[]}
        />,
      )
      expect(screen.queryByText('State history')).not.toBeInTheDocument()
    })
  })
})
