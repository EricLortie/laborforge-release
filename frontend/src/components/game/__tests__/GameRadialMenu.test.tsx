import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { beforeAll, describe, expect, it, vi } from 'vitest'
import { GameRadialMenu } from '../GameRadialMenu'
import type { RadialMenuOption } from '../GameRadialMenu'

/**
 * Tests for GameRadialMenu.
 *
 * Covers: open/closed gating, option rendering, click → onClick + onClose,
 * disabled options, persistent (touch) labels, and nested sub-menus.
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

function makeAnchor(): HTMLElement {
  const el = document.createElement('button')
  document.body.appendChild(el)
  return el
}

beforeAll(() => {
  // jsdom lacks matchMedia, which MUI useMediaQuery needs.
  if (!window.matchMedia) {
    window.matchMedia = vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })) as any
  }
})

const baseOptions: RadialMenuOption[] = [
  { id: 'one', icon: <span>1</span>, label: 'Option one', onClick: vi.fn() },
  { id: 'two', icon: <span>2</span>, label: 'Option two', onClick: vi.fn() },
]

describe('GameRadialMenu', () => {
  it('renders nothing when closed', () => {
    renderWithTheme(
      <GameRadialMenu open={false} onClose={vi.fn()} anchorEl={makeAnchor()} options={baseOptions} />
    )
    expect(screen.queryByTestId('radial-option-one')).not.toBeInTheDocument()
  })

  it('renders nothing without an anchor', () => {
    renderWithTheme(
      <GameRadialMenu open onClose={vi.fn()} anchorEl={null} options={baseOptions} />
    )
    expect(screen.queryByTestId('radial-option-one')).not.toBeInTheDocument()
  })

  it('renders a bubble per option when open', () => {
    renderWithTheme(
      <GameRadialMenu open onClose={vi.fn()} anchorEl={makeAnchor()} options={baseOptions} />
    )
    expect(screen.getByTestId('radial-option-one')).toBeInTheDocument()
    expect(screen.getByTestId('radial-option-two')).toBeInTheDocument()
  })

  it('calls the option onClick and closes when a bubble is clicked', () => {
    const onClick = vi.fn()
    const onClose = vi.fn()
    const options: RadialMenuOption[] = [
      { id: 'go', icon: <span>go</span>, label: 'Go', onClick },
    ]
    renderWithTheme(
      <GameRadialMenu open onClose={onClose} anchorEl={makeAnchor()} options={options} />
    )
    fireEvent.click(screen.getByTestId('radial-option-go'))
    expect(onClick).toHaveBeenCalledTimes(1)
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('does not fire onClick for a disabled option', () => {
    const onClick = vi.fn()
    const onClose = vi.fn()
    const options: RadialMenuOption[] = [
      { id: 'nope', icon: <span>x</span>, label: 'Disabled', onClick, disabled: true },
    ]
    renderWithTheme(
      <GameRadialMenu open onClose={onClose} anchorEl={makeAnchor()} options={options} />
    )
    fireEvent.click(screen.getByTestId('radial-option-nope'))
    expect(onClick).not.toHaveBeenCalled()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('renders persistent labels in always mode', () => {
    renderWithTheme(
      <GameRadialMenu
        open
        onClose={vi.fn()}
        anchorEl={makeAnchor()}
        options={baseOptions}
        labelMode="always"
      />
    )
    // The bubble carries an aria-label; the persistent label adds a visible copy.
    expect(screen.getAllByText('Option one').length).toBeGreaterThan(0)
  })

  it('opens a nested wheel instead of firing onClick for options with subOptions', () => {
    const parentClick = vi.fn()
    const childClick = vi.fn()
    const onClose = vi.fn()
    const options: RadialMenuOption[] = [
      {
        id: 'parent',
        icon: <span>p</span>,
        label: 'Parent',
        onClick: parentClick,
        subOptions: [
          { id: 'child', icon: <span>c</span>, label: 'Child', onClick: childClick },
        ],
      },
    ]
    renderWithTheme(
      <GameRadialMenu open onClose={onClose} anchorEl={makeAnchor()} options={options} />
    )
    fireEvent.click(screen.getByTestId('radial-option-parent'))
    expect(parentClick).not.toHaveBeenCalled()
    expect(onClose).not.toHaveBeenCalled()
    expect(screen.getByTestId('radial-option-child')).toBeInTheDocument()
  })
})
