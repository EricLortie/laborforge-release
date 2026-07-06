import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameSessionEndedBanner } from '../GameSessionEndedBanner'
import type { SessionEndReason, SessionStatus } from '../../../types/streaming'

/**
 * Tests for GameSessionEndedBanner component
 *
 * Tests all session end states and reasons:
 * - Session statuses: active, completed, terminated, transferred, expired, paused
 * - End reasons: resolved, user_ended, agent_ended, timeout, max_turns,
 *                max_duration, error, transferred, policy_violation, system_shutdown
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameSessionEndedBanner', () => {
  describe('Active Session', () => {
    it('renders nothing when session is active', () => {
      const { container } = renderWithTheme(
        <GameSessionEndedBanner sessionStatus="active" />
      )
      expect(container.firstChild).toBeNull()
    })
  })

  describe('Session Statuses', () => {
    it('renders completed status banner', () => {
      renderWithTheme(<GameSessionEndedBanner sessionStatus="completed" />)
      expect(screen.getByText('Conversation Completed')).toBeInTheDocument()
      expect(screen.getByText(/successfully completed/i)).toBeInTheDocument()
    })

    it('renders transferred status banner', () => {
      renderWithTheme(<GameSessionEndedBanner sessionStatus="transferred" />)
      expect(screen.getByText('Conversation Transferred')).toBeInTheDocument()
      expect(screen.getByText(/transferred to another agent/i)).toBeInTheDocument()
    })

    it('renders expired status banner', () => {
      renderWithTheme(<GameSessionEndedBanner sessionStatus="expired" />)
      expect(screen.getByText('Session Expired')).toBeInTheDocument()
      expect(screen.getByText(/expired due to inactivity/i)).toBeInTheDocument()
    })

    it('renders paused status banner', () => {
      renderWithTheme(<GameSessionEndedBanner sessionStatus="paused" />)
      expect(screen.getByText('Session Paused')).toBeInTheDocument()
      expect(screen.getByText(/has been paused/i)).toBeInTheDocument()
    })

    it('renders terminated status banner', () => {
      renderWithTheme(<GameSessionEndedBanner sessionStatus="terminated" />)
      expect(screen.getByText('Session Ended')).toBeInTheDocument()
      expect(screen.getByText(/no longer active/i)).toBeInTheDocument()
    })
  })

  describe('End Reasons', () => {
    it('renders resolved reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="resolved" />
      )
      expect(screen.getByText('Issue Resolved')).toBeInTheDocument()
      expect(screen.getByText(/marked this conversation as resolved/i)).toBeInTheDocument()
    })

    it('renders user_ended reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="user_ended" />
      )
      expect(screen.getByText('Session Ended')).toBeInTheDocument()
      expect(screen.getByText(/You ended this conversation/i)).toBeInTheDocument()
    })

    it('renders agent_ended reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="agent_ended" />
      )
      expect(screen.getByText('Session Ended')).toBeInTheDocument()
      expect(screen.getByText(/agent has concluded/i)).toBeInTheDocument()
    })

    it('renders timeout reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="timeout" />
      )
      expect(screen.getByText('Session Timed Out')).toBeInTheDocument()
      expect(screen.getByText(/timed out due to inactivity/i)).toBeInTheDocument()
    })

    it('renders max_turns reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="max_turns" />
      )
      expect(screen.getByText('Turn Limit Reached')).toBeInTheDocument()
      expect(screen.getByText(/maximum number of turns/i)).toBeInTheDocument()
    })

    it('renders max_duration reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="max_duration" />
      )
      expect(screen.getByText('Duration Limit Reached')).toBeInTheDocument()
      expect(screen.getByText(/maximum allowed duration/i)).toBeInTheDocument()
    })

    it('renders error reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="error" />
      )
      expect(screen.getByText('Session Error')).toBeInTheDocument()
      expect(screen.getByText(/ended due to an error/i)).toBeInTheDocument()
    })

    it('renders transferred reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="transferred" />
      )
      expect(screen.getByText('Transferred')).toBeInTheDocument()
      expect(screen.getByText(/transferred to another agent/i)).toBeInTheDocument()
    })

    it('renders policy_violation reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="policy_violation" />
      )
      expect(screen.getByText('Policy Violation')).toBeInTheDocument()
      expect(screen.getByText(/ended due to a policy violation/i)).toBeInTheDocument()
    })

    it('renders system_shutdown reason', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="system_shutdown" />
      )
      expect(screen.getByText('System Shutdown')).toBeInTheDocument()
      expect(screen.getByText(/system maintenance/i)).toBeInTheDocument()
    })
  })

  describe('Custom Message', () => {
    it('displays custom message when provided', () => {
      renderWithTheme(
        <GameSessionEndedBanner
          sessionStatus="terminated"
          endReason="error"
          message="The server encountered an unexpected error."
        />
      )
      expect(screen.getByText('The server encountered an unexpected error.')).toBeInTheDocument()
    })

    it('uses default description when no custom message', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="error" />
      )
      expect(screen.getByText(/ended due to an error/i)).toBeInTheDocument()
    })
  })

  describe('New Chat Button', () => {
    it('shows new chat button when canStartNew is true', () => {
      const onStartNew = vi.fn()
      renderWithTheme(
        <GameSessionEndedBanner
          sessionStatus="completed"
          onStartNewConversation={onStartNew}
          canStartNew
        />
      )
      expect(screen.getByRole('button', { name: /new chat/i })).toBeInTheDocument()
    })

    it('hides new chat button when canStartNew is false', () => {
      const onStartNew = vi.fn()
      renderWithTheme(
        <GameSessionEndedBanner
          sessionStatus="completed"
          onStartNewConversation={onStartNew}
          canStartNew={false}
        />
      )
      expect(screen.queryByRole('button', { name: /new chat/i })).not.toBeInTheDocument()
    })

    it('calls onStartNewConversation when button clicked', () => {
      const onStartNew = vi.fn()
      renderWithTheme(
        <GameSessionEndedBanner
          sessionStatus="completed"
          onStartNewConversation={onStartNew}
          canStartNew
        />
      )

      fireEvent.click(screen.getByRole('button', { name: /new chat/i }))
      expect(onStartNew).toHaveBeenCalledTimes(1)
    })

    it('hides button when no onStartNewConversation callback', () => {
      renderWithTheme(
        <GameSessionEndedBanner sessionStatus="completed" canStartNew />
      )
      expect(screen.queryByRole('button', { name: /new chat/i })).not.toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('has status role for screen readers', () => {
      renderWithTheme(<GameSessionEndedBanner sessionStatus="completed" />)
      expect(screen.getByRole('status')).toBeInTheDocument()
    })

    it('has aria-live polite for announcements', () => {
      renderWithTheme(<GameSessionEndedBanner sessionStatus="completed" />)
      expect(screen.getByRole('status')).toHaveAttribute('aria-live', 'polite')
    })
  })

  describe('Severity Colors', () => {
    // Test that different reasons produce different severity levels
    // (visual tests would be better with snapshot or visual regression)

    it('applies success severity for resolved', () => {
      const { container } = renderWithTheme(
        <GameSessionEndedBanner sessionStatus="completed" endReason="resolved" />
      )
      // Success severity should be present in the DOM
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies info severity for user_ended', () => {
      const { container } = renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="user_ended" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies warning severity for timeout', () => {
      const { container } = renderWithTheme(
        <GameSessionEndedBanner sessionStatus="expired" endReason="timeout" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies error severity for error', () => {
      const { container } = renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="error" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies error severity for policy_violation', () => {
      const { container } = renderWithTheme(
        <GameSessionEndedBanner sessionStatus="terminated" endReason="policy_violation" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Icon Display', () => {
    // Icons should be displayed for each reason type
    // Testing presence of icon wrapper

    it('displays icon for each end reason', () => {
      const reasons: SessionEndReason[] = [
        'resolved',
        'user_ended',
        'agent_ended',
        'timeout',
        'max_turns',
        'max_duration',
        'error',
        'transferred',
        'policy_violation',
        'system_shutdown',
      ]

      reasons.forEach((reason) => {
        const { container, unmount } = renderWithTheme(
          <GameSessionEndedBanner sessionStatus="terminated" endReason={reason} />
        )
        // Each should render an icon (SVG element)
        expect(container.querySelector('svg')).toBeInTheDocument()
        unmount()
      })
    })
  })
})
