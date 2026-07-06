import { describe, expect, it, vi } from 'vitest'
import type React from 'react'
import { keyboardClickable } from '../a11y'

function keyEvent(key: string, options: { sameTarget?: boolean } = {}): React.KeyboardEvent {
  const node = {} as EventTarget
  return {
    key,
    target: node,
    currentTarget: options.sameTarget === false ? ({} as EventTarget) : node,
    preventDefault: vi.fn(),
  } as unknown as React.KeyboardEvent
}

describe('keyboardClickable', () => {
  it('exposes button semantics (role + focusability)', () => {
    const props = keyboardClickable(() => {})
    expect(props.role).toBe('button')
    expect(props.tabIndex).toBe(0)
  })

  it('activates on Enter and Space and prevents default scrolling', () => {
    const activate = vi.fn()
    const { onKeyDown } = keyboardClickable(activate)

    const enter = keyEvent('Enter')
    onKeyDown(enter)
    expect(activate).toHaveBeenCalledTimes(1)
    expect(enter.preventDefault).toHaveBeenCalled()

    const space = keyEvent(' ')
    onKeyDown(space)
    expect(activate).toHaveBeenCalledTimes(2)
    expect(space.preventDefault).toHaveBeenCalled()
  })

  it('ignores non-activation keys', () => {
    const activate = vi.fn()
    const { onKeyDown } = keyboardClickable(activate)
    onKeyDown(keyEvent('a'))
    onKeyDown(keyEvent('Tab'))
    onKeyDown(keyEvent('ArrowDown'))
    expect(activate).not.toHaveBeenCalled()
  })

  it('ignores activation that bubbled up from a nested control', () => {
    const activate = vi.fn()
    const { onKeyDown } = keyboardClickable(activate)
    // e.g. Enter pressed on a nested button/link inside the clickable container
    onKeyDown(keyEvent('Enter', { sameTarget: false }))
    expect(activate).not.toHaveBeenCalled()
  })
})
