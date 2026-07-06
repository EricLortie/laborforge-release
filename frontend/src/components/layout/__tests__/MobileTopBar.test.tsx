import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

// --- Mocks (paths relative to THIS test file) ---------------------------
let mockEco: { id: number; slug: string; name?: string } | undefined
vi.mock('../../EcosystemProvider', () => ({ useOptionalEcosystem: () => mockEco }))

let mockUnread = 0
let mockTick = 0
vi.mock('../../../contexts/NotificationsContext', () => ({
  useNotifications: () => ({ unreadCount: mockUnread, criticalEventTick: mockTick }),
}))

let mockNoticeCount = 0
vi.mock('../../../hooks/useNotices', () => ({
  useNotices: () => ({ activeCount: mockNoticeCount }),
}))

let mockCrossTotal = 0
vi.mock('../../../hooks/useCrossEcosystemNotifications', () => ({
  useCrossEcosystemUnreadCount: () => ({ data: { total: mockCrossTotal } }),
}))

vi.mock('../../updates/UpdatesPanel', () => ({ UpdatesPanel: () => <div data-testid="updates-panel" /> }))

import { MobileTopBar } from '../MobileTopBar'
import { useGlobalSearchStore } from '../../../stores/globalSearchStore'
import { useUpdatesStore } from '../../../stores/updatesStore'

function setViewport(isMobile: boolean) {
  window.matchMedia = vi.fn().mockImplementation((q: string) => ({
    matches: isMobile, media: q, onchange: null,
    addListener: vi.fn(), removeListener: vi.fn(),
    addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(),
  })) as any
}

const theme = createTheme({ palette: { mode: 'dark' } })
function renderBar() {
  return render(
    <ThemeProvider theme={theme}>
      <MobileTopBar />
    </ThemeProvider>,
  )
}

afterEach(() => {
  useGlobalSearchStore.setState({ isOpen: false })
  useUpdatesStore.setState({ isOpen: false })
  mockEco = undefined
  mockUnread = 0
  mockNoticeCount = 0
  mockCrossTotal = 0
  mockTick = 0
})

describe('MobileTopBar', () => {
  it('renders nothing on desktop', () => {
    setViewport(false)
    renderBar()
    expect(screen.queryByLabelText('Search')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Updates')).not.toBeInTheDocument()
  })

  it('renders Search and Updates on mobile', () => {
    setViewport(true)
    renderBar()
    expect(screen.getByLabelText('Search')).toBeInTheDocument()
    expect(screen.getByLabelText('Updates')).toBeInTheDocument()
  })

  it('Search opens the command palette', () => {
    setViewport(true)
    renderBar()
    fireEvent.click(screen.getByLabelText('Search'))
    expect(useGlobalSearchStore.getState().isOpen).toBe(true)
  })

  it('Updates opens the sheet', () => {
    setViewport(true)
    renderBar()
    fireEvent.click(screen.getByLabelText('Updates'))
    expect(useUpdatesStore.getState().isOpen).toBe(true)
  })

  it('badge sums notices + notifications at ecosystem level', () => {
    setViewport(true)
    mockEco = { id: 7, slug: 'tenant', name: 'Tenant' }
    mockNoticeCount = 2
    mockUnread = 3
    renderBar()
    expect(screen.getByText('5')).toBeInTheDocument() // 2 notices + 3 unread
  })
})
