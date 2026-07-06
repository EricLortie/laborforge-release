import { api } from './index'
/**
 * Donated LLM Key Pool API Client (Phase 2 — public intake/status).
 *
 * The "donate an API key" card on the donation surface posts here. Scoped per
 * ecosystem via `?ecosystem_slug=`, matching the donations client. The same
 * `settings.donated_keys.enabled` toggle that gates failover consumption gates
 * intake. See docs/architecture/DONATED_KEY_POOL.md.
 */

export interface KeyPoolStatus {
  enabled: boolean
  supported_providers: string[]
  key_count: number
  fallback_usd: number | null
}

export interface DonateKeyPayload {
  provider?: string
  api_key: string
  donor_label?: string
}

export interface DonateKeyResult {
  success: boolean
  provider: string
  masked_key: string
  balance_usd: number | null
  pool_position: number
  message: string
}

/**
 * Aggregate pool state for the donate page / tenant view. No secrets, no donor
 * identity — just whether this ecosystem accepts donated keys, a count, and a
 * total fallback balance.
 */
export const getKeyPoolStatus = async (
  ecosystemSlug?: string
): Promise<KeyPoolStatus> => {
  const params = ecosystemSlug ? { ecosystem_slug: ecosystemSlug } : undefined
  const response = await api.get<KeyPoolStatus>('/api/key-pool/public/status', { params })
  return response.data
}

/**
 * Donate a provider API key to the (platform or tenant) fallback pool. The
 * server validates the key against the provider before storing; on success the
 * response carries a masked confirmation + pool position (never the key).
 */
export const donateKey = async (
  payload: DonateKeyPayload,
  ecosystemSlug?: string
): Promise<DonateKeyResult> => {
  const params = ecosystemSlug ? { ecosystem_slug: ecosystemSlug } : undefined
  const response = await api.post<DonateKeyResult>(
    '/api/key-pool/public/donate',
    payload,
    { params }
  )
  return response.data
}
