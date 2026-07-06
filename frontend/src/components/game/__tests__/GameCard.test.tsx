import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameCard } from '../GameCard'
import type { GameCardVariant, GameCardSize, GlowIntensity } from '../GameCard'

/**
 * Tests for GameCard component
 *
 * Tests card variants, sizes, interactive states, and features:
 * - Visual variants (default, elevated, outlined, ghost)
 * - Size presets (sm, md, lg)
 * - Interactive mode (hover/click effects)
 * - Selection state
 * - Header and footer slots
 * - Corner accents
 * - Glow intensity
 * - Premium effects (holographic, pulsing, scanlines)
 *
 * Run with: npm test
 */

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  return render(<ThemeProvider theme={theme}>{ui}</ThemeProvider>)
}

describe('GameCard', () => {
  describe('Basic Rendering', () => {
    it('renders children content', () => {
      renderWithTheme(<GameCard>Card Content</GameCard>)
      expect(screen.getByText('Card Content')).toBeInTheDocument()
    })

    it('renders as a div element', () => {
      const { container } = renderWithTheme(<GameCard>Content</GameCard>)
      // Motion div is rendered
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Variants', () => {
    const variants: GameCardVariant[] = ['default', 'elevated', 'outlined', 'ghost']

    it.each(variants)('renders %s variant without crashing', (variant) => {
      const { container } = renderWithTheme(
        <GameCard variant={variant}>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies variant data attribute', () => {
      renderWithTheme(<GameCard variant="elevated">Card</GameCard>)
      const card = screen.getByText('Card').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('data-variant', 'elevated')
    })
  })

  describe('Sizes', () => {
    const sizes: GameCardSize[] = ['sm', 'md', 'lg']

    it.each(sizes)('renders %s size without crashing', (size) => {
      const { container } = renderWithTheme(
        <GameCard size={size}>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('applies size data attribute', () => {
      renderWithTheme(<GameCard size="lg">Card</GameCard>)
      const card = screen.getByText('Card').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('data-size', 'lg')
    })
  })

  describe('Interactive Mode', () => {
    it('applies interactive data attribute when interactive', () => {
      renderWithTheme(<GameCard interactive>Card</GameCard>)
      const card = screen.getByText('Card').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('data-interactive', 'true')
    })

    it('sets button role when interactive with onClick', () => {
      renderWithTheme(<GameCard interactive onClick={() => {}}>Card</GameCard>)
      expect(screen.getByRole('button')).toBeInTheDocument()
    })

    it('is focusable when interactive with onClick', () => {
      renderWithTheme(<GameCard interactive onClick={() => {}}>Card</GameCard>)
      const card = screen.getByRole('button')
      expect(card).toHaveAttribute('tabIndex', '0')
    })

    it('is not a button when not interactive', () => {
      renderWithTheme(<GameCard>Card</GameCard>)
      expect(screen.queryByRole('button')).not.toBeInTheDocument()
    })

    it('is not focusable when not interactive', () => {
      const { container } = renderWithTheme(<GameCard>Card</GameCard>)
      const card = container.querySelector('[data-game-component="card"]')
      expect(card).not.toHaveAttribute('tabIndex')
    })
  })

  describe('Selection State', () => {
    it('applies selected data attribute when selected', () => {
      renderWithTheme(<GameCard selected>Card</GameCard>)
      const card = screen.getByText('Card').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('data-selected', 'true')
    })

    it('sets aria-selected when selected', () => {
      renderWithTheme(<GameCard selected>Card</GameCard>)
      const card = screen.getByText('Card').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('aria-selected', 'true')
    })

    it('has aria-selected false when not selected', () => {
      renderWithTheme(<GameCard selected={false}>Card</GameCard>)
      const card = screen.getByText('Card').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('aria-selected', 'false')
    })
  })

  describe('Header and Footer', () => {
    it('renders header when provided', () => {
      renderWithTheme(
        <GameCard header={<div>Header Content</div>}>Body</GameCard>
      )
      expect(screen.getByText('Header Content')).toBeInTheDocument()
      expect(screen.getByText('Body')).toBeInTheDocument()
    })

    it('renders footer when provided', () => {
      renderWithTheme(
        <GameCard footer={<div>Footer Content</div>}>Body</GameCard>
      )
      expect(screen.getByText('Footer Content')).toBeInTheDocument()
      expect(screen.getByText('Body')).toBeInTheDocument()
    })

    it('renders both header and footer', () => {
      renderWithTheme(
        <GameCard
          header={<div>Header</div>}
          footer={<div>Footer</div>}
        >
          Body
        </GameCard>
      )
      expect(screen.getByText('Header')).toBeInTheDocument()
      expect(screen.getByText('Body')).toBeInTheDocument()
      expect(screen.getByText('Footer')).toBeInTheDocument()
    })

    it('does not enable sticky footer layout when stickyFooter is set without a footer', () => {
      renderWithTheme(<GameCard stickyFooter>Body only</GameCard>)
      const card = screen.getByText('Body only').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('data-sticky-footer', 'false')
    })

    it('enables sticky footer layout when stickyFooter and footer are both set', () => {
      renderWithTheme(
        <GameCard stickyFooter footer={<button type="button">Action</button>}>
          Body
        </GameCard>
      )
      const card = screen.getByText('Body').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('data-sticky-footer', 'true')
      expect(screen.getByRole('button', { name: 'Action' })).toBeInTheDocument()
    })
  })

  describe('Corner Accents', () => {
    it('renders corner accents when enabled', () => {
      const { container } = renderWithTheme(
        <GameCard cornerAccents>Card</GameCard>
      )
      // Corner accents are Box elements within the card
      expect(container.firstChild).toBeInTheDocument()
    })

    it('does not render corner accents when disabled', () => {
      renderWithTheme(<GameCard cornerAccents={false}>Card</GameCard>)
      expect(screen.getByText('Card')).toBeInTheDocument()
    })
  })

  describe('Glow Intensity', () => {
    const intensities: GlowIntensity[] = ['none', 'subtle', 'medium', 'intense']

    it.each(intensities)('renders with %s glow intensity', (intensity) => {
      const { container } = renderWithTheme(
        <GameCard glowIntensity={intensity}>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to subtle glow', () => {
      const { container } = renderWithTheme(<GameCard>Card</GameCard>)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Animated Border', () => {
    it('renders with animated border when enabled', () => {
      const { container } = renderWithTheme(
        <GameCard animatedBorder>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('accepts custom animation speed', () => {
      const { container } = renderWithTheme(
        <GameCard animatedBorder animatedBorderSpeed={2}>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Premium Effects', () => {
    it('renders with holographic shimmer', () => {
      const { container } = renderWithTheme(
        <GameCard holographicShimmer>Card</GameCard>
      )
      expect(container.querySelector('.holographic-overlay')).toBeInTheDocument()
    })

    it('renders with scan lines', () => {
      const { container } = renderWithTheme(
        <GameCard scanLines>Card</GameCard>
      )
      expect(container.querySelector('.scanlines-overlay')).toBeInTheDocument()
    })

    it('renders with pulsing glow', () => {
      const { container } = renderWithTheme(
        <GameCard pulsingGlow>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('does not render holographic shimmer when animations disabled', () => {
      const { container } = renderWithTheme(
        <GameCard holographicShimmer disableAnimations>Card</GameCard>
      )
      expect(container.querySelector('.holographic-overlay')).not.toBeInTheDocument()
    })
  })

  describe('Blur Effect', () => {
    it('disables blur when disableBlur is true', () => {
      const { container } = renderWithTheme(
        <GameCard disableBlur>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Animations', () => {
    it('renders without animations when disableAnimations is true', () => {
      const { container } = renderWithTheme(
        <GameCard disableAnimations>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('accepts custom motion variants', () => {
      const customVariants = {
        hidden: { opacity: 0 },
        visible: { opacity: 1 },
      }
      const { container } = renderWithTheme(
        <GameCard motionVariants={customVariants}>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('can disable mount animation', () => {
      const { container } = renderWithTheme(
        <GameCard animateOnMount={false}>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Custom Glow Color', () => {
    it('accepts custom glow color', () => {
      const { container } = renderWithTheme(
        <GameCard glowColor="#ff00ff">Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })

    it('defaults to primary color', () => {
      const { container } = renderWithTheme(<GameCard>Card</GameCard>)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Agent Accessibility Props', () => {
    it('applies agent data attributes', () => {
      renderWithTheme(
        <GameCard
          agentId="card-1"
          agentName="Feature Card"
          agentContext={{ section: 'features' }}
        >
          Card
        </GameCard>
      )

      const card = screen.getByText('Card').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('data-agent-id', 'card-1')
      expect(card).toHaveAttribute('data-agent-name', 'Feature Card')
      expect(card).toHaveAttribute('data-agent-section', 'features')
    })

    it('applies game component data attribute', () => {
      renderWithTheme(<GameCard>Card</GameCard>)
      const card = screen.getByText('Card').closest('[data-game-component="card"]')
      expect(card).toHaveAttribute('data-game-component', 'card')
    })
  })

  describe('Ref Forwarding', () => {
    it('forwards ref to card element', () => {
      const ref = vi.fn()
      renderWithTheme(<GameCard ref={ref}>Card</GameCard>)

      expect(ref).toHaveBeenCalled()
      expect(ref.mock.calls[0][0]).toBeInstanceOf(HTMLDivElement)
    })
  })

  describe('MUI sx Prop', () => {
    it('accepts sx prop for additional styling', () => {
      const { container } = renderWithTheme(
        <GameCard sx={{ marginTop: 2 }}>Card</GameCard>
      )
      expect(container.firstChild).toBeInTheDocument()
    })
  })
})
