/**
 * Tests for the tool-trigger resolver — the runtime piece that lets the
 * platform synthesize a `_meta.ui` hint from an agent's declared
 * `ui_components.triggers.tool_results_matching` when a tool result
 * doesn't ship its own meta. This is the zero-tenant-code path for
 * tying tools to inline UI.
 *
 * Run with: npm test
 */

import { describe, expect, it } from 'vitest'
import {
  buildToolTriggerResolver,
  defaultToolTriggerResolver,
} from '../UIActionContext'

describe('buildToolTriggerResolver', () => {
  it('returns the default null-resolver when surface is null', () => {
    const resolver = buildToolTriggerResolver(null)
    expect(resolver({ tool_name: 'AnyTool' })).toBeNull()
  })

  it('returns the default resolver when components is empty', () => {
    const resolver = buildToolTriggerResolver({ components: [] })
    expect(resolver({ tool_name: 'AnyTool' })).toBeNull()
  })

  it('returns the default resolver when no component has a trigger', () => {
    const resolver = buildToolTriggerResolver({
      components: [
        { resource_uri: 'ui://ecosystem-ui/polygone/a' },
        { resource_uri: 'ui://ecosystem-ui/polygone/b' },
      ],
    })
    expect(resolver({ tool_name: 'AnyTool' })).toBeNull()
  })

  it('matches an exact server+tool trigger', () => {
    const resolver = buildToolTriggerResolver({
      components: [
        {
          resource_uri: 'ui://ecosystem-ui/polygone/simulation-surface',
          triggers: {
            tool_results_matching: {
              mcp_server: 'liminal-game',
              tool_name: 'GetSimulationSurface',
            },
          },
        },
      ],
    })
    const uri = resolver({
      mcp_server: 'liminal-game',
      tool_name: 'GetSimulationSurface',
    })
    expect(uri).toBe('ui://ecosystem-ui/polygone/simulation-surface')
  })

  it('returns null when only the server matches but tool name does not', () => {
    const resolver = buildToolTriggerResolver({
      components: [
        {
          resource_uri: 'ui://ecosystem-ui/polygone/sim',
          triggers: {
            tool_results_matching: {
              mcp_server: 'liminal-game',
              tool_name: 'GetSimulationSurface',
            },
          },
        },
      ],
    })
    expect(
      resolver({ mcp_server: 'liminal-game', tool_name: 'GetEventFeed' }),
    ).toBeNull()
  })

  it('server-only triggers act as a wildcard for tool name', () => {
    const resolver = buildToolTriggerResolver({
      components: [
        {
          resource_uri: 'ui://ecosystem-ui/polygone/any-liminal',
          triggers: {
            tool_results_matching: { mcp_server: 'liminal-game' },
          },
        },
      ],
    })
    expect(
      resolver({ mcp_server: 'liminal-game', tool_name: 'AnythingHere' }),
    ).toBe('ui://ecosystem-ui/polygone/any-liminal')
    expect(
      resolver({ mcp_server: 'other-game', tool_name: 'AnythingHere' }),
    ).toBeNull()
  })

  it('tool-name-only triggers act as a wildcard for server', () => {
    const resolver = buildToolTriggerResolver({
      components: [
        {
          resource_uri: 'ui://ecosystem-ui/polygone/anything-named-foo',
          triggers: { tool_results_matching: { tool_name: 'GetFoo' } },
        },
      ],
    })
    expect(
      resolver({ mcp_server: 'liminal-game', tool_name: 'GetFoo' }),
    ).toBe('ui://ecosystem-ui/polygone/anything-named-foo')
    expect(
      resolver({ mcp_server: 'other-server', tool_name: 'GetFoo' }),
    ).toBe('ui://ecosystem-ui/polygone/anything-named-foo')
  })

  it('first matching component wins when multiple match', () => {
    const resolver = buildToolTriggerResolver({
      components: [
        {
          resource_uri: 'ui://ecosystem-ui/polygone/specific',
          triggers: {
            tool_results_matching: {
              mcp_server: 'liminal-game',
              tool_name: 'GetFoo',
            },
          },
        },
        {
          resource_uri: 'ui://ecosystem-ui/polygone/generic',
          triggers: {
            tool_results_matching: { mcp_server: 'liminal-game' },
          },
        },
      ],
    })
    expect(
      resolver({ mcp_server: 'liminal-game', tool_name: 'GetFoo' }),
    ).toBe('ui://ecosystem-ui/polygone/specific')
  })

  it('skips components with missing resource_uri', () => {
    const resolver = buildToolTriggerResolver({
      components: [
        {
          triggers: {
            tool_results_matching: { mcp_server: 'liminal-game' },
          },
        } as any,
        {
          resource_uri: 'ui://ecosystem-ui/polygone/usable',
          triggers: {
            tool_results_matching: { mcp_server: 'liminal-game' },
          },
        },
      ],
    })
    expect(
      resolver({ mcp_server: 'liminal-game', tool_name: 'X' }),
    ).toBe('ui://ecosystem-ui/polygone/usable')
  })

  it('returns null for an empty call descriptor', () => {
    const resolver = buildToolTriggerResolver({
      components: [
        {
          resource_uri: 'ui://ecosystem-ui/polygone/x',
          triggers: { tool_results_matching: { mcp_server: 'liminal-game' } },
        },
      ],
    })
    expect(resolver({})).toBeNull()
    expect(resolver({ mcp_server: undefined, tool_name: undefined })).toBeNull()
  })

  it('exports a default resolver that always returns null', () => {
    expect(defaultToolTriggerResolver({ tool_name: 'X' })).toBeNull()
    expect(defaultToolTriggerResolver({ mcp_server: 'Y' })).toBeNull()
  })
})
