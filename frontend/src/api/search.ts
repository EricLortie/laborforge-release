import { api } from './index'

/**
 * Global (spotlight) search API client.
 *
 * Mirrors the envelope returned by `GET /api/search` (see
 * `modules/api/search.py`). The shared `api` axios instance injects the
 * `X-Ecosystem-ID` header, so the backend resolves tenant context automatically.
 */

export interface SearchItem {
  type: string
  id: string | number
  title: string
  snippet?: string | null
  url: string
  group: string
  source: string
  score: number
}

export interface SearchGroup {
  group: string
  items: SearchItem[]
}

export interface SearchEnvelope {
  query: string
  groups: SearchGroup[]
  total: number
  degraded: boolean
  degradationReason?: string | null
  tookMs: number
}

export interface GlobalSearchParams {
  q: string
  /** Restrict to specific result groups (v2 — unused by the v1 palette). */
  types?: string[]
  /** Max results per group. */
  limit?: number
  scope?: 'workspace' | 'discover'
}

export async function globalSearch(params: GlobalSearchParams): Promise<SearchEnvelope> {
  const { data } = await api.get<SearchEnvelope>('/api/search', {
    params: {
      q: params.q,
      ...(params.limit != null ? { limit: params.limit } : {}),
      ...(params.scope ? { scope: params.scope } : {}),
    },
  })
  return data
}
