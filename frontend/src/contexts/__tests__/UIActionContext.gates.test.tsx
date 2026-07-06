/**
 * Tests for the runtime enforcement of an agent's declarative UI surface.
 *
 * Two halves of the same context:
 *   - buildResourceGate(surface) → ResourceGate used by UIResourceRenderer
 *     to block `_meta.ui` URIs the agent didn't declare in its
 *     `ui_components` allow-list.
 *   - buildPolicyGate(surface) → policyGate fed into
 *     useChatUIActionDispatcher to block tool/prompt/synthetic-turn
 *     dispatches the agent's `ui_action_policy` doesn't permit.
 *
 * Both default to fail-open when the surface is missing (preserves the
 * pre-2026-05 behavior for agents that haven't opted into the strict
 * declarative model). Both fail-loud when the surface is present but the
 * input isn't covered — they return a string reason so the UI can show
 * the user *why* something didn't render or dispatch.
 *
 * Run with: npm test
 */

import { describe, expect, it, vi } from 'vitest'
import {
  buildPolicyGate,
  buildResourceGate,
  defaultResourceGate,
} from '../UIActionContext'

// ---------------------------------------------------------------------------
// Resource gate
// ---------------------------------------------------------------------------

describe('buildResourceGate', () => {
  it('returns the default permissive gate when surface is null', () => {
    const gate = buildResourceGate(null)
    expect(gate('ui://polygone-ui/anything')).toBe(true)
    expect(gate('ui://random/whatever')).toBe(true)
  })

  it('returns the default permissive gate when surface has no components key', () => {
    const gate = buildResourceGate({})
    expect(gate('ui://polygone-ui/anything')).toBe(true)
  })

  it('blocks all URIs when components is an empty array (explicit lockdown)', () => {
    const gate = buildResourceGate({ components: [] })
    const verdict = gate('ui://polygone-ui/simulation-surface')
    expect(typeof verdict).toBe('string')
    expect(verdict).toMatch(/not declared/i)
  })

  it('allows declared URIs and blocks undeclared ones with a reason', () => {
    const gate = buildResourceGate({
      components: [
        { resource_uri: 'ui://polygone-ui/simulation-surface' },
        { resource_uri: 'ui://polygone-ui/event-feed' },
      ],
    })
    expect(gate('ui://polygone-ui/simulation-surface')).toBe(true)
    expect(gate('ui://polygone-ui/event-feed')).toBe(true)

    const blocked = gate('ui://polygone-ui/topology-overview')
    expect(typeof blocked).toBe('string')
    expect(blocked).toContain('topology-overview')
  })

  it('treats undefined components as missing declaration (allow all)', () => {
    const gate = buildResourceGate({ components: undefined })
    expect(gate('ui://anything/anything')).toBe(true)
  })

  it('ignores components entries without a resource_uri (defensive)', () => {
    const gate = buildResourceGate({
      components: [
        { name: 'no-uri' } as any,
        { resource_uri: 'ui://polygone-ui/event-feed' },
      ],
    })
    expect(gate('ui://polygone-ui/event-feed')).toBe(true)
    expect(typeof gate('ui://anything/anything')).toBe('string')
  })

  it('exports a usable defaultResourceGate that always allows', () => {
    expect(defaultResourceGate('ui://x/y')).toBe(true)
    expect(defaultResourceGate('ui://a/b')).toBe(true)
  })
})

// ---------------------------------------------------------------------------
// Policy gate
// ---------------------------------------------------------------------------

describe('buildPolicyGate', () => {
  it('returns undefined when surface is null (DEFAULT-ALLOW)', () => {
    expect(buildPolicyGate(null)).toBeUndefined()
  })

  it('returns undefined when surface has no action_policy', () => {
    expect(buildPolicyGate({ components: [] })).toBeUndefined()
  })

  it('blocks tool dispatches when allow_tool_calls is empty', () => {
    const gate = buildPolicyGate({
      action_policy: { allow_tool_calls: [] },
    })!
    const verdict = gate({
      type: 'tool',
      payload: { toolName: 'unknown_tool', params: {} },
    } as any)
    expect(typeof verdict).toBe('string')
    expect(verdict).toContain('unknown_tool')
    expect(verdict).toMatch(/not permitted/i)
  })

  it('allows any tool when allow_tool_calls is the wildcard', () => {
    const gate = buildPolicyGate({
      action_policy: { allow_tool_calls: ['*'] },
    })!
    expect(
      gate({ type: 'tool', payload: { toolName: 'arbitrary' } } as any),
    ).toBe(true)
  })

  it('allows listed tools and blocks unlisted ones', () => {
    const gate = buildPolicyGate({
      action_policy: { allow_tool_calls: ['get_simulation_surface'] },
    })!
    expect(
      gate({
        type: 'tool',
        payload: { toolName: 'get_simulation_surface' },
      } as any),
    ).toBe(true)
    const blocked = gate({
      type: 'tool',
      payload: { toolName: 'archive_entity' },
    } as any)
    expect(blocked).toContain('archive_entity')
  })

  it('handles tool dispatch with missing toolName (no crash, structured reason)', () => {
    const gate = buildPolicyGate({
      action_policy: { allow_tool_calls: ['anything'] },
    })!
    const verdict = gate({ type: 'tool', payload: {} } as any)
    expect(typeof verdict).toBe('string')
    expect(verdict).toMatch(/missing toolName/i)
  })

  it('allows prompts when allow_prompts is true (default)', () => {
    const gate = buildPolicyGate({
      action_policy: { allow_prompts: true },
    })!
    expect(
      gate({ type: 'prompt', payload: { prompt: 'hi' } } as any),
    ).toBe(true)
  })

  it('blocks prompts when allow_prompts is explicitly false', () => {
    const gate = buildPolicyGate({
      action_policy: { allow_prompts: false },
    })!
    const verdict = gate({
      type: 'prompt',
      payload: { prompt: 'hi' },
    } as any)
    expect(typeof verdict).toBe('string')
    expect(verdict).toMatch(/prompt actions disabled/i)
  })

  it('blocks synthetic_turn dispatches when allow_synthetic_turns is false', () => {
    const gate = buildPolicyGate({
      action_policy: { allow_synthetic_turns: false },
    })!
    const verdict = gate({
      type: 'synthetic_turn',
      payload: { summary: 'x' },
    } as any)
    expect(typeof verdict).toBe('string')
    expect(verdict).toMatch(/synthetic turns disabled/i)
  })

  it('never gates link / notify / intent (host-side concerns)', () => {
    const gate = buildPolicyGate({
      action_policy: { allow_tool_calls: [] },
    })!
    expect(
      gate({ type: 'link', payload: { url: 'https://x.org' } } as any),
    ).toBe(true)
    expect(
      gate({ type: 'notify', payload: { message: 'x' } } as any),
    ).toBe(true)
    expect(
      gate({
        type: 'intent',
        payload: { intent: 'open_panel' },
      } as any),
    ).toBe(true)
  })
})
