/**
 * Admin-only memory system API.
 *
 * Endpoints on the platform side:
 *   GET  /admin/memory/metrics/summary   — aggregate retrieval telemetry
 *   POST /admin/memory/purge             — GDPR/CCPA cascading purge
 *   GET  /admin/memory/purge/audit       — immutable audit log of purges
 *
 * All of these require a superuser auth token; the request-path interceptor
 * in `api/index.ts` handles auth + the X-Ecosystem-ID header automatically.
 */
import { api } from './index'

// ---------------------------------------------------------------------------
// Metrics summary
// ---------------------------------------------------------------------------

export interface MemoryRetrievalModeRow {
  retrieval_mode: string
  n: number
  hits: number
  avg_ms: number
}

export interface MemoryRerankerRow {
  reranker_used: string
  n: number
  avg_uplift: number | null
}

export interface MemoryMetricsSummary {
  window_hours: number
  ecosystem_id: number | null
  total_searches: number
  hit_rate: number | null
  avg_top_similarity: number | null
  avg_duration_ms: number | null
  p50_ms: number | null
  p95_ms: number | null
  avg_rerank_uplift: number | null
  cache_hit_rate: number | null
  as_of_queries: number
  by_retrieval_mode: MemoryRetrievalModeRow[]
  by_reranker: MemoryRerankerRow[]
}

export async function getMemoryMetricsSummary(params: {
  ecosystem_id?: number
  window_hours?: number
} = {}): Promise<MemoryMetricsSummary> {
  const response = await api.get<MemoryMetricsSummary>(
    '/admin/memory/metrics/summary',
    { params },
  )
  return response.data
}

// ---------------------------------------------------------------------------
// Purge
// ---------------------------------------------------------------------------

export interface MemoryPurgeRequest {
  ecosystem_id?: number | null
  entity_type: 'user' | 'agent' | 'ecosystem'
  entity_id: number
  reason: string
  dry_run?: boolean
}

export interface MemoryPurgeResult {
  success: boolean
  ecosystem_id: number | null
  entity_type: string
  entity_id: number
  reason: string
  memories_deleted: number
  vectors_deleted: number
  log_rows_deleted: number
  cache_entries_invalidated: number
  external_providers_notified: string[]
  error_details: string | null
  audit_id: number | null
}

export async function postMemoryPurge(
  body: MemoryPurgeRequest,
): Promise<MemoryPurgeResult> {
  const response = await api.post<MemoryPurgeResult>('/admin/memory/purge', body)
  return response.data
}

// ---------------------------------------------------------------------------
// Purge audit log
// ---------------------------------------------------------------------------

export interface MemoryPurgeAuditRow {
  id: number
  ecosystem_id: number | null
  entity_type: string
  entity_id: number
  requestor_user_id: number | null
  reason: string
  request_source: string
  content_hash_sample: string | null
  memories_deleted: number
  vectors_deleted: number
  log_rows_deleted: number
  cache_entries_invalidated: number
  external_providers_notified: string[]
  success: boolean
  error_details: string | null
  created_at: string
}

export interface MemoryPurgeAuditResponse {
  audits: MemoryPurgeAuditRow[]
}

export async function getMemoryPurgeAudit(params: {
  ecosystem_id?: number
  limit?: number
} = {}): Promise<MemoryPurgeAuditResponse> {
  const response = await api.get<MemoryPurgeAuditResponse>(
    '/admin/memory/purge/audit',
    { params },
  )
  return response.data
}
