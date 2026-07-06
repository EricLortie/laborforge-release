import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useDebouncedSearch } from '../useDebouncedSearch'

describe('useDebouncedSearch', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('updates the input immediately but defers the commit until the delay elapses', () => {
    const commit = vi.fn()
    const { result } = renderHook(() => useDebouncedSearch('', commit, 300))

    act(() => result.current[1]('research'))

    // input reflects the keystroke synchronously
    expect(result.current[0]).toBe('research')
    // but the URL/fetch commit is still pending
    expect(commit).not.toHaveBeenCalled()

    act(() => vi.advanceTimersByTime(300))

    expect(commit).toHaveBeenCalledTimes(1)
    expect(commit).toHaveBeenCalledWith('research')
  })

  it('coalesces rapid input into a single trailing commit', () => {
    const commit = vi.fn()
    const { result } = renderHook(() => useDebouncedSearch('', commit, 300))

    act(() => result.current[1]('r'))
    act(() => vi.advanceTimersByTime(100))
    act(() => result.current[1]('re'))
    act(() => vi.advanceTimersByTime(100))
    act(() => result.current[1]('research'))

    // the latest keystroke restarted the timer — nothing committed yet
    act(() => vi.advanceTimersByTime(299))
    expect(commit).not.toHaveBeenCalled()

    act(() => vi.advanceTimersByTime(1))
    expect(commit).toHaveBeenCalledTimes(1)
    expect(commit).toHaveBeenCalledWith('research')
  })

  it('adopts external committed changes into the input without echoing a commit', () => {
    const commit = vi.fn()
    const { result, rerender } = renderHook(
      ({ committed }) => useDebouncedSearch(committed, commit, 300),
      { initialProps: { committed: 'memory' } },
    )

    expect(result.current[0]).toBe('memory')

    // e.g. the user hits "reset filters" and the URL clears externally
    rerender({ committed: '' })

    expect(result.current[0]).toBe('')
    act(() => vi.advanceTimersByTime(300))
    expect(commit).not.toHaveBeenCalled()
  })

  it('does not commit when the input equals the committed value', () => {
    const commit = vi.fn()
    const { result } = renderHook(() => useDebouncedSearch('memory', commit, 300))

    act(() => result.current[1]('memory'))
    act(() => vi.advanceTimersByTime(300))

    expect(commit).not.toHaveBeenCalled()
  })
})
