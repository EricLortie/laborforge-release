import React from 'react'
import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { GameStatsGrid } from '../GameStatsGrid'

const tiles = (n: number) =>
  Array.from({ length: n }, (_, i) => (
    <div key={i} data-testid="tile">
      {i}
    </div>
  ))

describe('GameStatsGrid', () => {
  it('renders all children (grid mode, default)', () => {
    const { container } = render(<GameStatsGrid>{tiles(7)}</GameStatsGrid>)
    expect(screen.getAllByTestId('tile')).toHaveLength(7)
    const root = container.querySelector('[data-game-component="stats-grid"]')
    // Default is NOT balanced — preserves behavior for existing dashboard consumers.
    expect(root?.getAttribute('data-balanced')).toBeNull()
  })

  it('marks balanced layout and renders every tile for an awkward (prime) count', () => {
    // 13 is the count that left the landing stats bar ragged (5/5/3). Balanced
    // layout must still render all 13 and flag itself for the even-columns contract.
    const { container } = render(
      <GameStatsGrid balanced columns={{ xs: 2, sm: 3, md: 5 }}>
        {tiles(13)}
      </GameStatsGrid>,
    )
    const root = container.querySelector('[data-game-component="stats-grid"]')
    expect(root).not.toBeNull()
    expect(root?.getAttribute('data-balanced')).toBe('true')
    expect(screen.getAllByTestId('tile')).toHaveLength(13)
  })

  it('exposes a labelled group for accessibility', () => {
    render(
      <GameStatsGrid balanced columns={{ xs: 2 }} agentName="Platform statistics">
        {tiles(2)}
      </GameStatsGrid>,
    )
    expect(
      screen.getByRole('group', { name: 'Platform statistics' }),
    ).toBeInTheDocument()
  })
})
