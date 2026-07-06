import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useGameChat } from '../useGameChat'

const mockCreatePublicConversation = vi.fn()
const mockCreateTenantConversation = vi.fn()
const mockGetConversationDetails = vi.fn()
const mockGetConversationMetrics = vi.fn()
const mockSendConversationMessageStream = vi.fn()
const mockSendPublicConversationMessageStream = vi.fn()

vi.mock('../../../api', () => ({
  createPublicConversation: (...args: any[]) => mockCreatePublicConversation(...args),
  createTenantConversation: (...args: any[]) => mockCreateTenantConversation(...args),
  getConversationDetails: (...args: any[]) => mockGetConversationDetails(...args),
  getConversationMetrics: (...args: any[]) => mockGetConversationMetrics(...args),
  sendConversationMessageStream: (...args: any[]) => mockSendConversationMessageStream(...args),
  sendPublicConversationMessageStream: (...args: any[]) => mockSendPublicConversationMessageStream(...args),
}))

describe('useGameChat integration', () => {
  const agent = { id: 1, slug: 'test-agent', name: 'Test Agent' }
  const createWrapper = () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    })
    return ({ children }: { children: React.ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    )
  }

  beforeEach(() => {
    vi.clearAllMocks()
    mockCreatePublicConversation.mockResolvedValue({ data: { conversation_id: 101 } })
    mockCreateTenantConversation.mockResolvedValue({ data: { id: 202 } })
    mockGetConversationMetrics.mockResolvedValue({})
  })

  it('handles streamed happy path', async () => {
    mockSendPublicConversationMessageStream.mockImplementation(
      async (
        _conversationId: number,
        _data: any,
        onChunk: (chunk: any) => void,
        _onErr: (err: string) => void,
        onDone: () => void,
        _onTool?: (tool: any) => void,
        onMeta?: (metadata: any) => void
      ) => {
        onChunk({ type: 'content', content: 'Hello from stream' })
        onMeta?.({ type: 'streaming_complete', success: true })
        onDone()
      }
    )

    const { result } = renderHook(
      () =>
        useGameChat({
          agentId: 1,
          agent,
          ecosystemId: 1,
          usePublicEndpoint: true,
        }),
      { wrapper: createWrapper() }
    )

    await act(async () => {
      await result.current.sendMessage('Hi')
    })

    await waitFor(() => {
      expect(result.current.messages.some((m) => m.sender === 'user' && m.text === 'Hi')).toBe(true)
      expect(result.current.messages.some((m) => m.sender === 'agent' && m.text.includes('Hello from stream'))).toBe(true)
      expect(result.current.error).toBeNull()
    })
  })

  it('handles streamed failure path', async () => {
    mockSendPublicConversationMessageStream.mockImplementation(
      async (
        _conversationId: number,
        _data: any,
        _onChunk: (chunk: any) => void,
        onErr: (err: string) => void
      ) => {
        onErr('stream failure')
      }
    )

    const { result } = renderHook(
      () =>
        useGameChat({
          agentId: 1,
          agent,
          ecosystemId: 1,
          usePublicEndpoint: true,
        }),
      { wrapper: createWrapper() }
    )

    await act(async () => {
      await result.current.sendMessage('Hi again')
    })

    await waitFor(() => {
      expect(result.current.error).toContain('stream failure')
    })
  })
})
