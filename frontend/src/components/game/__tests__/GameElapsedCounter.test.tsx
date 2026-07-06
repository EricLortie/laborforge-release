import React from 'react'
import { render } from '@testing-library/react'
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { GameElapsedCounter } from '../GameElapsedCounter'

const getTimer = () =>
  document.querySelector('[data-game-component="elapsed-counter"]') as HTMLElement | null

describe('GameElapsedCounter', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('stays hidden until revealAfterMs but is always rendered (space reserved)', () => {
    render(<GameElapsedCounter revealAfterMs={5000} />)

    const el = getTimer()
    // Always in the DOM — it reserves space via visibility, it is not unmounted
    // or display:none'd, so revealing it later cannot shift the layout.
    expect(el).not.toBeNull()
    expect(el!.getAttribute('aria-hidden')).toBe('true')
    expect(el!).toHaveStyle({ visibility: 'hidden' })
    expect(el!).not.toHaveStyle({ display: 'none' })

    act(() => {
      vi.advanceTimersByTime(5000)
    })

    expect(getTimer()!.getAttribute('aria-hidden')).toBe('false')
    expect(getTimer()!).toHaveStyle({ visibility: 'visible' })
  })

  it('counts up and formats as m:ss', () => {
    render(<GameElapsedCounter revealAfterMs={0} />)
    expect(getTimer()).toHaveTextContent('0:00')

    act(() => {
      vi.advanceTimersByTime(7000)
    })
    expect(getTimer()).toHaveTextContent('0:07')

    act(() => {
      vi.advanceTimersByTime(60000)
    })
    expect(getTimer()).toHaveTextContent('1:07')
  })

  it('renders an optional label', () => {
    render(<GameElapsedCounter revealAfterMs={0} label="Working" />)
    expect(getTimer()).toHaveTextContent('Working')
    expect(getTimer()).toHaveTextContent('0:00')
  })
})
