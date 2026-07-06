/**
 * Glossary API client.
 *
 * Backend endpoints (modules/api/glossary.py):
 *   GET    /api/glossary/terms              — paginated search
 *   GET    /api/glossary/terms/{id}         — single term
 *   GET    /api/glossary/terms/{id}/hierarchy — broader + narrower
 *   GET    /api/glossary/domains            — distinct domains list
 *   GET    /api/glossary/stats              — counts
 *
 * Multi-tenancy: X-Ecosystem-ID header is injected automatically by the
 * shared `api` axios instance. `include_platform=true` (default on the
 * backend) cascades platform-wide terms into ecosystem-scoped responses.
 */
import { api } from './index'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface GlossaryTerm {
  id: number
  ecosystem_id: number | null
  is_platform_term: boolean
  term: string
  canonical_term: string
  definition: string
  short_definition: string | null
  aliases: string[]
  domain: string | null
  tags: string[]
  example: string | null
  notes: string | null
  broader_term_id: number | null
  related_entity_id: number | null
  status: string
  deprecated_reason: string | null
  superseded_by_id: number | null
  source_type: string
  source_id: string | null
  created_at: string | null
  updated_at: string | null
  matched_via_alias?: boolean
  matched_alias?: string | null
  created?: boolean | null
}

export interface GlossarySearchResponse {
  total: number
  skip: number
  limit: number
  results: GlossaryTerm[]
}

export interface GlossaryDomainsResponse {
  domains: string[]
  count: number
}

export interface GlossaryHierarchyResponse {
  term: GlossaryTerm
  broader: GlossaryTerm | null
  narrower: GlossaryTerm[]
}

export interface GlossaryStats {
  ecosystem_id: number | null
  total_terms: number
  platform_terms: number
  ecosystem_terms: number
  domains: string[]
  domain_count: number
}

// ---------------------------------------------------------------------------
// API functions
// ---------------------------------------------------------------------------

export interface SearchGlossaryParams {
  q?: string
  domain?: string
  include_platform?: boolean
  include_deprecated?: boolean
  skip?: number
  limit?: number
}

export async function searchGlossaryTerms(
  params: SearchGlossaryParams = {},
): Promise<GlossarySearchResponse> {
  const response = await api.get<GlossarySearchResponse>('/api/glossary/terms', {
    params: {
      q: params.q ?? '',
      domain: params.domain,
      include_platform: params.include_platform ?? true,
      include_deprecated: params.include_deprecated ?? false,
      skip: params.skip ?? 0,
      limit: params.limit ?? 50,
    },
  })
  return response.data
}

export async function getGlossaryTerm(termId: number): Promise<GlossaryTerm> {
  const response = await api.get<GlossaryTerm>(`/api/glossary/terms/${termId}`)
  return response.data
}

export async function getGlossaryHierarchy(
  termId: number,
): Promise<GlossaryHierarchyResponse> {
  const response = await api.get<GlossaryHierarchyResponse>(
    `/api/glossary/terms/${termId}/hierarchy`,
  )
  return response.data
}

export async function getGlossaryDomains(): Promise<GlossaryDomainsResponse> {
  const response = await api.get<GlossaryDomainsResponse>('/api/glossary/domains')
  return response.data
}

export async function getGlossaryStats(): Promise<GlossaryStats> {
  const response = await api.get<GlossaryStats>('/api/glossary/stats')
  return response.data
}
