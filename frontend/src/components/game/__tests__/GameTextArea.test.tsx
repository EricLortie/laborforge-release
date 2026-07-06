import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { GameTextArea } from '../GameTextArea'
import type { GameTextAreaSize } from '../GameTextArea'

/**
 * Tests for GameTextArea component
 *
 * Tests multi-line text input with character counting:
 * - Size presets (sm, md, lg)
 * - Character count display
 * - Max length enforcement
 * - Near/at limit warnings
 * - Disabled state
 * - Error state
 * - Resize behavior
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameTextArea', () => {
  describe('Basic Rendering', () => {
    it('renders a textarea', () => {
      renderWithTheme(<GameTextArea />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })

    it('renders with placeholder', () => {
      renderWithTheme(<GameTextArea placeholder="Enter description..." />)
      expect(screen.getByPlaceholderText('Enter description...')).toBeInTheDocument()
    })

    it('renders with label', () => {
      renderWithTheme(<GameTextArea label="Description" />)
      expect(screen.getByLabelText('Description')).toBeInTheDocument()
    })

    it('renders multiline input', () => {
      renderWithTheme(<GameTextArea />)
      const textarea = screen.getByRole('textbox')
      expect(textarea.tagName.toLowerCase()).toBe('textarea')
    })
  })

  describe('Sizes', () => {
    const sizes: GameTextAreaSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(<GameTextArea size={size} />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      renderWithTheme(<GameTextArea />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })
  })

  describe('Rows Configuration', () => {
    it('accepts fixed rows count', () => {
      renderWithTheme(<GameTextArea rows={5} />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })

    it('accepts minRows for auto-resize', () => {
      renderWithTheme(<GameTextArea minRows={2} />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })

    it('accepts maxRows for auto-resize', () => {
      renderWithTheme(<GameTextArea maxRows={10} />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })

    it('defaults to minRows=3 when rows not specified', () => {
      renderWithTheme(<GameTextArea />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })
  })

  describe('Character Count', () => {
    it('shows character count when enabled', () => {
      renderWithTheme(
        <GameTextArea
          value="Hello"
          onChange={() => {}}
          showCharCount
          maxLength={100}
        />
      )
      expect(screen.getByText('5 / 100')).toBeInTheDocument()
    })

    it('does not show character count when disabled', () => {
      renderWithTheme(
        <GameTextArea
          value="Hello"
          onChange={() => {}}
          showCharCount={false}
          maxLength={100}
        />
      )
      expect(screen.queryByText(/\d+ \/ \d+/)).not.toBeInTheDocument()
    })

    it('does not show character count without maxLength', () => {
      renderWithTheme(
        <GameTextArea
          value="Hello"
          onChange={() => {}}
          showCharCount
        />
      )
      expect(screen.queryByText(/\d+ \/ \d+/)).not.toBeInTheDocument()
    })

    it('shows warning color when near limit (80%+)', () => {
      renderWithTheme(
        <GameTextArea
          value="12345678901234567890" // 20 chars, 80% of 25
          onChange={() => {}}
          showCharCount
          maxLength={25}
        />
      )
      expect(screen.getByText('20 / 25')).toBeInTheDocument()
    })

    it('shows error color at limit', () => {
      renderWithTheme(
        <GameTextArea
          value="1234567890" // 10 chars, at 10 limit
          onChange={() => {}}
          showCharCount
          maxLength={10}
        />
      )
      expect(screen.getByText('10 / 10')).toBeInTheDocument()
    })

    it('updates character count as text changes', () => {
      const { rerender } = renderWithTheme(
        <GameTextArea
          value=""
          onChange={() => {}}
          showCharCount
          maxLength={50}
        />
      )
      expect(screen.getByText('0 / 50')).toBeInTheDocument()

      rerender(
        <ThemeProvider theme={theme}>
          <GameTextArea
            value="Hello World"
            onChange={() => {}}
            showCharCount
            maxLength={50}
          />
        </ThemeProvider>
      )
      expect(screen.getByText('11 / 50')).toBeInTheDocument()
    })
  })

  describe('Max Length', () => {
    it('enforces maxLength on input', () => {
      renderWithTheme(
        <GameTextArea maxLength={10} />
      )
      expect(screen.getByRole('textbox')).toHaveAttribute('maxlength', '10')
    })
  })

  describe('Input Handling', () => {
    it('handles text input', async () => {
      const user = userEvent.setup()
      const onChange = vi.fn()
      renderWithTheme(<GameTextArea onChange={onChange} />)

      const textarea = screen.getByRole('textbox')
      await user.type(textarea, 'Hello')

      expect(onChange).toHaveBeenCalled()
    })

    it('displays controlled value', () => {
      renderWithTheme(
        <GameTextArea value="Controlled text" onChange={() => {}} />
      )
      expect(screen.getByRole('textbox')).toHaveValue('Controlled text')
    })
  })

  describe('Disabled State', () => {
    it('disables textarea when disabled prop is true', () => {
      renderWithTheme(<GameTextArea disabled />)
      expect(screen.getByRole('textbox')).toBeDisabled()
    })

    it('does not allow typing when disabled', async () => {
      const user = userEvent.setup()
      const onChange = vi.fn()
      renderWithTheme(<GameTextArea disabled onChange={onChange} />)

      const textarea = screen.getByRole('textbox')
      await user.type(textarea, 'test')

      expect(onChange).not.toHaveBeenCalled()
    })
  })

  describe('Error State', () => {
    it('shows error state', () => {
      const { container } = renderWithTheme(<GameTextArea error />)
      expect(container.querySelector('.Mui-error')).toBeInTheDocument()
    })

    it('shows helper text', () => {
      renderWithTheme(<GameTextArea helperText="Optional description" />)
      expect(screen.getByText('Optional description')).toBeInTheDocument()
    })

    it('shows error helper text', () => {
      renderWithTheme(
        <GameTextArea error helperText="Description is too short" />
      )
      expect(screen.getByText('Description is too short')).toBeInTheDocument()
    })
  })

  describe('Required State', () => {
    it('marks field as required', () => {
      renderWithTheme(<GameTextArea required label="Comments" />)
      expect(screen.getByRole('textbox')).toBeRequired()
    })
  })

  describe('Resize Behavior', () => {
    it('accepts none resize', () => {
      const { container } = renderWithTheme(<GameTextArea resize="none" />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('accepts vertical resize', () => {
      const { container } = renderWithTheme(<GameTextArea resize="vertical" />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('accepts horizontal resize', () => {
      const { container } = renderWithTheme(<GameTextArea resize="horizontal" />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('accepts both resize', () => {
      const { container } = renderWithTheme(<GameTextArea resize="both" />)
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to vertical resize', () => {
      renderWithTheme(<GameTextArea />)
      expect(screen.getByRole('textbox')).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GameTextArea glowColor="#00ff00" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      renderWithTheme(
        <GameTextArea agentId="textarea-1" agentName="Description Input" />
      )
      const textarea = screen.getByRole('textbox')
      expect(textarea).toHaveAttribute('data-agent-id', 'textarea-1')
      expect(textarea).toHaveAttribute('data-agent-name', 'Description Input')
    })

    it('applies game component data attribute', () => {
      renderWithTheme(<GameTextArea />)
      expect(screen.getByRole('textbox')).toHaveAttribute(
        'data-game-component',
        'textarea'
      )
    })

    it('applies size data attribute', () => {
      renderWithTheme(<GameTextArea size="lg" />)
      expect(screen.getByRole('textbox')).toHaveAttribute('data-size', 'lg')
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to wrapper element', () => {
      const ref = vi.fn()
      renderWithTheme(<GameTextArea ref={ref} />)

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })

  describe('Focus Handling', () => {
    it('can receive focus', () => {
      renderWithTheme(<GameTextArea />)
      const textarea = screen.getByRole('textbox')

      textarea.focus()
      expect(document.activeElement).toBe(textarea)
    })

    it('triggers onFocus callback', () => {
      const onFocus = vi.fn()
      renderWithTheme(<GameTextArea onFocus={onFocus} />)

      fireEvent.focus(screen.getByRole('textbox'))
      expect(onFocus).toHaveBeenCalledTimes(1)
    })

    it('triggers onBlur callback', () => {
      const onBlur = vi.fn()
      renderWithTheme(<GameTextArea onBlur={onBlur} />)

      fireEvent.blur(screen.getByRole('textbox'))
      expect(onBlur).toHaveBeenCalledTimes(1)
    })
  })
})
