import { describe, expect, it } from 'vitest'
import { orderAgentsForShowcase } from './agentShowcase'

const agent = (name: string, ecosystem: string, canChat: boolean) => ({
  name,
  ecosystem_slug: ecosystem,
  can_chat: canChat,
})

describe('orderAgentsForShowcase', () => {
  it('round-robins across ecosystems instead of letting one monopolize', () => {
    const ordered = orderAgentsForShowcase([
      agent('a1', 'alpha', true),
      agent('a2', 'alpha', true),
      agent('a3', 'alpha', true),
      agent('b1', 'beta', true),
      agent('c1', 'gamma', true),
    ])

    expect(ordered.slice(0, 3).map((a) => a.ecosystem_slug)).toEqual(['alpha', 'beta', 'gamma'])
    expect(ordered).toHaveLength(5)
  })

  it('puts chat-ready agents first within an ecosystem without dropping anyone', () => {
    const ordered = orderAgentsForShowcase([
      agent('paused-popular', 'alpha', false),
      agent('ready-second', 'alpha', true),
      agent('paused-third', 'alpha', false),
    ])

    expect(ordered.map((a) => a.name)).toEqual([
      'ready-second',
      'paused-popular',
      'paused-third',
    ])
  })

  it('keeps popularity order within each readiness band', () => {
    const ordered = orderAgentsForShowcase([
      agent('ready-1', 'alpha', true),
      agent('ready-2', 'alpha', true),
      agent('paused-1', 'alpha', false),
      agent('paused-2', 'alpha', false),
    ])

    expect(ordered.map((a) => a.name)).toEqual(['ready-1', 'ready-2', 'paused-1', 'paused-2'])
  })

  it('falls back to chat_enabled when can_chat is absent and handles empty input', () => {
    expect(orderAgentsForShowcase([])).toEqual([])

    const ordered = orderAgentsForShowcase([
      { name: 'off', ecosystem_slug: 'alpha', chat_enabled: false },
      { name: 'on', ecosystem_slug: 'alpha', chat_enabled: true },
    ] as any)

    expect(ordered.map((a: any) => a.name)).toEqual(['on', 'off'])
  })
})
