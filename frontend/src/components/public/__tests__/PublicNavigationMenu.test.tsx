import React from 'react'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { PublicMenu } from '../PublicNavigationMenu'
import { PUBLIC_NAV_SECTION_IDS, buildPublicNavSections } from '../publicNavigationConfig'

let mockAuthenticated = false
vi.mock('../../SessionManager', () => ({
  useSession: () => ({ isAuthenticated: mockAuthenticated }),
}))

vi.mock('../../layout/CollapsibleSidebar', () => ({
  useSidebarContext: () => ({ collapsed: false }),
}))

const renderMenu = (initialPath = '/discover') =>
  render(
    <MemoryRouter initialEntries={[initialPath]}>
      <PublicMenu />
    </MemoryRouter>,
  )

describe('PublicMenu', () => {
  beforeEach(() => {
    mockAuthenticated = false
    localStorage.removeItem('public-menu-state')
  })

  it('renders every configured section title', () => {
    renderMenu()
    for (const section of buildPublicNavSections('/discover/agents')) {
      expect(screen.getByText(section.title)).toBeInTheDocument()
    }
  })

  it('registers all section ids for stale-state healing', () => {
    // A persisted id from a previous taxonomy must be discarded on mount
    // (otherwise route auto-open stays suppressed forever).
    localStorage.setItem('public-menu-state', 'section-that-never-existed')
    renderMenu()
    expect(localStorage.getItem('public-menu-state')).not.toBe('section-that-never-existed')
    expect(PUBLIC_NAV_SECTION_IDS).toEqual(
      buildPublicNavSections('/discover/agents').map((s) => s.id),
    )
  })
})
