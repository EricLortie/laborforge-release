import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { GameAvatarWithStatusDot, GameStatusDot } from '../GameStatusDot'
import type { GameStatusDotSize, GameStatusDotTone } from '../GameStatusDot'

/**
 * Tests for GameStatusDot — the generic status-dot primitive.
 *
 * Covers tone (shared GameBadge severity palette), size, pulse, label/tooltip,
 * and the GameAvatarWithStatusDot overlay wrapper.
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const tones: GameStatusDotTone[] = ['primary', 'success', 'warning', 'error', 'info', 'neutral']
const sizes: GameStatusDotSize[] = ['xs', 'sm', 'md', 'lg']

describe('GameStatusDot', () => {
  it('renders a status-dot with default md size', () => {
    const { container } = renderWithTheme(<GameStatusDot tone="success" />)
    const dot = container.querySelector('[data-game-component="status-dot"]')
    expect(dot).toBeInTheDocument()
    expect(dot).toHaveAttribute('data-size', 'md')
    expect(dot).toHaveAttribute('role', 'status')
  })

  it.each(tones)('renders %s tone and exposes it as a data attribute', (tone) => {
    const { container } = renderWithTheme(<GameStatusDot tone={tone} />)
    expect(container.querySelector('[data-game-component="status-dot"]')).toHaveAttribute('data-tone', tone)
  })

  it.each(sizes)('renders %s size without crashing', (size) => {
    const { container } = renderWithTheme(<GameStatusDot tone="info" size={size} />)
    expect(container.querySelector('[data-game-component="status-dot"]')).toHaveAttribute('data-size', size)
  })

  it('renders with pulse enabled without crashing', () => {
    const { container } = renderWithTheme(<GameStatusDot tone="success" pulse />)
    expect(container.querySelector('[data-game-component="status-dot"]')).toBeInTheDocument()
  })

  it('uses the label as the accessible name', () => {
    renderWithTheme(<GameStatusDot tone="warning" label="Degraded" />)
    expect(screen.getByRole('status', { name: 'Degraded' })).toBeInTheDocument()
  })

  it('forwards agent instrumentation attributes', () => {
    const { container } = renderWithTheme(
      <GameStatusDot tone="success" agentId="agent-7" agentAction="presence" />,
    )
    const dot = container.querySelector('[data-game-component="status-dot"]')
    expect(dot).toHaveAttribute('data-agent-id', 'agent-7')
    expect(dot).toHaveAttribute('data-agent-action', 'presence')
  })
})

describe('GameAvatarWithStatusDot', () => {
  it('renders children and an overlaid dot when a tone is given', () => {
    const { container } = renderWithTheme(
      <GameAvatarWithStatusDot tone="success" label="Online">
        <span>AV</span>
      </GameAvatarWithStatusDot>,
    )
    expect(screen.getByText('AV')).toBeInTheDocument()
    expect(container.querySelector('[data-game-component="status-dot"]')).toBeInTheDocument()
  })

  it('renders no dot when show is false', () => {
    const { container } = renderWithTheme(
      <GameAvatarWithStatusDot tone="success" show={false}>
        <span>AV</span>
      </GameAvatarWithStatusDot>,
    )
    expect(screen.getByText('AV')).toBeInTheDocument()
    expect(container.querySelector('[data-game-component="status-dot"]')).not.toBeInTheDocument()
  })
})
