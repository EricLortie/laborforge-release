/**
 * Source-contract guard for the chat-unavailable messaging on
 * `PublicContentChatSidebar`.
 *
 * The legacy implementation hardcoded "Chat not available for this agent"
 * in the chip and "Chat is not available for this agent in public mode."
 * in the empty-state alert. Both were technically true for
 * `chat_policy=disabled` but misleading for `chat_policy=authenticated`
 * viewed anonymously (chat IS available — viewer just needs to sign in).
 *
 * The backend already returns a policy-specific `chat_unavailable_reason`
 * via `_get_chat_unavailable_reason` in `modules/permissions/access_policy.py`
 * (e.g. "Please sign in to chat with this agent." for `authenticated`
 * viewed anonymously, "You must be a member of this ecosystem to chat..."
 * for `members_only`). The component must surface that string verbatim
 * rather than dropping it for a generic fallback.
 *
 * This is a source-contract test (reads the component file as text and
 * checks for the expected wiring) so it doesn't depend on a React
 * rendering harness, network mocks, or backend stubs — it just pins
 * the architectural intent against a future refactor that might
 * accidentally reintroduce the hardcoded strings.
 */
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'fs'
import { join } from 'path'

const componentPath = join(
  __dirname,
  '..',
  'PublicContentChatSidebar.tsx'
)

const componentSource = readFileSync(componentPath, 'utf-8')

describe('PublicContentChatSidebar — chat-unavailable messaging', () => {
  it('chip reads chat_unavailable_reason from the selected agent', () => {
    // The chip is the warning pill rendered next to the agent selector
    // when canChat is false. It must prefer the backend reason; the
    // generic string is the OR-fallback only.
    expect(componentSource).toMatch(
      /label=\{selectedAgent\?\.chat_unavailable_reason\s*\|\|\s*'Chat not available for this agent'\}/
    )
  })

  it('empty-state alert reads chat_unavailable_reason from the selected agent', () => {
    // The empty-state alert is the larger box rendered in place of the
    // chat panel when canChat is false. Same contract as the chip.
    expect(componentSource).toMatch(
      /\{selectedAgent\.chat_unavailable_reason\s*\|\|\s*\n?\s*'Chat is not available for this agent in public mode\.'\}/
    )
  })

  it('PublicAgent interface declares chat_unavailable_reason', () => {
    // Without the TS field declaration the chip / alert reads above
    // would silently type-narrow to undefined and the OR-fallback
    // would always win. Pin the field so the component genuinely
    // surfaces the backend message.
    expect(componentSource).toMatch(
      /chat_unavailable_reason\?:\s*string\s*\|\s*null/
    )
  })

  it('does not hardcode the legacy generic chip label', () => {
    // The legacy literal must not appear as the SOLE label expression.
    // It's fine as the OR-fallback (`'Chat not available for this agent'`
    // appears once in the chip's fallback expression) but must NOT
    // appear as a bare `label="..."` assignment.
    expect(componentSource).not.toMatch(
      /label="Chat not available for this agent"/
    )
  })
})
