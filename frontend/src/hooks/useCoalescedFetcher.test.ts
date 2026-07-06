import { renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { useCoalescedFetcher } from './useCoalescedFetcher'

/**
 * The hook collapses a burst of duplicate refresh calls into at most
 * two fetcher invocations (one leading + one trailing if anything fires
 * while the leading is in flight).
 */
describe('useCoalescedFetcher', () => {
  it('runs the fetcher exactly once for a single call', async () => {
    const fetcher = vi.fn().mockResolvedValue(undefined)
    const { result } = renderHook(() => useCoalescedFetcher(fetcher))
    await result.current()
    expect(fetcher).toHaveBeenCalledTimes(1)
  })

  it('collapses N rapid calls during a slow fetch into at most 2 invocations', async () => {
    let resolveFirst!: () => void
    const firstPromise = new Promise<void>((resolve) => {
      resolveFirst = resolve
    })

    const fetcher = vi
      .fn()
      .mockReturnValueOnce(firstPromise)
      .mockResolvedValue(undefined)

    const { result } = renderHook(() => useCoalescedFetcher(fetcher))

    // Fire 5 calls before the first fetcher settles.
    const promises = [
      result.current(),
      result.current(),
      result.current(),
      result.current(),
      result.current(),
    ]
    expect(fetcher).toHaveBeenCalledTimes(1)

    resolveFirst()
    await Promise.all(promises)

    // Leading call + exactly one trailing call = 2.
    expect(fetcher).toHaveBeenCalledTimes(2)
  })

  it('returns a stable callable across renders', () => {
    const fetcher = vi.fn().mockResolvedValue(undefined)
    const { result, rerender } = renderHook(({ f }: { f: () => Promise<void> }) => useCoalescedFetcher(f), {
      initialProps: { f: fetcher },
    })
    const first = result.current
    rerender({ f: vi.fn().mockResolvedValue(undefined) })
    expect(result.current).toBe(first)
  })

  it('still picks up the latest fetcher on the next invocation', async () => {
    const a = vi.fn().mockResolvedValue(undefined)
    const b = vi.fn().mockResolvedValue(undefined)

    const { result, rerender } = renderHook(
      ({ f }: { f: () => Promise<void> }) => useCoalescedFetcher(f),
      { initialProps: { f: a } },
    )

    await result.current()
    expect(a).toHaveBeenCalledTimes(1)

    rerender({ f: b })
    await result.current()
    expect(b).toHaveBeenCalledTimes(1)
  })

  it('clears the in-flight flag even when the fetcher rejects', async () => {
    const fetcher = vi
      .fn()
      .mockRejectedValueOnce(new Error('boom'))
      .mockResolvedValue(undefined)

    const { result } = renderHook(() => useCoalescedFetcher(fetcher))

    await expect(result.current()).rejects.toThrow('boom')

    // The next call should not be swallowed as "in flight".
    await result.current()
    expect(fetcher).toHaveBeenCalledTimes(2)
  })
})
