import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

import { UpdatesPanel } from '../UpdatesPanel'

// --- Mocks (paths relative to THIS test file) ---------------------------
let mockEco: { id: number; slug: string } | undefined
vi.mock('../../EcosystemProvider', () => ({
  useOptionalEcosystem: () => mockEco,
}))

let mockNotices: any
const dismissSpy = vi.fn()
vi.mock('../../../hooks/useNotices', () => ({
  useNotices: (opts: any) => {
    lastUseNoticesOpts = opts
    return { notices: mockNotices, dismissNotice: dismissSpy }
  },
}))
let lastUseNoticesOpts: any

vi.mock('../../notifications/EcosystemGroupedNotifications', () => ({
  EcosystemGroupedNotifications: () => <div data-testid="grouped-cross-eco" />,
}))
vi.mock('../../layout/SidebarNotificationsList', () => ({
  SidebarNotificationsList: () => <div data-testid="single-eco-list" />,
}))

const theme = createTheme({ palette: { mode: 'dark' } })
function renderPanel() {
  return render(
    <ThemeProvider theme={theme}>
      <UpdatesPanel onClose={vi.fn()} />
    </ThemeProvider>,
  )
}

function notice(over: Partial<any> = {}) {
  return {
    id: 1, ecosystem_id: null, title: 'Notice', message: 'Body',
    severity: 'info', is_dismissable: true, is_platform_wide: true,
    action_url: null, action_label: null, ...over,
  }
}

beforeAll(() => {
  if (!window.matchMedia) {
    window.matchMedia = vi.fn().mockImplementation((q: string) => ({
      matches: false, media: q, onchange: null,
      addListener: vi.fn(), removeListener: vi.fn(),
      addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn(),
    })) as any
  }
})

afterEach(() => {
  dismissSpy.mockReset()
  mockNotices = []
  mockEco = undefined
})

describe('UpdatesPanel', () => {
  it('platform level: shows the cross-ecosystem grouped notifications', () => {
    mockEco = undefined
    mockNotices = []
    renderPanel()
    expect(screen.getByTestId('grouped-cross-eco')).toBeInTheDocument()
    expect(screen.queryByTestId('single-eco-list')).not.toBeInTheDocument()
    // notices fetched platform-only (ecosystemId null)
    expect(lastUseNoticesOpts.ecosystemId).toBeNull()
  })

  it('ecosystem level: shows the single-ecosystem notifications list', () => {
    mockEco = { id: 7, slug: 'admin' }
    mockNotices = []
    renderPanel()
    expect(screen.getByTestId('single-eco-list')).toBeInTheDocument()
    expect(screen.queryByTestId('grouped-cross-eco')).not.toBeInTheDocument()
    // notices fetched for the context ecosystem (platform + eco cascade)
    expect(lastUseNoticesOpts.ecosystemId).toBe(7)
  })

  it('renders notices and pins platform-wide above ecosystem-scoped', () => {
    mockEco = { id: 7, slug: 'admin' }
    mockNotices = [
      notice({ id: 1, title: 'Eco notice', is_platform_wide: false }),
      notice({ id: 2, title: 'Platform notice', is_platform_wide: true }),
    ]
    renderPanel()
    const titles = screen.getAllByText(/notice/i).map((el) => el.textContent)
    const platformIdx = titles.findIndex((t) => t === 'Platform notice')
    const ecoIdx = titles.findIndex((t) => t === 'Eco notice')
    expect(platformIdx).toBeGreaterThanOrEqual(0)
    expect(platformIdx).toBeLessThan(ecoIdx) // platform pinned first
  })

  it('dismiss button calls dismissNotice with the id', () => {
    mockEco = undefined
    mockNotices = [notice({ id: 42, is_dismissable: true })]
    renderPanel()
    fireEvent.click(screen.getByLabelText('Dismiss notice'))
    expect(dismissSpy).toHaveBeenCalledWith(42)
  })

  it('omits the dismiss button for non-dismissable notices', () => {
    mockEco = undefined
    mockNotices = [notice({ id: 9, is_dismissable: false })]
    renderPanel()
    expect(screen.queryByLabelText('Dismiss notice')).not.toBeInTheDocument()
  })

  it('hides the notices section when there are none', () => {
    mockEco = undefined
    mockNotices = []
    renderPanel()
    expect(screen.queryByText('Notices')).not.toBeInTheDocument()
  })
})
