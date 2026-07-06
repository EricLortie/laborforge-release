import { renderHook } from '@testing-library/react'
import { useRef } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useHorizontalWheelPassthrough } from './useHorizontalWheelPassthrough'

/**
 * The hook should:
 *   - intercept a predominantly-vertical wheel event, preventDefault, and
 *     manually scroll the window by deltaY,
 *   - leave a predominantly-horizontal wheel event alone (no preventDefault,
 *     no window.scrollBy),
 *   - leave a zero-delta wheel event alone (idle / inertial settle).
 */
describe('useHorizontalWheelPassthrough', () => {
  let el: HTMLDivElement
  let scrollBySpy: ReturnType<typeof vi.spyOn>

  beforeEach(() => {
    el = document.createElement('div')
    document.body.appendChild(el)
    scrollBySpy = vi.spyOn(window, 'scrollBy').mockImplementation(() => undefined)
  })

  afterEach(() => {
    document.body.removeChild(el)
    scrollBySpy.mockRestore()
  })

  function attach() {
    renderHook(() => {
      const ref = useRef<HTMLDivElement>(el)
      useHorizontalWheelPassthrough(ref)
    })
  }

  function fireWheel(deltaX: number, deltaY: number): boolean {
    const event = new WheelEvent('wheel', {
      deltaX,
      deltaY,
      bubbles: true,
      cancelable: true,
    })
    return el.dispatchEvent(event)
  }

  it('intercepts vertical wheel and scrolls the window by deltaY', () => {
    attach()
    const dispatched = fireWheel(0, 120)
    // preventDefault was called → dispatchEvent returns false.
    expect(dispatched).toBe(false)
    expect(scrollBySpy).toHaveBeenCalledWith({ top: 120, behavior: 'auto' })
  })

  it('leaves horizontal wheel alone (no scrollBy)', () => {
    attach()
    const dispatched = fireWheel(120, 0)
    // No preventDefault → dispatchEvent returns true.
    expect(dispatched).toBe(true)
    expect(scrollBySpy).not.toHaveBeenCalled()
  })

  it('passes through diagonal wheel where |dx| > |dy|', () => {
    attach()
    fireWheel(120, 40)
    expect(scrollBySpy).not.toHaveBeenCalled()
  })

  it('intercepts diagonal wheel where |dy| > |dx|', () => {
    attach()
    fireWheel(40, 120)
    expect(scrollBySpy).toHaveBeenCalledWith({ top: 120, behavior: 'auto' })
  })

  it('ignores zero-delta wheel events', () => {
    attach()
    const dispatched = fireWheel(0, 0)
    expect(dispatched).toBe(true)
    expect(scrollBySpy).not.toHaveBeenCalled()
  })

  it('removes the listener on unmount', () => {
    const { unmount } = renderHook(() => {
      const ref = useRef<HTMLDivElement>(el)
      useHorizontalWheelPassthrough(ref)
    })
    unmount()
    fireWheel(0, 120)
    expect(scrollBySpy).not.toHaveBeenCalled()
  })
})
