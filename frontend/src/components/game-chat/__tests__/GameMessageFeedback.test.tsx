import { ThemeProvider, createTheme } from '@mui/material/styles'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import {
  beforeEach,
  describe,
  expect,
  it,
  vi
} from 'vitest'
import { GameMessageFeedback } from '../GameMessageFeedback'
/**
 * Tests for GameMessageFeedback component
 *
 * Tests the RLHF feedback UI for assistant messages.
 * Run with: npm test
 */



// Mock the RLHF API
vi.mock('../../../api/rlhf', () => ({
  addFeedback: vi.fn().mockResolvedValue({ reaction_type: 'helpful' }),
  removeFeedback: vi.fn().mockResolvedValue({}),
  getMyFeedback: vi.fn().mockResolvedValue(null),
}))

// Mock the RLHF types
vi.mock('../../../types/rlhf', () => ({
  isPositiveReaction: (type: string) => type === 'helpful' || type === 'accurate',
  RLHF_ISSUE_CATEGORY_INFO: {
    hallucination: { slug: 'hallucination', label: 'Made up facts', severity: 'high' },
    off_topic: { slug: 'off_topic', label: 'Off topic', severity: 'medium' },
    verbose: { slug: 'verbose', label: 'Too verbose', severity: 'low' },
  },
}))

const theme = createTheme({ palette: { mode: 'dark' } })

const createTestQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        gcTime: 0,
      },
    },
  })

function renderWithProviders(ui: React.ReactElement) {
  const queryClient = createTestQueryClient()
  return render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>{ui}</ThemeProvider>
    </QueryClientProvider>
  )
}

describe('GameMessageFeedback', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  describe('Rendering', () => {
    it('renders thumbs up button', async () => {
      renderWithProviders(<GameMessageFeedback messageId={1} />)
      await waitFor(() => {
        expect(screen.getByLabelText('Mark as helpful')).toBeInTheDocument()
      })
    })

    it('renders thumbs down button', async () => {
      renderWithProviders(<GameMessageFeedback messageId={1} />)
      await waitFor(() => {
        expect(screen.getByLabelText('Mark as not helpful')).toBeInTheDocument()
      })
    })

    it('does not show labels by default', async () => {
      renderWithProviders(<GameMessageFeedback messageId={1} />)
      await waitFor(() => {
        expect(screen.queryByText('Helpful')).not.toBeInTheDocument()
        expect(screen.queryByText('Not helpful')).not.toBeInTheDocument()
      })
    })
  })

  describe('Button states', () => {
    it('renders thumbs up as button', async () => {
      renderWithProviders(<GameMessageFeedback messageId={1} />)

      await waitFor(() => {
        const thumbsUpButton = screen.getByLabelText('Mark as helpful')
        expect(thumbsUpButton.tagName.toLowerCase()).toBe('button')
      })
    })

    it('renders thumbs down as button', async () => {
      renderWithProviders(<GameMessageFeedback messageId={1} />)

      await waitFor(() => {
        const thumbsDownButton = screen.getByLabelText('Mark as not helpful')
        expect(thumbsDownButton.tagName.toLowerCase()).toBe('button')
      })
    })

    it('both buttons have type button', async () => {
      renderWithProviders(<GameMessageFeedback messageId={1} />)

      await waitFor(() => {
        const thumbsUpButton = screen.getByLabelText('Mark as helpful')
        const thumbsDownButton = screen.getByLabelText('Mark as not helpful')
        expect(thumbsUpButton).toHaveAttribute('type', 'button')
        expect(thumbsDownButton).toHaveAttribute('type', 'button')
      })
    })
  })

  describe('Accessibility', () => {
    it('has accessible tooltips', async () => {
      renderWithProviders(<GameMessageFeedback messageId={1} />)

      await waitFor(() => {
        expect(screen.getByLabelText('Mark as helpful')).toBeInTheDocument()
        expect(screen.getByLabelText('Mark as not helpful')).toBeInTheDocument()
      })
    })

    it('feedback container has proper class', async () => {
      const { container } = renderWithProviders(<GameMessageFeedback messageId={1} />)

      await waitFor(() => {
        const feedbackContainer = container.querySelector('.MuiBox-root')
        expect(feedbackContainer).toBeInTheDocument()
      })
    })
  })
})
