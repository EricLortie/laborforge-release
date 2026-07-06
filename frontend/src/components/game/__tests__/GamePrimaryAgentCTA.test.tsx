import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen, fireEvent } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { GamePrimaryAgentCTA } from '../GamePrimaryAgentCTA'

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const baseAgent = {
  name: 'Buddy Botslopolous',
  slug: 'buddy-botslopolous',
  avatarUrl: null,
  role: null,
  personaQuote: "I'm Eric's interceptor — try me first.",
}

describe('GamePrimaryAgentCTA', () => {
  describe('Voice-default-when-configured contract', () => {
    it('renders Voice as the primary button when voice is available', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          voice={{ available: true, onStart: vi.fn() }}
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.getByRole('button', { name: /voice chat/i })).toBeInTheDocument()
      // Text chat still visible as the secondary, but smaller weight.
      expect(screen.getByRole('button', { name: /text chat/i })).toBeInTheDocument()
    })

    it('hides Voice and uses "Chat now" as the only button when voice is unavailable', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          voice={{ available: false, onStart: vi.fn() }}
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.queryByRole('button', { name: /voice chat/i })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: /chat now/i })).toBeInTheDocument()
    })

    it('hides Voice and uses "Chat now" when voice prop is omitted entirely', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.queryByRole('button', { name: /voice chat/i })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: /chat now/i })).toBeInTheDocument()
    })
  })

  describe('Click handlers', () => {
    it('invokes voice.onStart when Voice is clicked', () => {
      const onVoice = vi.fn()
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          voice={{ available: true, onStart: onVoice }}
          text={{ onStart: vi.fn() }}
        />,
      )
      fireEvent.click(screen.getByRole('button', { name: /voice chat/i }))
      expect(onVoice).toHaveBeenCalledOnce()
    })

    it('invokes text.onStart when Text chat is clicked', () => {
      const onText = vi.fn()
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          voice={{ available: true, onStart: vi.fn() }}
          text={{ onStart: onText }}
        />,
      )
      fireEvent.click(screen.getByRole('button', { name: /text chat/i }))
      expect(onText).toHaveBeenCalledOnce()
    })
  })

  describe('Title generation', () => {
    it('uses the agent name as the default title', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.getByRole('heading', { level: 2, name: 'Buddy Botslopolous' })).toBeInTheDocument()
    })

    it('uses the agent role as the eyebrow when provided', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={{ ...baseAgent, role: 'Curator' }}
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.getByText('Curator')).toBeInTheDocument()
      expect(screen.getByRole('heading', { level: 2, name: 'Buddy Botslopolous' })).toBeInTheDocument()
    })

    it('honours an explicit title override', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={{ ...baseAgent, role: 'Curator' }}
          title="Ask the librarian"
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.getByText('Ask the librarian')).toBeInTheDocument()
      expect(screen.queryByRole('heading', { level: 2, name: 'Buddy Botslopolous' })).not.toBeInTheDocument()
    })

    it('honours an explicit eyebrow override', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={{ ...baseAgent, role: 'Curator' }}
          eyebrow="Primary agent"
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.getByText('Primary agent')).toBeInTheDocument()
      expect(screen.queryByText('Curator')).not.toBeInTheDocument()
    })
  })

  describe('Persona quote', () => {
    it('renders the agent personaQuote in the description slot', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.getByText("I'm Eric's interceptor — try me first.")).toBeInTheDocument()
    })

    it('omits the description when personaQuote is missing', () => {
      const { container } = renderWithTheme(
        <GamePrimaryAgentCTA
          agent={{ ...baseAgent, personaQuote: null }}
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(container.textContent).not.toContain("I'm Eric's interceptor")
    })
  })

  describe('Avatar fallback', () => {
    it('renders initials in the avatar when avatarUrl is missing', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={{ ...baseAgent, avatarUrl: null }}
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.getByText('BB')).toBeInTheDocument()
    })

    it('falls back to the first two letters when name is a single word', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={{ ...baseAgent, name: 'Athenaeum' }}
          text={{ onStart: vi.fn() }}
        />,
      )
      expect(screen.getByText('AT')).toBeInTheDocument()
    })
  })

  describe('Degraded state', () => {
    it('keeps the text-chat button clickable when degraded is set', () => {
      const onText = vi.fn()
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          text={{ onStart: onText }}
          degraded={{ title: 'Chat paused (system)' }}
        />,
      )
      const button = screen.getByRole('button', { name: /chat now/i })
      fireEvent.click(button)
      expect(onText).toHaveBeenCalledOnce()
    })

    it('renders the degraded notice strip below the action row', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          text={{ onStart: vi.fn() }}
          degraded={{ title: 'Chat paused (system)' }}
        />,
      )
      expect(
        screen.getByRole('button', { name: 'Expand notice: Chat paused (system)' }),
      ).toBeInTheDocument()
    })
  })

  describe('Chat-unavailable state', () => {
    it('renders no clickable chat or voice button when chatUnavailable is set', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          voice={{ available: true, onStart: vi.fn() }}
          text={{ onStart: vi.fn() }}
          chatUnavailable={{ reason: 'Chat is unavailable right now.' }}
        />,
      )
      expect(screen.queryByRole('button', { name: /chat now/i })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /text chat/i })).not.toBeInTheDocument()
      expect(screen.queryByRole('button', { name: /voice chat/i })).not.toBeInTheDocument()
    })

    it('still shows the agent identity and a "Chat unavailable" notice', () => {
      renderWithTheme(
        <GamePrimaryAgentCTA
          agent={baseAgent}
          text={{ onStart: vi.fn() }}
          chatUnavailable={{ reason: 'Chat is unavailable right now.' }}
        />,
      )
      expect(
        screen.getByRole('heading', { level: 2, name: 'Buddy Botslopolous' }),
      ).toBeInTheDocument()
      // The "Chat unavailable" notice strip is shown in place of the buttons.
      expect(screen.getByText('Chat unavailable')).toBeInTheDocument()
    })
  })
})
