/**
 * Tests for mcpResourceClient — the Phase-2 frontend MCP client that
 * replaces the legacy ad-hoc `/mcp/{server}/ui/{component}` fetch with a
 * proper `resources/read` call.
 *
 * Run with: npm test
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  __resetMcpResourceClientForTests,
  ensureSession,
  readResource,
} from '../mcpResourceClient'

type FetchInit = { method?: string; headers?: Record<string, string>; body?: string }

function mockFetch(impl: (url: string, init?: FetchInit) => Promise<Response>) {
  const fetchMock = vi.fn(impl as any)
  ;(global as any).fetch = fetchMock
  return fetchMock
}

function jsonResponse(body: any, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: 'OK',
    headers: new Headers({ 'content-type': 'application/json' }),
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response
}

function htmlResponse(body: string, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText: 'OK',
    headers: new Headers({ 'content-type': 'text/html' }),
    json: async () => ({}),
    text: async () => body,
  } as unknown as Response
}

beforeEach(() => {
  __resetMcpResourceClientForTests()
  localStorage.clear()
})

afterEach(() => {
  vi.restoreAllMocks()
  delete (global as any).fetch
})

// ---------------------------------------------------------------------------
// readResource — primary path
// ---------------------------------------------------------------------------

describe('readResource — preferred resources/read path', () => {
  it('GETs /api/mcp/{server}/resources/read?uri=...', async () => {
    const fetchMock = mockFetch(async (url) => {
      if (url.includes('/initialize')) {
        return jsonResponse({ sessionId: 'sess-1', protocolVersion: '2025-11-25' })
      }
      if (url.includes('/resources/read')) {
        return jsonResponse({
          contents: [
            { uri: 'ui://content/card', mimeType: 'text/html', text: '<p>ok</p>' },
          ],
        })
      }
      throw new Error(`unexpected url ${url}`)
    })

    const resolved = await readResource('ui://content/card')
    expect(resolved.mimeType).toBe('text/html')
    expect(resolved.text).toBe('<p>ok</p>')

    const readCall = fetchMock.mock.calls.find((c) =>
      String(c[0]).includes('/resources/read'),
    )
    expect(readCall).toBeTruthy()
    expect(readCall![0]).toBe(
      '/api/mcp/content/resources/read?uri=ui%3A%2F%2Fcontent%2Fcard',
    )
  })

  it('attaches MCP-Session-Id after initialize succeeds', async () => {
    let sessionId: string | null = null
    const fetchMock = mockFetch(async (url, init) => {
      if (url.includes('/initialize')) {
        sessionId = 'sess-xyz'
        return jsonResponse({ sessionId, protocolVersion: '2025-11-25' })
      }
      if (url.includes('/resources/read')) {
        expect((init?.headers as any)['MCP-Session-Id']).toBe('sess-xyz')
        return jsonResponse({
          contents: [{ uri: 'ui://content/c', mimeType: 'text/html', text: 'x' }],
        })
      }
      throw new Error(`unexpected url ${url}`)
    })

    await readResource('ui://content/c')
    expect(fetchMock).toHaveBeenCalled()
    expect(sessionId).toBe('sess-xyz')
  })

  it('attaches X-Ecosystem-ID from localStorage', async () => {
    localStorage.setItem('ecosystemId', '7')
    let capturedHeaders: any = null
    mockFetch(async (url, init) => {
      if (url.includes('/initialize')) {
        return jsonResponse({ sessionId: 's1' })
      }
      if (url.includes('/resources/read')) {
        capturedHeaders = init?.headers
        return jsonResponse({
          contents: [{ uri: 'ui://content/c', mimeType: 'text/html', text: 'x' }],
        })
      }
      throw new Error('unexpected')
    })

    await readResource('ui://content/c')
    expect(capturedHeaders['X-Ecosystem-ID']).toBe('7')
  })

  it('caches resolved resources per (server, uri)', async () => {
    let reads = 0
    mockFetch(async (url) => {
      if (url.includes('/initialize')) return jsonResponse({ sessionId: 's' })
      if (url.includes('/resources/read')) {
        reads += 1
        return jsonResponse({
          contents: [{ uri: 'ui://x/y', mimeType: 'text/html', text: 'body' }],
        })
      }
      throw new Error('unexpected')
    })

    const a = await readResource('ui://x/y')
    const b = await readResource('ui://x/y')
    expect(a).toEqual(b)
    expect(reads).toBe(1)
  })

  it('coalesces concurrent reads of the same URI into one fetch', async () => {
    let reads = 0
    mockFetch(async (url) => {
      if (url.includes('/initialize')) return jsonResponse({ sessionId: 's' })
      if (url.includes('/resources/read')) {
        reads += 1
        return jsonResponse({
          contents: [{ uri: 'ui://x/y', mimeType: 'text/html', text: 'body' }],
        })
      }
      throw new Error('unexpected')
    })

    const [a, b, c] = await Promise.all([
      readResource('ui://x/y'),
      readResource('ui://x/y'),
      readResource('ui://x/y'),
    ])
    expect(a).toEqual(b)
    expect(b).toEqual(c)
    expect(reads).toBe(1)
  })

  it('rejects non-ui:// URIs at the client edge', async () => {
    await expect(readResource('https://example.org/bad')).rejects.toThrow(
      /Not a ui:\/\/ resource/,
    )
  })

  it('throws on non-404 errors from resources/read', async () => {
    mockFetch(async (url) => {
      if (url.includes('/initialize')) return jsonResponse({ sessionId: 's' })
      if (url.includes('/resources/read')) {
        return new Response(null, {
          status: 502,
          statusText: 'Bad Gateway',
        }) as any
      }
      throw new Error('unexpected')
    })
    await expect(readResource('ui://x/y')).rejects.toThrow(/502/)
  })
})

// ---------------------------------------------------------------------------
// readResource — legacy fallback
// ---------------------------------------------------------------------------

describe('readResource — legacy fallback', () => {
  it('falls back to /mcp/{server}/ui/{component} on 404 from resources/read', async () => {
    mockFetch(async (url) => {
      if (url.includes('/initialize')) return jsonResponse({ sessionId: 's' })
      if (url.includes('/resources/read')) {
        return new Response(null, { status: 404, statusText: 'Not Found' }) as any
      }
      if (url === '/mcp/content/ui/legacy-card') {
        return htmlResponse('<legacy-card>')
      }
      throw new Error(`unexpected ${url}`)
    })

    const resolved = await readResource('ui://content/legacy-card')
    expect(resolved.text).toBe('<legacy-card>')
    expect(resolved.legacy).toBe(true)
  })

  it('passes through text/uri-list to caller as text', async () => {
    mockFetch(async (url) => {
      if (url.includes('/initialize')) return jsonResponse({ sessionId: 's' })
      if (url.includes('/resources/read')) {
        return new Response(null, { status: 404 }) as any
      }
      if (url === '/mcp/content/ui/redirect-card') {
        return {
          ok: true,
          status: 200,
          statusText: 'OK',
          headers: new Headers({ 'content-type': 'text/uri-list' }),
          text: async () => 'https://docs.example.org/page\n',
          json: async () => ({}),
        } as any
      }
      throw new Error('unexpected')
    })

    const resolved = await readResource('ui://content/redirect-card')
    expect(resolved.mimeType).toBe('text/uri-list')
    expect(resolved.text).toBe('https://docs.example.org/page')
  })
})

// ---------------------------------------------------------------------------
// ensureSession
// ---------------------------------------------------------------------------

describe('ensureSession', () => {
  it('returns existing session without re-initializing', async () => {
    let inits = 0
    mockFetch(async (url) => {
      if (url.includes('/initialize')) {
        inits += 1
        return jsonResponse({ sessionId: 'persist' })
      }
      throw new Error('unexpected')
    })
    const first = await ensureSession('content')
    const second = await ensureSession('content')
    expect(first).toBe('persist')
    expect(second).toBe('persist')
    expect(inits).toBe(1)
  })

  it('returns null when initialize fails and continues sessionless', async () => {
    mockFetch(async (url) => {
      if (url.includes('/initialize')) {
        return new Response(null, { status: 503 }) as any
      }
      throw new Error('unexpected')
    })
    const result = await ensureSession('content')
    expect(result).toBeNull()
  })
})
