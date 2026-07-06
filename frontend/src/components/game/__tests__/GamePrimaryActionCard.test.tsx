import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen, fireEvent } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { GamePrimaryActionCard } from '../GamePrimaryActionCard'

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GamePrimaryActionCard', () => {
  it('renders eyebrow, title, description, and primary action', () => {
    renderWithTheme(
      <GamePrimaryActionCard
        eyebrow="Talk to"
        title="The Curator"
        description="A short pull-quote."
        primaryAction={<button type="button">Chat now</button>}
      />,
    )

    expect(screen.getByText('Talk to')).toBeInTheDocument()
    expect(screen.getByText('The Curator')).toBeInTheDocument()
    expect(screen.getByText('A short pull-quote.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Chat now' })).toBeInTheDocument()
  })

  it('renders the secondary action when provided', () => {
    renderWithTheme(
      <GamePrimaryActionCard
        title="Talk"
        primaryAction={<button type="button">Voice chat</button>}
        secondaryAction={<button type="button">Text chat</button>}
      />,
    )
    expect(screen.getByRole('button', { name: 'Voice chat' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Text chat' })).toBeInTheDocument()
  })

  it('renders the live-session link with href + accessible label', () => {
    renderWithTheme(
      <GamePrimaryActionCard
        title="Talk"
        primaryAction={<button type="button">Chat</button>}
        liveSession={{ label: 'Watch live · 2 in conversation', href: '/some/live/url' }}
      />,
    )
    const link = screen.getByRole('link', { name: 'Watch live · 2 in conversation' })
    expect(link).toBeInTheDocument()
    expect(link).toHaveAttribute('href', '/some/live/url')
  })

  it('keeps the primary action visible when degraded is set', () => {
    renderWithTheme(
      <GamePrimaryActionCard
        title="Talk"
        primaryAction={<button type="button">Chat now</button>}
        degraded={{ title: 'Chat paused (system)' }}
      />,
    )
    // Button still renders (NOT replaced by the warning).
    expect(screen.getByRole('button', { name: 'Chat now' })).toBeInTheDocument()
    // GameNotice collapsed strip uses an "Expand notice: …" button label.
    expect(
      screen.getByRole('button', { name: 'Expand notice: Chat paused (system)' }),
    ).toBeInTheDocument()
  })

  it('does not render an avatar wrapper when no avatar is passed', () => {
    const { container } = renderWithTheme(
      <GamePrimaryActionCard
        title="Talk"
        primaryAction={<button type="button">Chat</button>}
      />,
    )
    // No img tag because no avatar was supplied.
    expect(container.querySelector('img')).toBeNull()
  })

  it('renders an avatar slot when supplied', () => {
    renderWithTheme(
      <GamePrimaryActionCard
        avatar={<span data-testid="avatar">A</span>}
        title="Talk"
        primaryAction={<button type="button">Chat</button>}
      />,
    )
    expect(screen.getByTestId('avatar')).toBeInTheDocument()
  })

  it('emits data-game-component for agent targeting', () => {
    const { container } = renderWithTheme(
      <GamePrimaryActionCard
        title="Talk"
        primaryAction={<button type="button">Chat</button>}
        agentId="primary-cta"
        agentSection="ecosystem-hero"
      />,
    )
    const card = container.querySelector('[data-game-component="primary-action-card"]')
    expect(card).not.toBeNull()
  })

  it('invokes the live-session onClick when provided', () => {
    const onClick = vi.fn((event) => event.preventDefault())
    renderWithTheme(
      <GamePrimaryActionCard
        title="Talk"
        primaryAction={<button type="button">Chat</button>}
        liveSession={{ label: 'Watch live', href: '#', onClick }}
      />,
    )
    fireEvent.click(screen.getByRole('link', { name: 'Watch live' }))
    expect(onClick).toHaveBeenCalled()
  })
})
