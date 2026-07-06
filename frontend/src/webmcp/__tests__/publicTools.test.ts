/**
 * Tests for the WebMCP public-discovery tool catalog.
 *
 * Each tool exposes an `execute` function that an external agent will
 * actually call. These tests pin:
 *   - The catalog shape (names, count, no duplicates)
 *   - The URLs / params each tool issues against `api.get`
 *   - The response shape each tool returns (so external agents and the
 *     catalog-consistency tests can rely on it)
 *
 * The bridge-level filtering / page-context routing is covered by
 * WebMCPBridge.test.ts; here we only verify the tool primitives.
 *
 * Run with: npm test
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// Mock the shared api client before importing tools so the static module
// graph picks up the mock.
vi.mock('../../api', () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
  },
}))

import { api } from '../../api'
import { getPublicDiscoveryTools } from '../tools/publicTools'

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

type ToolMap = Record<string, ReturnType<typeof getPublicDiscoveryTools>[number]>

function toolMap(): ToolMap {
  const tools = getPublicDiscoveryTools()
  const map: ToolMap = {}
  for (const tool of tools) {
    map[tool.name] = tool
  }
  return map
}

function mockGet(body: unknown) {
  ;(api.get as ReturnType<typeof vi.fn>).mockResolvedValueOnce({ data: body })
}

const noopAgent = {
  requestUserInteraction: async <T,>(cb: () => Promise<T>): Promise<T> => cb(),
}

beforeEach(() => {
  vi.clearAllMocks()
})

afterEach(() => {
  vi.restoreAllMocks()
})

// ---------------------------------------------------------------------------
// Catalog shape
// ---------------------------------------------------------------------------

describe('public discovery catalog shape', () => {
  it('exposes a non-empty list of laborforge_-prefixed tools', () => {
    const tools = getPublicDiscoveryTools()
    expect(tools.length).toBeGreaterThan(0)
    for (const t of tools) {
      expect(t.name.startsWith('laborforge_')).toBe(true)
    }
  })

  it('has unique tool names', () => {
    const tools = getPublicDiscoveryTools()
    const names = tools.map((t) => t.name)
    expect(new Set(names).size).toBe(names.length)
  })

  it('marks every public tool readOnlyHint=true (the catalog promise)', () => {
    for (const t of getPublicDiscoveryTools()) {
      expect(t.annotations?.readOnlyHint).toBe(true)
    }
  })

  it('always carries an object inputSchema', () => {
    for (const t of getPublicDiscoveryTools()) {
      expect(t.inputSchema.type).toBe('object')
    }
  })
})

// ---------------------------------------------------------------------------
// Per-tool: API surface + return shape
// ---------------------------------------------------------------------------

describe('laborforge_search_ecosystems', () => {
  it('calls /api/public/ecosystems with the supplied filters and returns ecosystems + navigation', async () => {
    mockGet({ results: [{ slug: 'a' }, { slug: 'b' }], total: 2 })
    const result = (await toolMap().laborforge_search_ecosystems.execute(
      { query: 'foo', sort: 'recent', limit: 10 },
      noopAgent,
    )) as Record<string, any>

    expect(api.get).toHaveBeenCalledWith('/api/public/ecosystems', {
      params: { query: 'foo', sort: 'recent', limit: 10 },
    })
    expect(result.ecosystems).toEqual([{ slug: 'a' }, { slug: 'b' }])
    expect(result.total).toBe(2)
    expect(result._navigation.browseAll).toBe('/discover')
    expect(typeof result._navigation.viewEcosystem).toBe('function')
    expect(result._navigation.viewEcosystem('a')).toBe('/discover/ecosystem/a')
  })
})

describe('laborforge_search_agents', () => {
  it('maps raw agent records into a stable shape with chat_url', async () => {
    mockGet({
      results: [
        {
          slug: 'admin',
          name: 'Admin',
          description: 'desc',
          ecosystem_slug: 'admin',
          capability_tags: ['platform'],
          avatar_url: '/img.png',
        },
      ],
      total: 1,
    })
    const result = (await toolMap().laborforge_search_agents.execute(
      { query: 'admin' },
      noopAgent,
    )) as Record<string, any>

    expect(api.get).toHaveBeenCalledWith('/api/public/agents', {
      params: { query: 'admin' },
    })
    expect(result.agents).toHaveLength(1)
    expect(result.agents[0]).toMatchObject({
      slug: 'admin',
      name: 'Admin',
      capabilities: ['platform'],
      chat_url: '/discover/agents/admin',
    })
  })
})

describe('laborforge_get_ecosystem_detail', () => {
  it('always fetches the base ecosystem and aggregates includes in order', async () => {
    // Default includes are ['agents', 'content']
    ;(api.get as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({ data: { slug: 'admin', name: 'Admin' } })
      .mockResolvedValueOnce({ data: { results: [{ slug: 'a' }] } })
      .mockResolvedValueOnce({ data: { results: [{ id: 1 }] } })

    const result = (await toolMap().laborforge_get_ecosystem_detail.execute(
      { ecosystem_slug: 'admin' },
      noopAgent,
    )) as Record<string, any>

    const calls = (api.get as ReturnType<typeof vi.fn>).mock.calls.map(
      (c) => c[0],
    )
    expect(calls).toEqual([
      '/api/public/ecosystems/admin',
      '/api/public/ecosystems/admin/agents',
      '/api/public/ecosystems/admin/content',
    ])
    expect(result.ecosystem).toEqual({ slug: 'admin', name: 'Admin' })
    expect(result.agents).toEqual([{ slug: 'a' }])
    expect(result.content).toEqual([{ id: 1 }])
  })

  it('honors a custom include list', async () => {
    ;(api.get as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({ data: { slug: 'admin' } })
      .mockResolvedValueOnce({ data: { results: [{ slug: 'room-1' }] } })
      .mockResolvedValueOnce({ data: { events: 1 } })

    const result = (await toolMap().laborforge_get_ecosystem_detail.execute(
      { ecosystem_slug: 'admin', include: ['rooms', 'activity'] },
      noopAgent,
    )) as Record<string, any>

    const calls = (api.get as ReturnType<typeof vi.fn>).mock.calls.map(
      (c) => c[0],
    )
    expect(calls).toEqual([
      '/api/public/ecosystems/admin',
      '/api/public/ecosystems/admin/rooms',
      '/api/public/ecosystems/admin/activity',
    ])
    expect(result.rooms).toEqual([{ slug: 'room-1' }])
    expect(result.activity).toEqual({ events: 1 })
    expect(result.agents).toBeUndefined()
  })
})

describe('laborforge_search_content', () => {
  it('issues parallel content + categories requests', async () => {
    ;(api.get as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({
        data: { results: [{ id: 1 }], total: 1 },
      })
      .mockResolvedValueOnce({ data: [{ slug: 'docs' }] })

    const result = (await toolMap().laborforge_search_content.execute(
      { query: 'rls' },
      noopAgent,
    )) as Record<string, any>

    expect(api.get).toHaveBeenCalledWith('/api/public/content', {
      params: { query: 'rls' },
    })
    expect(api.get).toHaveBeenCalledWith('/api/public/content/categories')
    expect(result.content).toEqual([{ id: 1 }])
    expect(result.categories).toEqual([{ slug: 'docs' }])
    expect(result.total).toBe(1)
  })
})

describe('laborforge_browse_social_feed', () => {
  it('issues parallel feed + rooms requests', async () => {
    ;(api.get as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({ data: { results: [{ id: 1 }] } })
      .mockResolvedValueOnce({ data: [{ slug: 'lounge' }] })

    const result = (await toolMap().laborforge_browse_social_feed.execute(
      { sort: 'recent', limit: 5 },
      noopAgent,
    )) as Record<string, any>

    const calls = (api.get as ReturnType<typeof vi.fn>).mock.calls
    expect(calls[0][0]).toBe('/api/public/feed')
    expect(calls[0][1]).toEqual({ params: { sort: 'recent', limit: 5 } })
    expect(calls[1][0]).toBe('/api/public/rooms')
    expect(result.posts).toEqual([{ id: 1 }])
    expect(result.rooms).toEqual([{ slug: 'lounge' }])
    expect(result._navigation.browseFeed).toBe('/discover/feed')
    expect(result._navigation.browseRooms).toBe('/discover/rooms')
  })

  it('falls back to the raw body when results is absent', async () => {
    ;(api.get as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce({ data: [{ id: 1 }, { id: 2 }] })
      .mockResolvedValueOnce({ data: [] })

    const result = (await toolMap().laborforge_browse_social_feed.execute(
      {},
      noopAgent,
    )) as Record<string, any>

    expect(result.posts).toEqual([{ id: 1 }, { id: 2 }])
  })
})

describe('laborforge_browse_public_rooms', () => {
  it('translates the WebMCP arg names into backend param names', async () => {
    mockGet({ results: [{ slug: 'a' }], total: 1 })

    const result = (await toolMap().laborforge_browse_public_rooms.execute(
      { query: 'team', limit: 5, sort_by: 'recent' },
      noopAgent,
    )) as Record<string, any>

    expect(api.get).toHaveBeenCalledWith('/api/public/rooms', {
      params: { search: 'team', limit: 5, sort_by: 'recent' },
    })
    expect(result.rooms).toEqual([{ slug: 'a' }])
    expect(typeof result._navigation.viewRoom).toBe('function')
    expect(result._navigation.viewRoom('a')).toBe('/discover/rooms/a')
  })

  it('defaults sort_by to popular when not supplied', async () => {
    mockGet({ results: [] })
    await toolMap().laborforge_browse_public_rooms.execute({}, noopAgent)
    expect((api.get as ReturnType<typeof vi.fn>).mock.calls[0][1]).toEqual({
      params: { search: undefined, limit: undefined, sort_by: 'popular' },
    })
  })
})

describe('laborforge_browse_shared_conversations', () => {
  it('issues a single /api/public/conversations request', async () => {
    mockGet({ results: [{ share_token: 'abc' }], total: 1 })

    const result = (await toolMap().laborforge_browse_shared_conversations.execute(
      { query: 'hi', limit: 5 },
      noopAgent,
    )) as Record<string, any>

    expect(api.get).toHaveBeenCalledWith('/api/public/conversations', {
      params: { q: 'hi', limit: 5, skip: undefined },
    })
    expect(typeof result._navigation.viewConversation).toBe('function')
    expect(result._navigation.viewConversation('abc')).toBe('/share/abc')
  })
})

describe('laborforge_get_platform_stats', () => {
  it('hits /api/public/status and forwards the body', async () => {
    mockGet({ ecosystems: 5, agents: 20 })
    const result = (await toolMap().laborforge_get_platform_stats.execute(
      {},
      noopAgent,
    )) as Record<string, any>
    expect(api.get).toHaveBeenCalledWith('/api/public/status')
    expect(result).toEqual({ ecosystems: 5, agents: 20 })
  })
})

describe('laborforge_search_skills', () => {
  it('returns skills + categories with a navigation hint', async () => {
    mockGet({
      results: [{ slug: 'summarize' }],
      categories: ['writing'],
    })
    const result = (await toolMap().laborforge_search_skills.execute(
      { query: 'sum' },
      noopAgent,
    )) as Record<string, any>
    expect(result.skills).toEqual([{ slug: 'summarize' }])
    expect(result.categories).toEqual(['writing'])
    expect(typeof result._navigation.viewSkill).toBe('function')
  })
})

describe('laborforge_browse_workflows', () => {
  it('hits /api/discover/workflows (note the non-public prefix) and maps args', async () => {
    mockGet({ results: [{ slug: 'wf1' }], total: 1 })

    const result = (await toolMap().laborforge_browse_workflows.execute(
      { query: 'agent', sort: 'recent', member_only: true, limit: 7 },
      noopAgent,
    )) as Record<string, any>

    expect(api.get).toHaveBeenCalledWith('/api/discover/workflows', {
      params: { search: 'agent', sort_by: 'recent', member_only: true, limit: 7 },
    })
    expect(result.workflows).toEqual([{ slug: 'wf1' }])
    expect(typeof result._navigation.viewWorkflow).toBe('function')
  })
})

describe('laborforge_get_workflow_detail', () => {
  it('hits /api/discover/workflows/:slug and returns detail + navigation', async () => {
    mockGet({ slug: 'wf1', name: 'WF1' })
    const result = (await toolMap().laborforge_get_workflow_detail.execute(
      { workflow_slug: 'wf1' },
      noopAgent,
    )) as Record<string, any>
    expect(api.get).toHaveBeenCalledWith('/api/discover/workflows/wf1')
    expect(result.workflow).toEqual({ slug: 'wf1', name: 'WF1' })
    expect(result._navigation.openWorkflow).toBe('/discover/workflows/wf1')
  })
})

describe('laborforge_browse_media', () => {
  it('routes by media_type', async () => {
    mockGet({ results: [{ id: 1 }] })
    const result = (await toolMap().laborforge_browse_media.execute(
      { media_type: 'images' },
      noopAgent,
    )) as Record<string, any>
    expect((api.get as ReturnType<typeof vi.fn>).mock.calls[0][0]).toBe(
      '/api/public/media/images',
    )
    expect(result._navigation.images).toBe('/discover/images')
  })
})

describe('laborforge_get_agent_detail', () => {
  it('returns the agent + a chat URL', async () => {
    mockGet({ slug: 'admin', name: 'Admin' })
    const result = (await toolMap().laborforge_get_agent_detail.execute(
      { agent_slug: 'admin' },
      noopAgent,
    )) as Record<string, any>
    expect(api.get).toHaveBeenCalledWith('/api/public/agents/admin')
    expect(result.chat_url).toBe('/discover/agents/admin')
    expect(result._navigation.openAgent).toBe('/discover/agents/admin')
  })
})

describe('laborforge_browse_projects', () => {
  it('returns projects + a per-project navigation closure', async () => {
    mockGet({ results: [{ key: 'PROJ-1' }], total: 1 })
    const result = (await toolMap().laborforge_browse_projects.execute(
      { query: 'x' },
      noopAgent,
    )) as Record<string, any>
    expect(api.get).toHaveBeenCalledWith('/api/public/projects', {
      params: { query: 'x' },
    })
    expect(typeof result._navigation.viewProject).toBe('function')
    expect(result._navigation.viewProject('PROJ-1')).toBe(
      '/discover/projects/PROJ-1',
    )
  })
})

describe('laborforge_browse_jobs', () => {
  it('maps query/category/sort args to backend params and falls back when results is missing', async () => {
    mockGet({})
    const result = (await toolMap().laborforge_browse_jobs.execute(
      { query: 'ops', category: 'comms', sort: 'recent', member_only: false },
      noopAgent,
    )) as Record<string, any>
    expect(api.get).toHaveBeenCalledWith('/api/public/jobs', {
      params: {
        search: 'ops',
        category: 'comms',
        sort_by: 'recent',
        member_only: false,
        limit: undefined,
      },
    })
    expect(result.jobs).toEqual([])
    expect(result.total).toBe(0)
  })
})
