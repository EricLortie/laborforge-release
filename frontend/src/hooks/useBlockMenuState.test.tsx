import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import type { ReactNode } from 'react'
import { useBlockMenuState } from './useBlockMenuState'

/**
 * Persistence contract:
 *   - toggle stores the section id itself (a regression once stored a functional
 *     updater's source text, which blocked section auto-open on every later visit)
 *   - toggling the open section closed clears the stored value
 *   - a valid stored id is restored on mount
 *   - corrupt stored values are discarded and removed (self-heal)
 */
describe('useBlockMenuState persistence', () => {
  const STORAGE_KEY = 'test-menu-state'

  const wrapper = ({ children }: { children: ReactNode }) => (
    <MemoryRouter>{children}</MemoryRouter>
  )

  const renderMenuState = () =>
    renderHook(() => useBlockMenuState({ persist: true, storageKey: STORAGE_KEY }), { wrapper })

  afterEach(() => {
    localStorage.removeItem(STORAGE_KEY)
  })

  it('persists the section id when a section is toggled open', () => {
    const { result } = renderMenuState()

    act(() => result.current.toggle('explore'))

    expect(result.current.openSection).toBe('explore')
    expect(localStorage.getItem(STORAGE_KEY)).toBe('explore')
  })

  it('clears the stored value when the open section is toggled closed', () => {
    const { result } = renderMenuState()

    act(() => result.current.toggle('explore'))
    act(() => result.current.toggle('explore'))

    expect(result.current.openSection).toBeNull()
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it('switches the stored value when a different section is toggled', () => {
    const { result } = renderMenuState()

    act(() => result.current.toggle('explore'))
    act(() => result.current.toggle('learn'))

    expect(result.current.openSection).toBe('learn')
    expect(localStorage.getItem(STORAGE_KEY)).toBe('learn')
  })

  it('restores a valid stored section id on mount', () => {
    localStorage.setItem(STORAGE_KEY, 'community')

    const { result } = renderMenuState()

    expect(result.current.openSection).toBe('community')
  })

  it('discards and removes corrupt stored values on mount', () => {
    localStorage.setItem(STORAGE_KEY, '(prev) => prev === sectionId ? null : sectionId')

    const { result } = renderMenuState()

    expect(result.current.openSection).toBeNull()
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it('discards and removes a stored id the current menu no longer defines', () => {
    localStorage.setItem(STORAGE_KEY, 'learn')

    const { result } = renderHook(
      () =>
        useBlockMenuState({
          persist: true,
          storageKey: STORAGE_KEY,
          validSectionIds: ['explore', 'library', 'work'],
        }),
      { wrapper },
    )

    expect(result.current.openSection).toBeNull()
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull()
  })

  it('restores a stored id that is in validSectionIds', () => {
    localStorage.setItem(STORAGE_KEY, 'library')

    const { result } = renderHook(
      () =>
        useBlockMenuState({
          persist: true,
          storageKey: STORAGE_KEY,
          validSectionIds: ['explore', 'library', 'work'],
        }),
      { wrapper },
    )

    expect(result.current.openSection).toBe('library')
  })
})
