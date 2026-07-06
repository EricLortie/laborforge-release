import { afterEach, describe, expect, it, vi } from 'vitest'
import { sendConversationMessageStream, sendPublicConversationMessageStream } from '../index'

function createSseResponse(chunks: string[]) {
  const encoder = new TextEncoder()
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk))
      }
      controller.close()
    },
  })

  return {
    ok: true,
    status: 200,
    body: stream,
  } as Response
}

describe('chat streaming api', () => {
  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('handles tenant stream happy path with completion', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      createSseResponse([
        `data: ${JSON.stringify({ type: 'content', content: 'Hello' })}\n\n`,
        `data: ${JSON.stringify({ type: 'end' })}\n\n`,
      ])
    )

    const onChunk = vi.fn()
    const onError = vi.fn()
    const onComplete = vi.fn()
    const onMeta = vi.fn()

    await sendConversationMessageStream(
      'conversation-slug',
      { content: 'Hi', role: 'user', metadata: {} },
      onChunk,
      onError,
      onComplete,
      undefined,
      onMeta,
      { ecosystemId: 1 }
    )

    expect(onChunk).toHaveBeenCalledWith(expect.objectContaining({ type: 'content', content: 'Hello' }))
    expect(onComplete).toHaveBeenCalledTimes(1)
    expect(onError).not.toHaveBeenCalled()
    expect(onMeta).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'streaming_complete',
      })
    )
  })

  it('handles public stream error event', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      createSseResponse([
        `data: ${JSON.stringify({ type: 'error', error: 'rate limited' })}\n\n`,
      ])
    )

    const onChunk = vi.fn()
    const onError = vi.fn()
    const onComplete = vi.fn()

    await sendPublicConversationMessageStream(
      99,
      { content: 'Hi', role: 'user', metadata: {} },
      onChunk,
      onError,
      onComplete
    )

    expect(onError).toHaveBeenCalledWith('rate limited')
    expect(onChunk).not.toHaveBeenCalled()
  })

  it('includes JSON detail when public stream returns non-OK', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue({
      ok: false,
      status: 500,
      headers: new Headers({ 'content-type': 'application/json' }),
      json: async () => ({ detail: 'database system is in recovery mode' }),
    } as unknown as Response)

    const onError = vi.fn()
    await sendPublicConversationMessageStream(
      42,
      { content: 'Hi', role: 'user', metadata: {} },
      vi.fn(),
      onError,
      vi.fn()
    )

    expect(onError).toHaveBeenCalledWith(
      'HTTP 500: database system is in recovery mode'
    )
  })
})
