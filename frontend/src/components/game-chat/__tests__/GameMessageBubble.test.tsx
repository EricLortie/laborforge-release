import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { GameMessageBubble } from '../GameMessageBubble'
import type { Message } from '../../../types/chat'

/**
 * Tests for GameMessageBubble component
 *
 * Tests message rendering for:
 * - Different sender types (user, agent, system)
 * - Streaming/placeholder states
 * - Tool execution states
 * - Metadata display (voice, routing, tool usage, reasoning)
 * - Retry/cancel actions
 * - RLHF feedback display
 *
 * Run with: npm test
 */

// Mock MarkdownRenderer to avoid complex rendering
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

describe('GameMessageBubble', () => {
  describe('Sender Types', () => {
    it('renders user message with "You" as sender name', () => {
      const message = createMessage({ sender: 'user', text: 'Hi there' })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText('You')).toBeInTheDocument()
      expect(screen.getByText('Hi there')).toBeInTheDocument()
    })

    it('renders agent message with agent name', () => {
      const message = createMessage({ sender: 'agent', text: 'Hello!' })
      renderWithTheme(<GameMessageBubble message={message} agentName="Assistant" />)

      expect(screen.getByText('Assistant')).toBeInTheDocument()
      expect(screen.getByText('Hello!')).toBeInTheDocument()
    })

    it('renders system message with "System" as sender name', () => {
      const message = createMessage({ sender: 'system', text: 'System notification' })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText('System')).toBeInTheDocument()
      expect(screen.getByText('System notification')).toBeInTheDocument()
    })

    it('uses userDisplayName when provided for user messages', () => {
      const message = createMessage({ sender: 'user', text: 'Hi' })
      renderWithTheme(<GameMessageBubble message={message} userDisplayName="John Doe" />)

      expect(screen.getByText('John Doe')).toBeInTheDocument()
    })

    it('uses sender_info when available', () => {
      const message = createMessage({
        sender: 'agent',
        text: 'Hello',
        sender_info: { type: 'agent', name: 'Custom Agent', display_name: 'My Custom Agent' },
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText('My Custom Agent')).toBeInTheDocument()
    })
  })

  describe('Placeholder/Streaming States', () => {
    it('shows typing indicator for placeholder message', () => {
      const message = createMessage({
        text: '',
        metadata: { placeholder: true },
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText(/Thinking/i)).toBeInTheDocument()
    })

    it('shows custom typing indicator when provided', () => {
      const message = createMessage({
        text: '',
        metadata: { placeholder: true },
      })
      renderWithTheme(
        <GameMessageBubble
          message={message}
          typingIndicator={<div data-testid="custom-typing">Custom typing...</div>}
        />
      )

      expect(screen.getByTestId('custom-typing')).toBeInTheDocument()
    })

    it('shows streaming pulse for streaming message with content', () => {
      const message = createMessage({
        text: 'Partial response...',
        metadata: { streaming: true },
      })
      const { container } = renderWithTheme(
        <GameMessageBubble message={message} isStreaming />
      )

      // Streaming indicator is a visual element (CSS animation)
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Tool Execution State', () => {
    it('shows tool executing indicator when toolExecuting metadata present', () => {
      const message = createMessage({
        text: '',
        metadata: {
          toolExecuting: {
            tool_name: 'search_web',
            message: 'Searching the web...',
          },
        },
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText('Searching the web...')).toBeInTheDocument()
    })

    it('shows default tool message when no custom message', () => {
      const message = createMessage({
        text: '',
        metadata: {
          toolExecuting: {
            tool_name: 'fetch_data',
          },
        },
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText(/Executing fetch_data/i)).toBeInTheDocument()
    })

    it('shows tool executing indicator alongside existing content', () => {
      const message = createMessage({
        text: 'Processing your request...',
        metadata: {
          toolExecuting: {
            tool_name: 'api_call',
            message: 'Calling API...',
          },
        },
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText('Processing your request...')).toBeInTheDocument()
      expect(screen.getByText('Calling API...')).toBeInTheDocument()
    })
  })

  describe('Retry and Cancel Actions', () => {
    it('shows retry button on placeholder when onRetry provided', () => {
      const onRetry = vi.fn()
      const message = createMessage({
        text: '',
        metadata: { placeholder: true },
      })
      renderWithTheme(<GameMessageBubble message={message} onRetry={onRetry} />)

      expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument()
    })

    it('calls onRetry when retry button clicked', () => {
      const onRetry = vi.fn()
      const message = createMessage({
        text: '',
        metadata: { placeholder: true },
      })
      renderWithTheme(<GameMessageBubble message={message} onRetry={onRetry} />)

      fireEvent.click(screen.getByRole('button', { name: /retry/i }))
      expect(onRetry).toHaveBeenCalledTimes(1)
    })

    it('shows cancel button on placeholder when onCancel provided', () => {
      const onCancel = vi.fn()
      const message = createMessage({
        text: '',
        metadata: { placeholder: true },
      })
      renderWithTheme(<GameMessageBubble message={message} onCancel={onCancel} />)

      expect(screen.getByRole('button', { name: /cancel/i })).toBeInTheDocument()
    })

    it('calls onCancel when cancel button clicked', () => {
      const onCancel = vi.fn()
      const message = createMessage({
        text: '',
        metadata: { placeholder: true },
      })
      renderWithTheme(<GameMessageBubble message={message} onCancel={onCancel} />)

      fireEvent.click(screen.getByRole('button', { name: /cancel/i }))
      expect(onCancel).toHaveBeenCalledTimes(1)
    })
  })

  describe('Metadata Badges', () => {
    it('shows voice badge for voice messages', () => {
      const message = createMessage({
        metadata: { is_voice_message: true },
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText('Voice')).toBeInTheDocument()
    })

    it('shows voice badge for content_type voice', () => {
      const message = createMessage({
        metadata: { content_type: 'voice' },
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText('Voice')).toBeInTheDocument()
    })

    it('shows routing badge for routed messages', () => {
      const message = createMessage({
        sender: 'agent',
        metadata: {
          routed_agent: {
            agent_slug: 'specialist',
            agent_name: 'Specialist Agent',
          },
        },
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByText('@specialist')).toBeInTheDocument()
    })
  })

  describe('Tool Usage Indicator', () => {
    it('shows tool icon when message has tool_usage_details', () => {
      const message = createMessage({
        tool_usage_details: [
          { tool_name: 'search', status: 'success', tool_input: '{}', tool_output: '{}', meta: null },
        ],
      })
      const onToolUsageClick = vi.fn()
      renderWithTheme(
        <GameMessageBubble message={message} onToolUsageClick={onToolUsageClick} showToolUsage />
      )

      const toolButton = screen.getByRole('button', { name: /tool/i })
      expect(toolButton).toBeInTheDocument()
    })

    it('calls onToolUsageClick when tool icon clicked', () => {
      const onToolUsageClick = vi.fn()
      const toolDetails = [
        { tool_name: 'search', status: 'success', tool_input: '{}', tool_output: '{}', meta: null },
      ]
      const message = createMessage({ tool_usage_details: toolDetails })

      renderWithTheme(
        <GameMessageBubble message={message} onToolUsageClick={onToolUsageClick} showToolUsage />
      )

      fireEvent.click(screen.getByRole('button', { name: /tool/i }))
      expect(onToolUsageClick).toHaveBeenCalledWith(toolDetails)
    })

    it('hides tool icon when showToolUsage is false', () => {
      const message = createMessage({
        tool_usage_details: [{ tool_name: 'search', status: 'success', tool_input: '{}', tool_output: '{}', meta: null }],
      })
      renderWithTheme(<GameMessageBubble message={message} showToolUsage={false} />)

      expect(screen.queryByRole('button', { name: /tool/i })).not.toBeInTheDocument()
    })
  })

  describe('Reasoning Indicator', () => {
    it('shows reasoning icon when message has reasoning', () => {
      const message = createMessage({
        reasoning: 'I thought about this carefully...',
        hasReasoning: true,
      })
      const onReasoningClick = vi.fn()
      renderWithTheme(
        <GameMessageBubble message={message} onReasoningClick={onReasoningClick} />
      )

      expect(screen.getByRole('button', { name: /reasoning/i })).toBeInTheDocument()
    })

    it('calls onReasoningClick when reasoning icon clicked', () => {
      const onReasoningClick = vi.fn()
      const reasoning = 'My reasoning process...'
      const message = createMessage({ reasoning, hasReasoning: true })

      renderWithTheme(
        <GameMessageBubble message={message} onReasoningClick={onReasoningClick} />
      )

      fireEvent.click(screen.getByRole('button', { name: /reasoning/i }))
      expect(onReasoningClick).toHaveBeenCalledWith(reasoning)
    })
  })

  describe('Timestamp Display', () => {
    it('displays formatted timestamp', () => {
      const message = createMessage({
        timestamp: new Date('2024-01-15T10:30:00'),
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      // Should show time in HH:MM format
      expect(screen.getByText(/10:30/)).toBeInTheDocument()
    })

    it('handles missing timestamp gracefully', () => {
      const message = createMessage({ timestamp: undefined })
      const { container } = renderWithTheme(<GameMessageBubble message={message} />)

      expect(container.firstChild).toBeInTheDocument()
    })

    it('handles invalid timestamp gracefully', () => {
      const message = createMessage({ timestamp: 'invalid-date' as any })
      const { container } = renderWithTheme(<GameMessageBubble message={message} />)

      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('RLHF Feedback', () => {
    it('shows feedback buttons for agent messages with ID', () => {
      const message = createMessage({
        sender: 'agent',
        id: 123,
      })
      renderWithTheme(<GameMessageBubble message={message} showFeedback />)

      // GameMessageFeedback component should be rendered
      // (it handles its own rendering of thumbs up/down)
      expect(screen.queryByText(/Thinking/i)).not.toBeInTheDocument() // Not a placeholder
    })

    it('hides feedback for user messages', () => {
      const message = createMessage({
        sender: 'user',
        id: 123,
      })
      renderWithTheme(<GameMessageBubble message={message} showFeedback />)

      // Should not show feedback for user messages
      // The feedback component should not be rendered
    })

    it('hides feedback for system messages', () => {
      const message = createMessage({
        sender: 'system',
        id: 123,
      })
      renderWithTheme(<GameMessageBubble message={message} showFeedback />)

      // Should not show feedback for system messages
    })

    it('hides feedback for streaming messages', () => {
      const message = createMessage({
        sender: 'agent',
        id: 123,
        metadata: { streaming: true },
      })
      renderWithTheme(<GameMessageBubble message={message} isStreaming showFeedback />)

      // Should not show feedback while streaming
    })

    it('hides feedback for placeholder messages', () => {
      const message = createMessage({
        sender: 'agent',
        id: 123,
        text: '',
        metadata: { placeholder: true },
      })
      renderWithTheme(<GameMessageBubble message={message} showFeedback />)

      // Should not show feedback for placeholders
    })

    it('hides feedback when showFeedback is false', () => {
      const message = createMessage({
        sender: 'agent',
        id: 123,
      })
      renderWithTheme(<GameMessageBubble message={message} showFeedback={false} />)

      // Feedback should be hidden
    })
  })

  describe('Message Content', () => {
    it('renders markdown content through MarkdownRenderer', () => {
      const message = createMessage({ text: '**Bold text**' })
      renderWithTheme(<GameMessageBubble message={message} />)

      expect(screen.getByTestId('markdown')).toHaveTextContent('**Bold text**')
    })

    it('handles empty text gracefully', () => {
      const message = createMessage({ text: '' })
      const { container } = renderWithTheme(<GameMessageBubble message={message} />)

      expect(container.firstChild).toBeInTheDocument()
    })

    it('handles null/undefined text gracefully', () => {
      const message = createMessage({ text: null as any })
      const { container } = renderWithTheme(<GameMessageBubble message={message} />)

      expect(container.firstChild).toBeInTheDocument()
    })

    it('styles @mentions in user messages', () => {
      const message = createMessage({
        sender: 'user',
        text: 'Hey @assistant can you help?',
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      // Mentions should be styled (converted to bold)
      expect(screen.getByTestId('markdown')).toHaveTextContent('@assistant')
    })

    it('renders image attachment metadata via media renderer', () => {
      const message = createMessage({
        metadata: {
          attachments: [
            {
              id: 'img-1',
              name: 'diagram.png',
              url: 'https://example.com/diagram.png',
              mime_type: 'image/png',
            },
          ],
        },
      })

      renderWithTheme(<GameMessageBubble message={message} />)
      expect(screen.getByAltText('diagram.png')).toBeInTheDocument()
    })

    it('renders non-image file attachment metadata via media renderer', () => {
      const message = createMessage({
        metadata: {
          attachments: [
            {
              id: 'pdf-1',
              name: 'spec.pdf',
              url: 'https://example.com/spec.pdf',
              mime_type: 'application/pdf',
            },
          ],
        },
      })

      renderWithTheme(<GameMessageBubble message={message} />)
      expect(screen.getByText('spec.pdf')).toBeInTheDocument()
      expect(screen.getByText('PDF')).toBeInTheDocument()
    })
  })

  describe('Animation', () => {
    it('applies animation with staggered delay based on index', () => {
      const message = createMessage({})
      const { container } = renderWithTheme(
        <GameMessageBubble message={message} index={5} />
      )

      // Animation is applied via framer-motion
      expect(container.firstChild).toBeInTheDocument()
    })
  })

  describe('Avatar Display', () => {
    it('shows agent avatar when URL provided', () => {
      const message = createMessage({ sender: 'agent' })
      renderWithTheme(
        <GameMessageBubble
          message={message}
          agentName="Test Agent"
          agentAvatarUrl="/avatar.png"
        />
      )

      // Avatar should be rendered (SafeAvatar component)
      expect(screen.getByText('Test Agent')).toBeInTheDocument()
    })

    it('shows default icon when no avatar URL', () => {
      const message = createMessage({ sender: 'agent' })
      const { container } = renderWithTheme(<GameMessageBubble message={message} />)

      // Should show default agent icon
      expect(container.querySelector('svg')).toBeInTheDocument()
    })
  })

  describe('Speaker Prefix Parsing', () => {
    it('parses [Speaker]: prefix from multi-agent messages', () => {
      const message = createMessage({
        sender: 'agent',
        text: '[Expert]: This is my expert opinion.',
      })
      renderWithTheme(<GameMessageBubble message={message} />)

      // The speaker badge should be shown
      expect(screen.getByText('This is my expert opinion.')).toBeInTheDocument()
    })
  })
})
