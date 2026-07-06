import { beforeEach, describe, expect, it } from 'vitest'

import {
  clearRecentEcosystems,
  getRecentEcosystems,
  recordRecentEcosystem,
} from './recentEcosystems'

describe('recentEcosystems', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it('records and returns a recent ecosystem', () => {
    recordRecentEcosystem({ slug: 'brand', name: 'LaborForge', logo_url: null })
    const recents = getRecentEcosystems()
    expect(recents).toHaveLength(1)
    expect(recents[0].slug).toBe('brand')
    expect(recents[0].name).toBe('LaborForge')
    expect(typeof recents[0].lastUsedAt).toBe('number')
  })

  it('dedupes by slug and moves the latest to the front', () => {
    recordRecentEcosystem({ slug: 'admin', name: 'Admin' })
    recordRecentEcosystem({ slug: 'brand', name: 'Brand' })
    recordRecentEcosystem({ slug: 'admin', name: 'Admin (again)' })
    const recents = getRecentEcosystems()
    expect(recents.map((r) => r.slug)).toEqual(['admin', 'brand'])
    expect(recents[0].name).toBe('Admin (again)')
  })

  it('caps the list at 6 most-recent', () => {
    for (let i = 0; i < 10; i++) {
      recordRecentEcosystem({ slug: `eco-${i}`, name: `Eco ${i}` })
    }
    const recents = getRecentEcosystems()
    expect(recents).toHaveLength(6)
    // Most recent first → eco-9 leads
    expect(recents[0].slug).toBe('eco-9')
  })

  it('ignores entries with no slug', () => {
    recordRecentEcosystem({ slug: '', name: 'Nope' })
    expect(getRecentEcosystems()).toHaveLength(0)
  })

  it('returns [] on malformed storage (fails soft)', () => {
    localStorage.setItem('lf.recentEcosystems.v1', '{not json')
    expect(getRecentEcosystems()).toEqual([])
  })

  it('clears recents', () => {
    recordRecentEcosystem({ slug: 'brand', name: 'Brand' })
    clearRecentEcosystems()
    expect(getRecentEcosystems()).toHaveLength(0)
  })
})
