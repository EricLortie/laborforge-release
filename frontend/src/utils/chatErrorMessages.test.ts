import { describe, it, expect } from 'vitest'
import { classifyChatError, getChatErrorMessage } from './chatErrorMessages'

describe('classifyChatError — HTTP status is authoritative', () => {
  it('classifies a 503 as provider_unavailable, never "check your internet"', () => {
    const c = classifyChatError('HTTP 503 Service Unavailable')
    expect(c.category).toBe('provider_unavailable')
    expect(c.minimalMessage.toLowerCase()).not.toContain('internet')
  })

  it('a 5xx wins even when the message also contains network-ish words', () => {
    // This is the real prod case: the GCP LB cuts the SSE stream and the
    // browser surfaces a 503 alongside a generic "connection"/"fetch" string.
    // The status must win so the user is not blamed for a server error.
    const c = classifyChatError('HTTP 503; the connection to the server failed (fetch failed)')
    expect(c.category).toBe('provider_unavailable')
    expect(c.minimalMessage.toLowerCase()).not.toContain('internet')
  })

  it('maps 504 to timeout and 429 to rate_limited', () => {
    expect(classifyChatError('HTTP 504 Gateway Timeout').category).toBe('timeout')
    expect(classifyChatError('HTTP 429 Too Many Requests').category).toBe('rate_limited')
  })

  it('still treats a genuine statusless network failure as network', () => {
    // No HTTP status present → a real client-side connectivity problem.
    const c = classifyChatError('network error: connection refused')
    expect(c.category).toBe('network')
  })
})

describe('getChatErrorMessage — public users never see "check your internet" for a 503', () => {
  it('returns the provider-unavailable minimal message for a 503', () => {
    const msg = getChatErrorMessage('HTTP 503 Service Unavailable', { userRole: 'public' })
    expect(msg.toLowerCase()).not.toContain('internet')
    expect(msg.toLowerCase()).toContain('unavailable')
  })
})
