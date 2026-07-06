import React from 'react'
import { renderHook } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { usePublicMobileNavItems } from '../publicMobileNavItems'
import { PUBLIC_MOBILE_DOCK_COUNT } from '../publicNavigationConfig'

let mockAuthenticated = false
vi.mock('../../SessionManager', () => ({
  useSession: () => ({ isAuthenticated: mockAuthenticated }),
}))

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <MemoryRouter initialEntries={['/discover']}>{children}</MemoryRouter>
)

/**
 * Dock contract (independent of the exact taxonomy):
 *   - exactly PUBLIC_MOBILE_DOCK_COUNT (4) nav groups + 1 centered Chat action,
 *     laid out 2 | Chat | 2 — a hard layout invariant, not a maximum
 *   - auth-only entries are hidden from anonymous visitors
 *   - every group navigates somewhere (no empty fly-ups)
 */
describe('usePublicMobileNavItems', () => {
  beforeEach(() => {
    mockAuthenticated = false
  })

  it('splices a single primary Chat action into the center of the dock', () => {
    const { result } = renderHook(() => usePublicMobileNavItems(), { wrapper })

    const primaries = result.current.filter((group) => group.isPrimaryAction)
    expect(primaries).toHaveLength(1)
    expect(primaries[0].groupKey).toBe('chat')
    expect(result.current.indexOf(primaries[0])).toBe(
      Math.floor((result.current.length - 1) / 2),
    )
  })

  it('renders exactly 4 nav groups with Chat dead center (2 | Chat | 2)', () => {
    const { result } = renderHook(() => usePublicMobileNavItems(), { wrapper })

    const navGroups = result.current.filter((group) => !group.isPrimaryAction)
    const primaries = result.current.filter((group) => group.isPrimaryAction)

    // Exactly four nav groups + one Chat — never fewer (off-center Chat) nor
    // more (dock overflow). This is the launch-critical button-placement rule.
    expect(navGroups).toHaveLength(PUBLIC_MOBILE_DOCK_COUNT)
    expect(primaries).toHaveLength(1)
    expect(result.current).toHaveLength(PUBLIC_MOBILE_DOCK_COUNT + 1)

    // Chat sits dead center: equal nav groups on each side.
    const chatIndex = result.current.findIndex((group) => group.isPrimaryAction)
    const groupsBefore = chatIndex
    const groupsAfter = result.current.length - chatIndex - 1
    expect(groupsBefore).toBe(PUBLIC_MOBILE_DOCK_COUNT / 2)
    expect(groupsAfter).toBe(PUBLIC_MOBILE_DOCK_COUNT / 2)
  })

  it('folds Library into the Explore dock group', () => {
    const { result } = renderHook(() => usePublicMobileNavItems(), { wrapper })

    expect(result.current.map((group) => group.groupKey)).toEqual([
      'explore',
      'work',
      'chat',
      'community',
      'platform',
    ])

    const explore = result.current.find((group) => group.groupKey === 'explore')
    const exploreTexts = explore?.items.map((item) => item.text) ?? []
    expect(exploreTexts).toContain('Ecosystems')
    expect(exploreTexts).toContain('Content')
    expect(exploreTexts).toContain('Images')
  })

  it('hides auth-only entries from anonymous visitors and shows them when signed in', () => {
    const { result: anonymous } = renderHook(() => usePublicMobileNavItems(), { wrapper })
    const anonymousTexts = anonymous.current.flatMap((group) =>
      group.items.map((item) => item.text),
    )
    expect(anonymousTexts).not.toContain('Following')

    mockAuthenticated = true
    const { result: signedIn } = renderHook(() => usePublicMobileNavItems(), { wrapper })
    const signedInTexts = signedIn.current.flatMap((group) =>
      group.items.map((item) => item.text),
    )
    expect(signedInTexts).toContain('Following')
  })

  it('gives every group at least one item with a routable path', () => {
    const { result } = renderHook(() => usePublicMobileNavItems(), { wrapper })
    for (const group of result.current) {
      expect(group.items.length).toBeGreaterThan(0)
      for (const item of group.items) {
        expect(item.path.startsWith('/')).toBe(true)
      }
    }
  })
})
