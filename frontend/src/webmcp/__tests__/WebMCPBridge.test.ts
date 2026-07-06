import { beforeEach, describe, expect, it, vi } from 'vitest'

async function loadBridge() {
  vi.resetModules()

  const modelContext = {
    provideContext: vi.fn(),
    registerTool: vi.fn(),
    unregisterTool: vi.fn(),
    clearContext: vi.fn(),
  }

  Object.defineProperty(window.navigator, 'modelContext', {
    value: modelContext,
    configurable: true,
  })

  const module = await import('../WebMCPBridge')
  return {
    modelContext,
    bridge: module.getWebMCPBridge(),
  }
}

describe('WebMCPBridge', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('registers an agent-focused catalog for agent detail pages', async () => {
    const { bridge, modelContext } = await loadBridge()

    await bridge.registerForContext({
      page: 'agent-detail',
      pathname: '/discover/agents/test-agent',
      isAuthenticated: false,
    })

    const provided = modelContext.provideContext.mock.calls[0][0].tools.map((tool: { name: string }) => tool.name)

    expect(provided).toContain('laborforge_get_agent_detail')
    expect(provided).toContain('laborforge_search_agents')
    expect(provided).not.toContain('laborforge_browse_media')
    expect(provided).not.toContain('laborforge_browse_jobs')
    expect(bridge.getToolNames()).toEqual(provided)
  })

  it('registers workflow tools instead of the full public catalog', async () => {
    const { bridge, modelContext } = await loadBridge()

    await bridge.registerForContext({
      page: 'discover-workflows',
      pathname: '/discover/workflows',
      isAuthenticated: false,
    })

    const provided = modelContext.provideContext.mock.calls[0][0].tools.map((tool: { name: string }) => tool.name)

    expect(provided).toContain('laborforge_browse_workflows')
    expect(provided).toContain('laborforge_get_workflow_detail')
    expect(provided).not.toContain('laborforge_search_agents')
    expect(provided).not.toContain('laborforge_browse_media')
  })

  it('clears the registered tool snapshot when context is cleared', async () => {
    const { bridge, modelContext } = await loadBridge()

    await bridge.registerForContext({
      page: 'discover-conversations',
      pathname: '/discover/conversations',
      isAuthenticated: false,
    })
    expect(bridge.getToolCount()).toBeGreaterThan(0)

    bridge.clearContext()

    expect(modelContext.clearContext).toHaveBeenCalled()
    expect(bridge.getToolCount()).toBe(0)
    expect(bridge.getToolNames()).toEqual([])
  })
})
