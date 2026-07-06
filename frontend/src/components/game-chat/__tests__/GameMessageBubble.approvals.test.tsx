import { ThemeProvider, createTheme } from '@mui/material/styles'
import { fireEvent, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { GameMessageBubble } from '../GameMessageBubble'
import type { Message } from '../../../types/chat'

/**
 * Approval-request artifacts attached to agent messages should render via
 * GameApprovalCard (with explicit approve/deny CTAs) rather than the generic
 * GameArtifactCard. These tests pin that routing.
 */

vi.mock('../../chat/MarkdownRenderer', () => ({
  default: ({ content }: { content: string }) => <div data-testid="markdown">{content}</div>,
}))

vi.mock('../../EcosystemProvider', () => ({
  useEcosystem: () => ({ id: 1, slug: 'admin' }),
}))

vi.mock('../../ToastContext', () => ({
  useToast: () => ({ showToast: vi.fn() }),
}))

const mockApiPost = vi.fn().mockResolvedValue({ data: {} })
vi.mock('../../../api', () => ({
  api: { post: (...args: any[]) => mockApiPost(...args) },
}))

const theme = createTheme({ palette: { mode: 'dark' } })

function renderWithTheme(ui: React.ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <ThemeProvider theme={theme}>{ui}</ThemeProvider>
    </QueryClientProvider>,
  )
}

function approvalMessage(): Message {
  return {
    sender: 'agent',
    text: 'I need approval to proceed.',
    timestamp: new Date('2024-01-15T10:30:00'),
    content_type: 'text',
    metadata: {
      artifacts: [
        {
          artifact_id: 'approval-1',
          display_type: 'approval_request',
          title: 'Confirm payment',
          relevance_score: 0.95,
          source_type: 'agent',
          timestamp: new Date().toISOString(),
          data: {
            approval_id: 'apr-1',
            urgency: 'high',
            status: 'pending',
            action_description: 'Charge $42 to the customer card',
            requesting_agent: 'Test Agent',
            conversation_id: 999,
            thread_id: 'thread-1',
            expires_at: new Date(Date.now() + 60_000).toISOString(),
          },
        },
      ],
    },
  } as Message
}

describe('GameMessageBubble approval routing', () => {
  beforeEach(() => {
    mockApiPost.mockClear()
  })

  it('renders an approval-request artifact via GameApprovalCard', () => {
    renderWithTheme(<GameMessageBubble message={approvalMessage()} showInlineArtifacts />)

    // GameApprovalCard surfaces "Approval Required" header; GameArtifactCard
    // would not render this string.
    expect(screen.getByText('Approval Required')).toBeInTheDocument()
    expect(screen.getByText(/Charge \$42/)).toBeInTheDocument()
  })

  it('invokes onApprovalDecision when the user approves', async () => {
    const onDecision = vi.fn()
    renderWithTheme(
      <GameMessageBubble
        message={approvalMessage()}
        showInlineArtifacts
        onApprovalDecision={onDecision}
      />,
    )

    const approveButton = screen.getByRole('button', { name: /approve/i })
    fireEvent.click(approveButton)

    // Decision callback runs after the API resolve. Wait by next microtask.
    await Promise.resolve()
    await Promise.resolve()

    expect(mockApiPost).toHaveBeenCalledWith(
      '/api/conversations/999/resume',
      null,
      expect.objectContaining({ params: expect.objectContaining({ action: 'approve' }) }),
    )
  })

  it('does NOT route generic artifacts to GameApprovalCard', () => {
    const message: Message = {
      ...approvalMessage(),
      metadata: {
        artifacts: [
          {
            artifact_id: 'def-1',
            display_type: 'definition',
            title: 'Foo',
            relevance_score: 0.9,
            source_type: 'memory',
            timestamp: new Date().toISOString(),
            data: { term: 'foo', definition: 'a thing' },
          },
        ],
      },
    } as Message

    renderWithTheme(<GameMessageBubble message={message} showInlineArtifacts />)
    expect(screen.queryByText('Approval Required')).not.toBeInTheDocument()
  })
})
