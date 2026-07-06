import { afterEach, describe, expect, it } from 'vitest'

import { useUpdatesStore } from '../updatesStore'

afterEach(() => {
  useUpdatesStore.setState({ isOpen: false })
})

describe('updatesStore', () => {
  it('starts closed', () => {
    expect(useUpdatesStore.getState().isOpen).toBe(false)
  })

  it('open() and close() flip isOpen', () => {
    useUpdatesStore.getState().open()
    expect(useUpdatesStore.getState().isOpen).toBe(true)
    useUpdatesStore.getState().close()
    expect(useUpdatesStore.getState().isOpen).toBe(false)
  })

  it('toggle() inverts isOpen', () => {
    useUpdatesStore.getState().toggle()
    expect(useUpdatesStore.getState().isOpen).toBe(true)
    useUpdatesStore.getState().toggle()
    expect(useUpdatesStore.getState().isOpen).toBe(false)
  })
})
