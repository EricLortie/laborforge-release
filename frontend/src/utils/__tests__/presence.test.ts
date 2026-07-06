import { describe, expect, it } from 'vitest'

import { agentChatPresence, humanPresence, ownPresence } from '../presence'

describe('agentChatPresence', () => {
  it('maps available/green → success', () => {
    expect(agentChatPresence({ chat_status: 'available', chat_status_color: 'green' })).toEqual({
      tone: 'success',
      label: 'Good to chat',
    })
  })

  it('maps restricted/yellow → warning', () => {
    expect(agentChatPresence({ chat_status: 'restricted', chat_status_color: 'yellow' })).toEqual({
      tone: 'warning',
      label: 'Limited availability',
    })
  })

  it('maps unavailable/red → error', () => {
    expect(agentChatPresence({ chat_status: 'unavailable', chat_status_color: 'red' })).toEqual({
      tone: 'error',
      label: 'Not available to chat',
    })
  })

  it('derives tone from chat_status when color is missing', () => {
    expect(agentChatPresence({ chat_status: 'restricted' })?.tone).toBe('warning')
  })

  it('returns null when chat_status is absent (never guesses)', () => {
    expect(agentChatPresence({})).toBeNull()
    expect(agentChatPresence({ chat_status: null })).toBeNull()
    expect(agentChatPresence({ chat_status: 'bogus' })).toBeNull()
  })
})

describe('humanPresence', () => {
  it('online → success', () => {
    expect(humanPresence('online')).toEqual({ tone: 'success', label: 'Online now' })
  })

  it('away → warning', () => {
    expect(humanPresence('away')?.tone).toBe('warning')
  })

  it('offline → neutral', () => {
    expect(humanPresence('offline')?.tone).toBe('neutral')
  })

  it('hidden → null (privacy: never render an opted-out dot)', () => {
    expect(humanPresence('hidden')).toBeNull()
  })

  it('undefined → null', () => {
    expect(humanPresence(undefined)).toBeNull()
  })
})

describe('ownPresence', () => {
  it('online + visible-to-others → plain online label', () => {
    expect(ownPresence('online', true)).toEqual({ tone: 'success', label: 'Online now' })
  })

  it('online + hidden-from-others → notes only-you visibility', () => {
    expect(ownPresence('online', false)).toEqual({
      tone: 'success',
      label: 'Online now · only you can see this',
    })
  })

  it('offline is still shown to self (privacy gate only affects others)', () => {
    expect(ownPresence('offline', false)).toEqual({
      tone: 'neutral',
      label: 'Offline · only you can see this',
    })
  })

  it('away keeps the warning tone', () => {
    expect(ownPresence('away', true)?.tone).toBe('warning')
  })

  it('hidden/undefined → null (nothing to render)', () => {
    expect(ownPresence('hidden', true)).toBeNull()
    expect(ownPresence(undefined, false)).toBeNull()
  })
})
