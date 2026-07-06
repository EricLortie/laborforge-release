import React from 'react'
import { renderHook } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useAuthenticatedNav } from '../useAuthenticatedNav'
import { AUTH_MOBILE_DOCK_COUNT } from '../../components/layout/authenticatedNavigationConfig'

// Mutable per-test context, mirroring the public nav test's mock style.
let mockRole = 'member'
let mockSuperuser = false
let mockNotif = 0
let mockMsg = 0

vi.mock('../../components/EcosystemProvider', () => ({
  useEcosystem: () => ({ slug: 'acme', userRole: mockRole }),
}))
vi.mock('../../components/SessionManager', () => ({
  useSession: () => ({ user: { is_superuser: mockSuperuser } }),
}))
vi.mock('../../contexts/NotificationsContext', () => ({
  useNotifications: () => ({ unreadCount: mockNotif }),
}))
vi.mock('../../contexts/ConversationsContext', () => ({
  useConversations: () => ({ unreadCount: mockMsg }),
}))
vi.mock('../../stores/globalSearchStore', () => ({
  useGlobalSearchStore: { getState: () => ({ open: vi.fn() }) },
}))

const wrapper = ({ children }: { children: React.ReactNode }) => (
  <MemoryRouter initialEntries={['/ecosystem/acme/dashboard']}>{children}</MemoryRouter>
)

const render = () => renderHook(() => useAuthenticatedNav(), { wrapper }).result

/**
 * The authenticated nav consumes one config through one seam and feeds both
 * renderers. These assert the contract that lets a future dynamic source slot
 * in without breaking layout: the 4-dock mobile invariant, role gating, and
 * live badge resolution.
 */
describe('useAuthenticatedNav', () => {
  beforeEach(() => {
    mockRole = 'member'
    mockSuperuser = false
    mockNotif = 0
    mockMsg = 0
  })

  it('renders exactly 4 mobile dock groups with Chat dead center (2 | Chat | 2)', () => {
    const result = render()
    const { mobileItems } = result.current

    const navGroups = mobileItems.filter((g) => !g.isPrimaryAction)
    const primaries = mobileItems.filter((g) => g.isPrimaryAction)

    expect(navGroups).toHaveLength(AUTH_MOBILE_DOCK_COUNT)
    expect(primaries).toHaveLength(1)
    expect(primaries[0].groupKey).toBe('chat')
    expect(mobileItems).toHaveLength(AUTH_MOBILE_DOCK_COUNT + 1)

    const chatIndex = mobileItems.findIndex((g) => g.isPrimaryAction)
    expect(chatIndex).toBe(AUTH_MOBILE_DOCK_COUNT / 2)
    expect(mobileItems.length - chatIndex - 1).toBe(AUTH_MOBILE_DOCK_COUNT / 2)
    expect(mobileItems.map((g) => g.groupKey)).toEqual([
      'home',
      'forge',
      'chat',
      'plaza',
      'control',
    ])
  })

  it('hides admin/superadmin items from members', () => {
    const result = render()
    const labels = result.current.desktopSections.flatMap((s) =>
      s.items.map((i) => i.label),
    )
    expect(labels).not.toContain('Platform Settings') // superadminOnly
    expect(labels).not.toContain('Theme QA') // superadminOnly
    expect(labels).not.toContain('Workflow Debugger') // adminOnly
    expect(labels).not.toContain('Integrity') // adminOnly
    expect(labels).toContain('Settings') // always visible
  })

  it('shows adminOnly (not superadminOnly) items to ecosystem admins', () => {
    mockRole = 'admin'
    const result = render()
    const labels = result.current.desktopSections.flatMap((s) =>
      s.items.map((i) => i.label),
    )
    expect(labels).toContain('Workflow Debugger') // adminOnly → visible
    expect(labels).toContain('Integrity') // adminOnly → visible
    expect(labels).not.toContain('Platform Settings') // superadminOnly → hidden
  })

  it('shows everything to superusers', () => {
    mockSuperuser = true
    const result = render()
    const labels = result.current.desktopSections.flatMap((s) =>
      s.items.map((i) => i.label),
    )
    expect(labels).toContain('Platform Settings')
    expect(labels).toContain('Theme QA')
    expect(labels).toContain('Workflow Debugger')
  })

  it('keeps the non-route Search entry (action item) in the Home section', () => {
    const result = render()
    const home = result.current.desktopSections.find((s) => s.id === 'home')
    const search = home?.items.find((i) => i.itemKey === 'search')
    expect(search).toBeDefined()
    expect(search?.path).toBeUndefined() // action item, not a route
    expect(typeof search?.onClick).toBe('function')
  })

  it('resolves live badge counts onto utilities, the primary action, and sections', () => {
    mockNotif = 3
    mockMsg = 2
    const result = render()

    expect(result.current.badgeCounts).toEqual({ notifications: 3, messages: 2 })

    const notif = result.current.utilities.find((u) => u.id === 'notifications')
    const msg = result.current.utilities.find((u) => u.id === 'messages')
    expect(notif?.badge).toBe(3)
    expect(msg?.badge).toBe(2)

    // Chat surfaces notifications + messages.
    expect(result.current.primaryAction.badge).toBe(5)

    // Unread counts surface on the sidebar footer quick-access buttons only —
    // not duplicated on the Home section header or Notifications nav tile.
    const home = result.current.desktopSections.find((s) => s.id === 'home')
    expect(home?.badge).toBeUndefined()

    const notificationsItem = home?.items.find((i) => i.itemKey === 'notifications')
    expect(notificationsItem?.badge).toBeUndefined()
  })
})
