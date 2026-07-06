/**
 * UIActionContext unit tests
 *
 * These tests cover the chat-bound dispatcher built by
 * `buildChatUIActionDispatcher` — the wire that turns UI artifact actions
 * into real conversation turns. They mock sendMessage / showToast directly
 * instead of standing up the full chat tree so the dispatch contract is
 * pinned independent of useGameChat's evolution.
 */

import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest'
import {
  buildChatUIActionDispatcher,
  defaultUIActionDispatcher,
} from '../UIActionContext'

describe('UIActionContext — chat-bound dispatcher', () => {
  let sendMessage: ReturnType<typeof vi.fn>
  let showToast: ReturnType<typeof vi.fn>
  let openSpy: ReturnType<typeof vi.spyOn>

  beforeEach(() => {
    sendMessage = vi.fn().mockResolvedValue(undefined)
    showToast = vi.fn()
    openSpy = vi
      .spyOn(window, 'open')
      .mockImplementation(() => ({ closed: false } as unknown as Window))
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('forwards prompt actions verbatim to sendMessage', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await dispatch({ type: 'prompt', payload: { prompt: 'What is at risk?' } })
    expect(sendMessage).toHaveBeenCalledTimes(1)
    expect(sendMessage).toHaveBeenCalledWith('What is at risk?')
  })

  it('serializes tool actions as natural-language user turns', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await dispatch({
      type: 'tool',
      payload: { toolName: 'search_docs', params: { q: 'rls' } },
    })
    expect(sendMessage).toHaveBeenCalledTimes(1)
    const sent = sendMessage.mock.calls[0][0]
    expect(sent).toContain('search_docs')
    expect(sent).toContain('"q"')
    expect(sent).toContain('"rls"')
  })

  it('uses the summary field for tool actions when present', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await dispatch({
      type: 'tool',
      payload: {
        toolName: 'archive',
        params: { id: 9 },
        summary: 'Archive entry 9 per audit policy.',
      },
    })
    expect(sendMessage).toHaveBeenCalledWith('Archive entry 9 per audit policy.')
  })

  it('forwards synthetic_turn actions to sendMessage', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await dispatch({
      type: 'synthetic_turn',
      payload: {
        summary: 'Submitted form: name=Eric, role=admin',
        kind: 'form_response',
        data: { name: 'Eric', role: 'admin' },
      },
    })
    expect(sendMessage).toHaveBeenCalledWith(
      'Submitted form: name=Eric, role=admin',
    )
  })

  it('skips empty synthetic_turn summaries', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await dispatch({ type: 'synthetic_turn', payload: { summary: '' } })
    expect(sendMessage).not.toHaveBeenCalled()
  })

  it('opens link actions in a new tab', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await dispatch({ type: 'link', payload: { url: 'https://example.org' } })
    expect(openSpy).toHaveBeenCalledWith(
      'https://example.org',
      '_blank',
      'noopener,noreferrer',
    )
    expect(sendMessage).not.toHaveBeenCalled()
  })

  it('rejects non-http link schemes', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await dispatch({
      type: 'link',
      payload: { url: 'javascript:alert(1)' as any },
    })
    expect(openSpy).not.toHaveBeenCalled()
  })

  it('routes notify actions through showToast', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await dispatch({
      type: 'notify',
      payload: { message: 'Saved.', level: 'success' },
    })
    expect(showToast).toHaveBeenCalledWith('Saved.', 'success')
  })

  it('defaults notify level to info', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await dispatch({ type: 'notify', payload: { message: 'hi' } })
    expect(showToast).toHaveBeenCalledWith('hi', 'info')
  })

  it('routes intents to the provided handler', async () => {
    const onIntent = vi.fn()
    const dispatch = buildChatUIActionDispatcher({
      sendMessage,
      showToast,
      onIntent,
    })
    await dispatch({
      type: 'intent',
      payload: { intent: 'open_panel', params: { id: 1 } },
    })
    expect(onIntent).toHaveBeenCalledTimes(1)
    expect(onIntent.mock.calls[0][0].payload.intent).toBe('open_panel')
  })

  it('suppresses dispatch when policyGate returns false', async () => {
    const dispatch = buildChatUIActionDispatcher({
      sendMessage,
      showToast,
      policyGate: () => false,
    })
    await dispatch({ type: 'prompt', payload: { prompt: 'gated' } })
    expect(sendMessage).not.toHaveBeenCalled()
    expect(showToast).not.toHaveBeenCalled()
  })

  it('surfaces policy denial reason via showToast', async () => {
    const dispatch = buildChatUIActionDispatcher({
      sendMessage,
      showToast,
      policyGate: () => 'Tool not allowed for guest agents.',
    })
    await dispatch({
      type: 'tool',
      payload: { toolName: 'forbidden', params: {} },
    })
    expect(sendMessage).not.toHaveBeenCalled()
    expect(showToast).toHaveBeenCalledWith(
      'Tool not allowed for guest agents.',
      'warning',
    )
  })

  it('does not throw on unknown action types', async () => {
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await expect(
      dispatch({ type: 'unknown' as any, payload: {} as any }),
    ).resolves.toBeUndefined()
    expect(sendMessage).not.toHaveBeenCalled()
  })

  it('swallows sendMessage rejections so a bad dispatch never bubbles', async () => {
    sendMessage.mockRejectedValueOnce(new Error('network'))
    const dispatch = buildChatUIActionDispatcher({ sendMessage, showToast })
    await expect(
      dispatch({ type: 'prompt', payload: { prompt: 'x' } }),
    ).resolves.toBeUndefined()
  })
})

describe('UIActionContext — default (no-chat) dispatcher', () => {
  let openSpy: ReturnType<typeof vi.spyOn>
  let debugSpy: ReturnType<typeof vi.spyOn>

  beforeEach(() => {
    openSpy = vi
      .spyOn(window, 'open')
      .mockImplementation(() => ({ closed: false } as unknown as Window))
    debugSpy = vi.spyOn(console, 'debug').mockImplementation(() => {})
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('opens links when no chat context is mounted', () => {
    defaultUIActionDispatcher({
      type: 'link',
      payload: { url: 'https://example.org' },
    })
    expect(openSpy).toHaveBeenCalled()
  })

  it('does not attempt to dispatch tool/prompt outside chat', () => {
    defaultUIActionDispatcher({
      type: 'tool',
      payload: { toolName: 'x', params: {} },
    })
    defaultUIActionDispatcher({
      type: 'prompt',
      payload: { prompt: 'x' },
    })
    // No throw, no window.open, only debug logging.
    expect(openSpy).not.toHaveBeenCalled()
  })
})
