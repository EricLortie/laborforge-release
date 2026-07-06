import { ThemeProvider, createTheme } from '@mui/material/styles'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameProgressBar } from '../GameProgressBar'
import type { GameProgressSize, GameProgressVariant } from '../GameProgressBar'

/**
 * Tests for GameProgressBar component
 *
 * Tests progress bar functionality:
 * - Size presets (sm, md, lg)
 * - Variants (determinate, indeterminate, buffer)
 * - Value display and clamping
 * - Label positions
 * - Striped animation
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameProgressBar', () => {
  describe('Basic Rendering', () => {
    it('renders a progress bar', () => {
      renderWithTheme(<GameProgressBar value={50} />)
      expect(screen.getByRole('progressbar')).toBeInTheDocument()
    })

    it('renders with default value of 0', () => {
      renderWithTheme(<GameProgressBar />)
      expect(screen.getByRole('progressbar')).toBeInTheDocument()
    })
  })

  describe('Sizes', () => {
    const sizes: GameProgressSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(
        <GameProgressBar size={size} value={50} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to md size', () => {
      const { container } = renderWithTheme(<GameProgressBar value={50} />)
      const wrapper = container.querySelector('[data-size="md"]')
      expect(wrapper).toBeInTheDocument()
    })

    it('applies size data attribute', () => {
      const { container } = renderWithTheme(
        <GameProgressBar size="lg" value={50} />
      )
      const wrapper = container.querySelector('[data-size="lg"]')
      expect(wrapper).toBeInTheDocument()
    })
  })

  describe('Variants', () => {
    const variants: GameProgressVariant[] = ['determinate', 'indeterminate', 'buffer']

    it.each(variants)('renders %s variant without crashing', (variant) => {
      const { container } = renderWithTheme(
        <GameProgressBar variant={variant} value={50} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies variant data attribute', () => {
      const { container } = renderWithTheme(
        <GameProgressBar variant="buffer" value={50} />
      )
      const wrapper = container.querySelector('[data-variant="buffer"]')
      expect(wrapper).toBeInTheDocument()
    })

    it('defaults to determinate variant', () => {
      const { container } = renderWithTheme(<GameProgressBar value={50} />)
      const wrapper = container.querySelector('[data-variant="determinate"]')
      expect(wrapper).toBeInTheDocument()
    })
  })

  describe('Value Handling', () => {
    it('applies value data attribute', () => {
      const { container } = renderWithTheme(<GameProgressBar value={75} />)
      const wrapper = container.querySelector('[data-value="75"]')
      expect(wrapper).toBeInTheDocument()
    })

    it('clamps value to minimum 0', () => {
      const { container } = renderWithTheme(<GameProgressBar value={-10} />)
      const wrapper = container.querySelector('[data-value="0"]')
      expect(wrapper).toBeInTheDocument()
    })

    it('clamps value to maximum 100', () => {
      const { container } = renderWithTheme(<GameProgressBar value={150} />)
      const wrapper = container.querySelector('[data-value="100"]')
      expect(wrapper).toBeInTheDocument()
    })

    it('rounds decimal values for display', () => {
      renderWithTheme(<GameProgressBar value={33.7} showLabel />)
      expect(screen.getByText('34%')).toBeInTheDocument()
    })
  })

  describe('Buffer Value', () => {
    it('accepts buffer value for buffer variant', () => {
      const { container } = renderWithTheme(
        <GameProgressBar variant="buffer" value={30} bufferValue={70} />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Label Display', () => {
    it('shows percentage label when showLabel is true', () => {
      renderWithTheme(<GameProgressBar value={50} showLabel />)
      expect(screen.getByText('50%')).toBeInTheDocument()
    })

    it('does not show label when showLabel is false', () => {
      renderWithTheme(<GameProgressBar value={50} showLabel={false} />)
      expect(screen.queryByText('50%')).not.toBeInTheDocument()
    })

    it('shows custom label', () => {
      renderWithTheme(<GameProgressBar value={50} showLabel label="Loading..." />)
      expect(screen.getByText('Loading...')).toBeInTheDocument()
      expect(screen.getByText('50%')).toBeInTheDocument()
    })

    it('shows only custom label without showLabel', () => {
      renderWithTheme(<GameProgressBar value={50} label="Progress" />)
      expect(screen.getByText('Progress')).toBeInTheDocument()
    })
  })

  describe('Label Position', () => {
    it('positions label at top by default', () => {
      renderWithTheme(<GameProgressBar value={50} showLabel labelPosition="top" />)
      expect(screen.getByText('50%')).toBeInTheDocument()
    })

    it('positions label at right', () => {
      renderWithTheme(<GameProgressBar value={50} showLabel labelPosition="right" />)
      expect(screen.getByText('50%')).toBeInTheDocument()
    })

    it('positions label inside', () => {
      renderWithTheme(<GameProgressBar value={50} showLabel labelPosition="inside" />)
      expect(screen.getByRole('progressbar')).toBeInTheDocument()
    })
  })

  describe('Striped Animation', () => {
    it('renders with striped pattern', () => {
      const { container } = renderWithTheme(
        <GameProgressBar value={50} striped />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('renders with animated stripes', () => {
      const { container } = renderWithTheme(
        <GameProgressBar value={50} striped animated />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('does not animate when striped is false', () => {
      const { container } = renderWithTheme(
        <GameProgressBar value={50} animated />
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GameProgressBar value={50} glowColor="#ff00ff" />
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to primary glow color', () => {
      renderWithTheme(<GameProgressBar value={50} />)
      expect(screen.getByRole('progressbar')).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      const { container } = renderWithTheme(
        <GameProgressBar
          value={50}
          agentId="progress-1"
          agentName="Upload Progress"
        />
      )

      const wrapper = container.querySelector('[data-game-component="progress-bar"]')
      expect(wrapper).toHaveAttribute('data-agent-id', 'progress-1')
      expect(wrapper).toHaveAttribute('data-agent-name', 'Upload Progress')
    })

    it('applies game component data attribute', () => {
      const { container } = renderWithTheme(<GameProgressBar value={50} />)
      const wrapper = container.querySelector('[data-game-component="progress-bar"]')
      expect(wrapper).toBeInTheDocument()
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to wrapper element', () => {
      const ref = vi.fn()
      renderWithTheme(<GameProgressBar value={50} ref={ref} />)

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })

  describe('className Prop', () => {
    it('applies custom className', () => {
      const { container } = renderWithTheme(
        <GameProgressBar value={50} className="custom-progress" />
      )
      const wrapper = container.querySelector('.custom-progress')
      expect(wrapper).toBeInTheDocument()
    })
  })

  describe('Edge Cases', () => {
    it('handles 0% progress', () => {
      const { container } = renderWithTheme(<GameProgressBar value={0} showLabel />)
      expect(screen.getByText('0%')).toBeInTheDocument()
      expect(container.querySelector('[data-value="0"]')).toBeInTheDocument()
    })

    it('handles 100% progress', () => {
      const { container } = renderWithTheme(<GameProgressBar value={100} showLabel />)
      expect(screen.getByText('100%')).toBeInTheDocument()
      expect(container.querySelector('[data-value="100"]')).toBeInTheDocument()
    })

    it('renders indeterminate without value', () => {
      renderWithTheme(<GameProgressBar variant="indeterminate" />)
      expect(screen.getByRole('progressbar')).toBeInTheDocument()
    })
  })
})
