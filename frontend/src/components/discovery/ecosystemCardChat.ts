/**
 * Footer CTA logic for EcosystemCard, kept in a dependency-light module so it
 * can be unit-tested without dragging the card's heavy component tree (and its
 * react-syntax-highlighter ESM/CJS collection issue) into the test.
 */

export interface PrimaryAgentChatInput {
  chat_enabled: boolean
  chat_policy?: string
}

/**
 * Whether the primary-agent Chat CTA should replace Follow on an ecosystem card.
 * True when the agent's chat policy allows it AND the ecosystem permits
 * interaction (mirrors PublicAgentCard's showChatPrimary rule). Runtime
 * `can_chat` may still be false — the chat page handles unavailable states, so
 * we don't gate the button on it (the card surfaces availability separately).
 */
export function primaryAgentChatEligible(
  primaryAgent: PrimaryAgentChatInput | undefined | null,
  canInteract: boolean | undefined,
): boolean {
  if (!primaryAgent) return false
  const policy =
    primaryAgent.chat_policy || (primaryAgent.chat_enabled === false ? 'disabled' : 'rate_limited')
  const chatEnabled = policy !== 'disabled' && primaryAgent.chat_enabled !== false
  return chatEnabled && canInteract !== false
}
