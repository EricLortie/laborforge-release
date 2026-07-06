import { describe, expect, it } from 'vitest'

import { primaryAgentChatEligible } from '../ecosystemCardChat'

/**
 * The ecosystem card's footer shows a direct Chat CTA (instead of Follow) only
 * when the primary agent's chat policy allows it AND the ecosystem permits
 * interaction. Mirrors PublicAgentCard's rule.
 */
describe('primaryAgentChatEligible', () => {
  it('is true for a chat-enabled agent in an interactive ecosystem', () => {
    expect(
      primaryAgentChatEligible({ chat_enabled: true, chat_policy: 'rate_limited' }, true),
    ).toBe(true)
    // can_interact undefined (not explicitly false) still counts as interactive.
    expect(primaryAgentChatEligible({ chat_enabled: true }, undefined)).toBe(true)
  })

  it('is false when there is no primary agent', () => {
    expect(primaryAgentChatEligible(undefined, true)).toBe(false)
    expect(primaryAgentChatEligible(null, true)).toBe(false)
  })

  it('is false when chat is disabled by policy or flag', () => {
    expect(
      primaryAgentChatEligible({ chat_enabled: true, chat_policy: 'disabled' }, true),
    ).toBe(false)
    expect(primaryAgentChatEligible({ chat_enabled: false }, true)).toBe(false)
  })

  it('is false when the ecosystem does not permit interaction', () => {
    expect(
      primaryAgentChatEligible({ chat_enabled: true, chat_policy: 'rate_limited' }, false),
    ).toBe(false)
  })
})
