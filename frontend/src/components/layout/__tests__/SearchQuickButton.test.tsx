import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest'

// QuickAccessButtons imports the notification/conversation flyouts, which pull
// in react-syntax-highlighter (an ESM/CJS interop landmine under vitest). Stub
// them — SearchQuickButton doesn't use them.
vi.mock('../../notifications/NotificationFlyout', () => ({ NotificationFlyout: () => null }))
vi.mock('../../conversations/ConversationsFlyout', () => ({ ConversationsFlyout: () => null }))

import { SearchQuickButton } from '../QuickAccessButtons'
import { SidebarProvider } from '../CollapsibleSidebar'
import { useGlobalSearchStore } from '../../../stores/globalSearchStore'

const theme = createTheme({ palette: { mode: 'dark' } })

function renderButton(collapsed: boolean) {
  return render(
    <ThemeProvider theme={theme}>
      <SidebarProvider
        value={{ collapsed, isHovering: false, setCollapsed: () => {}, setCollapsedTemporary: () => {} } as any}
      >
        <SearchQuickButton />
      </SidebarProvider>
    </ThemeProvider>,
  )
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
  useGlobalSearchStore.setState({ isOpen: false })
})

describe('SearchQuickButton', () => {
  it('expanded: shows label + ⌘K hint and opens the palette', () => {
    renderButton(false)
    expect(screen.getByText('Search')).toBeInTheDocument()
    expect(screen.getByText('⌘K')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button'))
    expect(useGlobalSearchStore.getState().isOpen).toBe(true)
  })

  it('collapsed: renders an icon button that opens the palette', () => {
    renderButton(true)
    fireEvent.click(screen.getByLabelText('Search'))
    expect(useGlobalSearchStore.getState().isOpen).toBe(true)
  })
})
