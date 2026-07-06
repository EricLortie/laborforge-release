import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { GameSelect } from '../GameSelect'
import type { GameSelectSize, GameSelectOption } from '../GameSelect'

/**
 * Tests for GameSelect component
 *
 * Tests dropdown select functionality:
 * - Size presets (sm, md, lg)
 * - Options rendering
 * - Selection handling
 * - Disabled options
 * - Error state
 * - Required state
 * - Label and helper text
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

const defaultOptions: GameSelectOption[] = [
  { value: 'option1', label: 'Option 1' },
  { value: 'option2', label: 'Option 2' },
  { value: 'option3', label: 'Option 3' },
]

const optionsWithDisabled: GameSelectOption[] = [
  { value: 'active', label: 'Active Option' },
  { value: 'disabled', label: 'Disabled Option', disabled: true },
  { value: 'another', label: 'Another Option' },
]

describe('GameSelect', () => {
  describe('Basic Rendering', () => {
    it('renders a combobox', () => {
      renderWithTheme(
        <GameSelect
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(screen.getByRole('combobox')).toBeInTheDocument()
    })

    it('renders with label', () => {
      renderWithTheme(
        <GameSelect
          label="Choose option"
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(screen.getByLabelText(/choose option/i)).toBeInTheDocument()
    })

    it('renders with placeholder via aria-label', () => {
      renderWithTheme(
        <GameSelect
          ariaLabel="Select an item"
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(screen.getByRole('combobox')).toHaveAttribute(
        'aria-label',
        'Select an item'
      )
    })
  })

  describe('Sizes', () => {
    const sizes: GameSelectSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(
        <GameSelect
          gameSize={size}
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      renderWithTheme(
        <GameSelect
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(screen.getByRole('combobox')).toBeInTheDocument()
    })
  })

  describe('Options', () => {
    it('shows options when clicked', async () => {
      const user = userEvent.setup()
      renderWithTheme(
        <GameSelect
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )

      await user.click(screen.getByRole('combobox'))

      await waitFor(() => {
        expect(screen.getByRole('listbox')).toBeInTheDocument()
      })

      expect(screen.getByText('Option 1')).toBeInTheDocument()
      expect(screen.getByText('Option 2')).toBeInTheDocument()
      expect(screen.getByText('Option 3')).toBeInTheDocument()
    })

    it('renders disabled options', async () => {
      const user = userEvent.setup()
      renderWithTheme(
        <GameSelect
          value=""
          options={optionsWithDisabled}
          onChange={() => {}}
        />
      )

      await user.click(screen.getByRole('combobox'))

      await waitFor(() => {
        expect(screen.getByRole('listbox')).toBeInTheDocument()
      })

      const disabledOption = screen.getByText('Disabled Option')
      expect(disabledOption.closest('[role="option"]')).toHaveAttribute(
        'aria-disabled',
        'true'
      )
    })
  })

  describe('Selection Handling', () => {
    it('calls onChange when option selected', async () => {
      const user = userEvent.setup()
      const onChange = vi.fn()
      renderWithTheme(
        <GameSelect
          value=""
          options={defaultOptions}
          onChange={onChange}
        />
      )

      await user.click(screen.getByRole('combobox'))

      await waitFor(() => {
        expect(screen.getByRole('listbox')).toBeInTheDocument()
      })

      await user.click(screen.getByText('Option 2'))

      expect(onChange).toHaveBeenCalledWith('option2')
    })

    it('displays selected value', () => {
      renderWithTheme(
        <GameSelect
          value="option2"
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(screen.getByText('Option 2')).toBeInTheDocument()
    })

    it('disabled option has aria-disabled attribute', async () => {
      const user = userEvent.setup()
      renderWithTheme(
        <GameSelect
          value=""
          options={optionsWithDisabled}
          onChange={() => {}}
        />
      )

      await user.click(screen.getByRole('combobox'))

      await waitFor(() => {
        expect(screen.getByRole('listbox')).toBeInTheDocument()
      })

      // Disabled option should have aria-disabled
      const disabledOption = screen.getByText('Disabled Option')
      expect(disabledOption.closest('[role="option"]')).toHaveAttribute(
        'aria-disabled',
        'true'
      )
    })
  })

  describe('Disabled State', () => {
    it('disables select when disabled prop is true', () => {
      renderWithTheme(
        <GameSelect
          disabled
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(screen.getByRole('combobox')).toHaveAttribute(
        'aria-disabled',
        'true'
      )
    })

    it('does not open dropdown when disabled', async () => {
      const user = userEvent.setup()
      renderWithTheme(
        <GameSelect
          disabled
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )

      await user.click(screen.getByRole('combobox'))

      // Dropdown should not appear
      expect(screen.queryByRole('listbox')).not.toBeInTheDocument()
    })
  })

  describe('Error State', () => {
    it('shows error state', () => {
      const { container } = renderWithTheme(
        <GameSelect
          error
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(container.querySelector('.Mui-error')).toBeInTheDocument()
    })
  })

  describe('Required State', () => {
    it('marks select as required', () => {
      const { container } = renderWithTheme(
        <GameSelect
          required
          label="Required Field"
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      // MUI Select marks the label as required, not the combobox
      expect(screen.getByText('*')).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GameSelect
          glowColor="#ff00ff"
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Full Width', () => {
    it('renders full width by default', () => {
      const { container } = renderWithTheme(
        <GameSelect
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('can be set to non-full width', () => {
      const { container } = renderWithTheme(
        <GameSelect
          fullWidth={false}
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Accessibility', () => {
    it('has proper aria-label', () => {
      renderWithTheme(
        <GameSelect
          label="Category"
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(screen.getByRole('combobox')).toHaveAttribute(
        'aria-label',
        'Select Category'
      )
    })

    it('allows custom aria-label', () => {
      renderWithTheme(
        <GameSelect
          ariaLabel="Choose your favorite"
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      expect(screen.getByRole('combobox')).toHaveAttribute(
        'aria-label',
        'Choose your favorite'
      )
    })

    it('can navigate options with keyboard', async () => {
      const user = userEvent.setup()
      const onChange = vi.fn()
      renderWithTheme(
        <GameSelect
          value=""
          options={defaultOptions}
          onChange={onChange}
        />
      )

      const select = screen.getByRole('combobox')
      await user.click(select)

      await waitFor(() => {
        expect(screen.getByRole('listbox')).toBeInTheDocument()
      })

      // Navigate with keyboard
      await user.keyboard('{ArrowDown}')
      await user.keyboard('{Enter}')

      expect(onChange).toHaveBeenCalled()
    })
  })

  describe('Label and ID', () => {
    it('generates labelId from label', () => {
      const { container } = renderWithTheme(
        <GameSelect
          label="Select Category"
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      // Find the label element by its id attribute (MUI duplicates text in fieldset legend)
      const label = container.querySelector('[id="select-category-label"]')
      expect(label).toBeInTheDocument()
    })

    it('uses custom id for labelId', () => {
      const { container } = renderWithTheme(
        <GameSelect
          id="custom-select"
          label="Category"
          value=""
          options={defaultOptions}
          onChange={() => {}}
        />
      )
      const label = container.querySelector('[id="custom-select-label"]')
      expect(label).toBeInTheDocument()
    })
  })

  describe('Empty Options', () => {
    it('renders with empty options array', () => {
      renderWithTheme(
        <GameSelect
          value=""
          options={[]}
          onChange={() => {}}
        />
      )
      expect(screen.getByRole('combobox')).toBeInTheDocument()
    })
  })
})
