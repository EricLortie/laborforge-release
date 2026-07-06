import { describe, expect, it } from 'vitest'
import type { SharedConversationMessage } from '../api'
import { mapSharedApiMessagesToGameMessages } from './sharedConversationMapping'

describe('mapSharedApiMessagesToGameMessages', () => {
  it('maps user and agent rows with ids and tool metadata', () => {
    const api: SharedConversationMessage[] = [
      {
        id: 1,
        role: 'user',
        sender: 'User',
        content: 'Hello',
        created_at: '2026-01-01T00:00:00.000Z',
      },
      {
        id: 2,
        role: 'assistant',
        sender: 'Agent',
        content: 'Hi',
        created_at: '2026-01-01T00:00:01.000Z',
        has_tool_usage: true,
        tools_used: ['search'],
      },
    ]
    const out = mapSharedApiMessagesToGameMessages(api)
    expect(out).toHaveLength(2)
    expect(out[0].sender).toBe('user')
    expect(out[0].id).toBe(1)
    expect(out[1].sender).toBe('agent')
    expect(out[1].has_tool_usage).toBe(true)
    expect(out[1].tool_usage_details?.[0]?.tool_name).toBe('search')
  })

  it('maps content_type from the API when present', () => {
    const api: SharedConversationMessage[] = [
      {
        id: 1,
        role: 'user',
        sender: 'User',
        content: 'Transcribe this',
        content_type: 'voice',
        created_at: '2026-01-01T00:00:00.000Z',
      },
    ]
    const out = mapSharedApiMessagesToGameMessages(api)
    expect(out[0].content_type).toBe('voice')
  })

  it('maps tool_usage_details and artifacts from API when present', () => {
    const api: SharedConversationMessage[] = [
      {
        id: 3,
        role: 'assistant',
        sender: 'Beta',
        content: 'Done',
        created_at: '2026-01-01T00:00:02.000Z',
        tool_usage_details: [{ tool_name: 'lookup', status: 'completed', tool_output: 'result' }],
        artifacts: [{ type: 'note', data: 'x' }],
      },
    ]
    const out = mapSharedApiMessagesToGameMessages(api)
    expect(out[0].tool_usage_details?.[0]?.tool_output).toBe('result')
    expect(Array.isArray(out[0].metadata?.artifacts)).toBe(true)
  })
})
