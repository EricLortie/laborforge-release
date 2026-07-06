import { renderHook, act } from '@testing-library/react'
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import { useComposerDraft, clearComposerDraft } from '../useComposerDraft'

describe('useComposerDraft', () => {
  beforeEach(() => {
    localStorage.clear()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('restores a saved draft into an empty composer on mount', () => {
    localStorage.setItem('lf:composer-draft:42', 'saved draft')
    const setValue = vi.fn()
    renderHook(() => useComposerDraft(42, '', setValue))
    expect(setValue).toHaveBeenCalledWith('saved draft')
  })

  it('does not overwrite a composer the user is already typing in', () => {
    localStorage.setItem('lf:composer-draft:42', 'saved draft')
    const setValue = vi.fn()
    renderHook(() => useComposerDraft(42, 'already typing', setValue))
    expect(setValue).not.toHaveBeenCalled()
  })

  it('keys drafts per conversation (new vs a specific id)', () => {
    localStorage.setItem('lf:composer-draft:new', 'unsent new-chat draft')
    const setValue = vi.fn()
    renderHook(() => useComposerDraft(null, '', setValue))
    expect(setValue).toHaveBeenCalledWith('unsent new-chat draft')
  })

  it('persists the draft (debounced) and clears it when emptied on send', () => {
    vi.useFakeTimers()
    const setValue = vi.fn()
    const { rerender } = renderHook(({ v }) => useComposerDraft(7, v, setValue), {
      initialProps: { v: 'hello' },
    })
    act(() => {
      vi.advanceTimersByTime(500)
    })
    expect(localStorage.getItem('lf:composer-draft:7')).toBe('hello')

    rerender({ v: '' })
    act(() => {
      vi.advanceTimersByTime(500)
    })
    expect(localStorage.getItem('lf:composer-draft:7')).toBeNull()
  })

  it('clearComposerDraft removes the stored draft', () => {
    localStorage.setItem('lf:composer-draft:9', 'x')
    clearComposerDraft(9)
    expect(localStorage.getItem('lf:composer-draft:9')).toBeNull()
  })
})
