import { ThemeProvider, createTheme } from '@mui/material/styles'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { GameMessageBubble } from '../GameMessageBubble'
import type { Message } from '../../../types/chat'

/**
 * Tests for per-message model / operating-mode attribution chips
 * (chat UX Phase 6 — "label the model on every assistant message").
 *
 * The model/mode are read from message.metadata (model_used / operating_mode).
 */

vi.mock('../../chat/MarkdownRenderer', () => ({
  default: ({ content }: { content: string }) => <div data-testid="markdown">{content}</div>,
}))

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>{ui}</ThemeProvider>
    </QueryClientProvider>
  )
}

const createMessage = (overrides: Partial<Message> = {}): Message => ({
  sender: 'agent',
  text: 'Hello, how can I help you?',
  timestamp: new Date('2024-01-15T10:30:00'),
  content_type: 'text',
  ...overrides,
})

describe('GameMessageBubble — provenance chips', () => {
  it('shows model + mode chips on an assistant message', () => {
    const message = createMessage({
      metadata: { model_used: 'claude-sonnet-4', operating_mode: 'research' } as any,
    })
    renderWithTheme(<GameMessageBubble message={message} agentName="Atlas" />)
    expect(screen.getByTestId('message-model-chip')).toHaveTextContent('claude-sonnet-4')
    expect(screen.getByTestId('message-mode-chip')).toHaveTextContent('research')
  })

  it('shortens a provider-prefixed model id', () => {
    const message = createMessage({
      metadata: { model_used: 'openrouter/anthropic/claude-sonnet-4' } as any,
    })
    renderWithTheme(<GameMessageBubble message={message} />)
    expect(screen.getByTestId('message-model-chip')).toHaveTextContent('claude-sonnet-4')
  })

  it('sources the model from metadata.model when model_used is absent', () => {
    const message = createMessage({ metadata: { model: 'gpt-5' } as any })
    renderWithTheme(<GameMessageBubble message={message} />)
    expect(screen.getByTestId('message-model-chip')).toHaveTextContent('gpt-5')
  })

  it('omits the mode chip when no operating mode is set', () => {
    const message = createMessage({ metadata: { model_used: 'claude-sonnet-4' } as any })
    renderWithTheme(<GameMessageBubble message={message} />)
    expect(screen.getByTestId('message-model-chip')).toBeInTheDocument()
    expect(screen.queryByTestId('message-mode-chip')).not.toBeInTheDocument()
  })

  it('shows no provenance chips when nothing is known', () => {
    renderWithTheme(<GameMessageBubble message={createMessage()} />)
    expect(screen.queryByTestId('message-model-chip')).not.toBeInTheDocument()
    expect(screen.queryByTestId('message-mode-chip')).not.toBeInTheDocument()
  })

  it('does not attribute a model on user messages', () => {
    const message = createMessage({
      sender: 'user',
      text: 'hi',
      metadata: { model_used: 'claude-sonnet-4' } as any,
    })
    renderWithTheme(<GameMessageBubble message={message} userDisplayName="Me" />)
    expect(screen.queryByTestId('message-model-chip')).not.toBeInTheDocument()
  })
})
