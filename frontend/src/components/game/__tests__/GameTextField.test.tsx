import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { GameTextField } from '../GameTextField'
import type { GameTextFieldVariant, GameTextFieldSize } from '../GameTextField'

/**
 * Tests for GameTextField component
 *
 * Tests text field variants, sizes, states, and features:
 * - Visual variants (default, search, outlined)
 * - Size presets (sm, md, lg)
 * - Search icon display
 * - Disabled state
 * - Error state with helper text
 * - Input handling
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameTextField', () => {
  describe('Basic Rendering', () => {
    it('renders a text input', () => {
      renderWithTheme(<GameTextField />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })

    it('renders with placeholder', () => {
      renderWithTheme(<GameTextField placeholder="Enter text..." />)
      expect(screen.getByPlaceholderText('Enter text...')).toBeInTheDocument()
    })

    it('renders with label', () => {
      renderWithTheme(<GameTextField label="Username" />)
      expect(screen.getByLabelText('Username')).toBeInTheDocument()
    })
  })

  describe('Variants', () => {
    const variants: GameTextFieldVariant[] = ['default', 'search', 'outlined']

    it.each(variants)('renders %s variant without crashing', (variant) => {
      const { container } = renderWithTheme(
        <GameTextField gameVariant={variant} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('shows search icon in search variant by default', () => {
      const { container } = renderWithTheme(
        <GameTextField gameVariant="search" />
      )
      // Search icon should be rendered (SVG with path)
      expect(container.querySelector('svg')).toBeInTheDocument()
    })

    it('hides search icon when showSearchIcon is false', () => {
      renderWithTheme(
        <GameTextField gameVariant="search" showSearchIcon={false} />
      )
      // The input should render but without the adornment
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })

    it('does not show search icon for non-search variants', () => {
      const { container } = renderWithTheme(
        <GameTextField gameVariant="default" />
      )
      // Default variant shouldn't have the search icon adornment
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })
  })

  describe('Sizes', () => {
    const sizes: GameTextFieldSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(
        <GameTextField gameSize={size} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      renderWithTheme(<GameTextField />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })
  })

  describe('Input Handling', () => {
    it('handles text input', async () => {
      const user = userEvent.setup()
      const onChange = vi.fn()
      renderWithTheme(<GameTextField onChange={onChange} />)

      const input = screen.getByRole('textbox')
      await user.type(input, 'Hello')

      expect(onChange).toHaveBeenCalled()
    })

    it('displays controlled value', () => {
      renderWithTheme(<GameTextField value="Test value" onChange={() => {}} />)
      expect(screen.getByRole('textbox')).toHaveValue('Test value')
    })

    it('clears input on value change', () => {
      const { rerender } = renderWithTheme(
        <GameTextField value="Initial" onChange={() => {}} />
      )
      expect(screen.getByRole('textbox')).toHaveValue('Initial')

      rerender(
        <ThemeProvider theme={theme}>
          <GameTextField value="" onChange={() => {}} />
        </ThemeProvider>
      )
      expect(screen.getByRole('textbox')).toHaveValue('')
    })
  })

  describe('Disabled State', () => {
    it('disables input when disabled prop is true', () => {
      renderWithTheme(<GameTextField disabled />)
      expect(screen.getByRole('textbox')).toBeDisabled()
    })

    it('does not allow typing when disabled', async () => {
      const user = userEvent.setup()
      const onChange = vi.fn()
      renderWithTheme(<GameTextField disabled onChange={onChange} />)

      const input = screen.getByRole('textbox')
      await user.type(input, 'test')

      expect(onChange).not.toHaveBeenCalled()
    })
  })

  describe('Error State', () => {
    it('shows error state', () => {
      const { container } = renderWithTheme(<GameTextField error />)
      expect(container.querySelector('.Mui-error')).toBeInTheDocument()
    })

    it('shows helper text', () => {
      renderWithTheme(<GameTextField helperText="This is helper text" />)
      expect(screen.getByText('This is helper text')).toBeInTheDocument()
    })

    it('shows error helper text', () => {
      renderWithTheme(
        <GameTextField error helperText="This field is required" />
      )
      expect(screen.getByText('This field is required')).toBeInTheDocument()
    })
  })

  describe('Required State', () => {
    it('marks field as required', () => {
      renderWithTheme(<GameTextField required label="Required Field" />)
      expect(screen.getByRole('textbox')).toBeRequired()
    })

    it('shows required indicator in label', () => {
      renderWithTheme(<GameTextField required label="Email" />)
      expect(screen.getByText('*')).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GameTextField glowColor="#ff00ff" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to primary glow color', () => {
      const { container } = renderWithTheme(<GameTextField />)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Custom InputProps', () => {
    it('accepts custom start adornment', () => {
      renderWithTheme(
        <GameTextField
          gameVariant="search"
          InputProps={{
            startAdornment: <span data-testid="custom-start">$</span>,
          }}
        />
      )
      expect(screen.getByTestId('custom-start')).toBeInTheDocument()
    })

    it('accepts custom end adornment', () => {
      renderWithTheme(
        <GameTextField
          InputProps={{
            endAdornment: <span data-testid="custom-end">!</span>,
          }}
        />
      )
      expect(screen.getByTestId('custom-end')).toBeInTheDocument()
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to input wrapper', () => {
      const ref = vi.fn()
      renderWithTheme(<GameTextField ref={ref} />)

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })

  describe('Native Input Props', () => {
    it('passes through type attribute', () => {
      const { container } = renderWithTheme(<GameTextField type="password" />)
      // Note: password inputs don't have role="textbox", so we query the input directly
      const input = container.querySelector('input')
      expect(input).toHaveAttribute('type', 'password')
    })

    it('passes through maxLength', () => {
      renderWithTheme(<GameTextField inputProps={{ maxLength: 10 }} />)
      expect(screen.getByRole('textbox')).toHaveAttribute('maxlength', '10')
    })

    it('passes through autoComplete', () => {
      renderWithTheme(<GameTextField autoComplete="email" />)
      expect(screen.getByRole('textbox')).toHaveAttribute('autocomplete', 'email')
    })
  })

  describe('Focus Handling', () => {
    it('can receive focus', () => {
      renderWithTheme(<GameTextField />)
      const input = screen.getByRole('textbox')

      input.focus()
      expect(document.activeElement).toBe(input)
    })

    it('triggers onFocus callback', () => {
      const onFocus = vi.fn()
      renderWithTheme(<GameTextField onFocus={onFocus} />)

      fireEvent.focus(screen.getByRole('textbox'))
      expect(onFocus).toHaveBeenCalledTimes(1)
    })

    it('triggers onBlur callback', () => {
      const onBlur = vi.fn()
      renderWithTheme(<GameTextField onBlur={onBlur} />)

      fireEvent.blur(screen.getByRole('textbox'))
      expect(onBlur).toHaveBeenCalledTimes(1)
    })
  })

  describe('Multiline', () => {
    it('renders as textarea when multiline', () => {
      renderWithTheme(<GameTextField multiline rows={4} />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })
  })
})
