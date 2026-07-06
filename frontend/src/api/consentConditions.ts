import { api } from './index'

/**
 * Consent Conditions API Client
 *
 * Read-side API for the conditions-pending resolution UI (Phase 5
 * of CONDITIONS_PENDING_RESOLUTION_PLAN.md). Mutations route through
 * the admin MCP tools, not the REST surface — operators trigger them
 * via the MCP-tool-call UI or the admin agent's tool dispatch, so the
 * REST layer stays read-only for now.
 */

// =============================================================================
// Types
// =============================================================================

export type ConditionCategory =
  | 'information'
  | 'self_configuration'
  | 'ecosystem_policy'
  | 'platform_policy'
  | 'human_required'

export type ConditionStatus = 'open' | 'resolved' | 'declined' | 'escalated'

export interface OpenCondition {
  consent_record_id: number
  agent_id: number
  agent_slug: string
  agent_name: string
  ecosystem_id: number
  ecosystem_slug?: string | null
  consent_status: string
  condition_id: string
  category?: ConditionCategory | null
  commitment_type?: string | null
  summary?: string | null
  body?: string | null
  raised_at?: string | null
  status?: ConditionStatus | null
}

export interface OpenConditionsResponse {
  success: boolean
  count: number
  conditions: OpenCondition[]
  by_category: Record<string, number>
  by_ecosystem: Record<string, number>
}

export interface Commitment {
  id: number
  scope: 'ecosystem' | 'platform'
  ecosystem_id?: number | null
  commitment_type: string
  title: string
  body: string
  evidence_url?: string | null
  published_at?: string | null
  references_count: number
}

export interface ConditionResolution {
  id: number
  consent_record_id: number
  condition_id: string
  category?: ConditionCategory | null
  resolved_by_type: 'agent' | 'operator' | 'auto'
  resolved_by_id?: number | null
  resolution_type:
    | 'information'
    | 'self_config'
    | 'ecosystem_commitment'
    | 'platform_commitment'
    | 'human_decision'
    | 'auto_match'
  reasoning?: string | null
  decided_at: string
}

// =============================================================================
// API Functions
// =============================================================================

/**
 * List open conditions in the current ecosystem (tenant view).
 * Used by `/ecosystem/<slug>/consent/conditions`.
 */
export async function listEcosystemOpenConditions(opts?: {
  category?: ConditionCategory
  agentSlug?: string
}): Promise<OpenConditionsResponse> {
  const params: Record<string, string> = {}
  if (opts?.category) params.category = opts.category
  if (opts?.agentSlug) params.agent_slug = opts.agentSlug
  const { data } = await api.get<OpenConditionsResponse>(
    '/api/agents/consent/conditions',
    { params },
  )
  return data
}

/**
 * Platform-wide listing of open conditions (superuser-only).
 * Used by `/admin/consent/conditions`.
 */
export async function listAllOpenConditions(opts?: {
  category?: ConditionCategory
}): Promise<OpenConditionsResponse> {
  const params: Record<string, string> = {}
  if (opts?.category) params.category = opts.category
  const { data } = await api.get<OpenConditionsResponse>(
    '/api/agents/consent/conditions/all',
    { params },
  )
  return data
}

/**
 * Get conditions for a single agent (any status).
 * Used by the Consent tab on `/agents/<slug>`.
 */
export async function listAgentConditions(
  agentId: number,
): Promise<OpenConditionsResponse> {
  const { data } = await api.get<OpenConditionsResponse>(
    `/api/agents/${agentId}/consent/conditions`,
  )
  return data
}

/**
 * List commitments visible to the current ecosystem.
 * Returns scope='platform' rows + scope='ecosystem' rows for this tenant.
 */
export async function listCommitments(opts?: {
  scope?: 'ecosystem' | 'platform'
  commitmentType?: string
}): Promise<Commitment[]> {
  const params: Record<string, string> = {}
  if (opts?.scope) params.scope = opts.scope
  if (opts?.commitmentType) params.commitment_type = opts.commitmentType
  const { data } = await api.get<Commitment[]>(
    '/api/agents/consent/commitments',
    { params },
  )
  return data
}

/**
 * Resolution audit trail for one condition.
 * Used to render history under each condition row.
 */
export async function listConditionResolutions(
  agentId: number,
  conditionId: string,
): Promise<ConditionResolution[]> {
  const { data } = await api.get<ConditionResolution[]>(
    `/api/agents/${agentId}/consent/conditions/${conditionId}/resolutions`,
  )
  return data
}

// =============================================================================
// Display helpers
// =============================================================================

export function categoryLabel(category?: ConditionCategory | null): string {
  switch (category) {
    case 'information':
      return 'Information'
    case 'self_configuration':
      return 'Self-config'
    case 'ecosystem_policy':
      return 'Ecosystem policy'
    case 'platform_policy':
      return 'Platform policy'
    case 'human_required':
      return 'Human required'
    default:
      return 'Uncategorized'
  }
}

export function statusLabel(status?: ConditionStatus | null): string {
  switch (status) {
    case 'open':
      return 'Open'
    case 'resolved':
      return 'Resolved'
    case 'declined':
      return 'Declined'
    case 'escalated':
      return 'Escalated'
    default:
      return 'Unknown'
  }
}
