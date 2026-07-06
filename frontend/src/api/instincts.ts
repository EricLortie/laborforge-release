/**
 * Instincts / gutcheck API client.
 *
 * Read + run surface for the instinct gutcheck panel. Ecosystem context is
 * injected automatically by the shared `api` interceptor (X-Ecosystem-ID), so
 * these functions take no ecosystem argument.
 *
 * Backend: modules/api/instincts.py
 *   GET  /api/instincts          -> AvailableInstincts
 *   POST /api/instincts/gutcheck -> GutcheckResult
 * See docs/architecture/INSTINCT_GUTCHECK.md.
 */
import { api } from './index'

export interface InstinctSummary {
  slug: string
  kind: string | null
  description?: string | null
}

export interface AvailableInstincts {
  instincts: InstinctSummary[]
  profiles: string[]
  default_profile?: string | null
}

export interface GutcheckVerdict {
  slug: string
  kind: string | null
  ok: boolean
  output?: Record<string, unknown> | null
  error?: string | null
  latency_ms?: number | null
  cached?: boolean
}

export interface GutcheckSkip {
  slug: string
  reason: string
}

export interface GutcheckResult {
  verdicts: GutcheckVerdict[]
  ran: number
  cached: number
  skipped: GutcheckSkip[]
  profile?: string | null
  selected: string[]
  available_count: number
  error?: string | null
}

export interface GutcheckRequest {
  /** The thing to judge — an object (used as each instinct's input) or a string. */
  target: unknown
  /** Explicit instinct slugs (validated against availability). */
  instincts?: string[]
  /** A named profile; if neither this nor `instincts` is given, the ecosystem default is used. */
  profile?: string
  /** Optional model-tier override. */
  tier?: string
}

/** GET /api/instincts — the instincts + profiles this ecosystem can use. */
export async function getAvailableInstincts(): Promise<AvailableInstincts> {
  const response = await api.get<AvailableInstincts>('/api/instincts')
  return response.data
}

/** POST /api/instincts/gutcheck — run a curated panel and return the verdicts. */
export async function runGutcheck(payload: GutcheckRequest): Promise<GutcheckResult> {
  const response = await api.post<GutcheckResult>('/api/instincts/gutcheck', payload)
  return response.data
}
