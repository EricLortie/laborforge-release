/**
 * Presence API client — humans + agents (modules/api/presence.py).
 *
 * All three endpoints require an authenticated user who is a member of the
 * current ecosystem (superusers bypass). The shared `api` instance injects
 * X-Ecosystem-ID automatically, so callers only need to gate on having an
 * ecosystem context; a non-member request returns 403, which callers treat
 * as "no presence to show" rather than an error to surface.
 */

import { api } from './index'
import type { EcosystemPresenceSnapshot, HumanPresence } from '../types/presence'

/** Touch the current user's session and return their own (always-visible) presence. */
export async function sendHeartbeat(): Promise<HumanPresence> {
  const { data } = await api.post('/api/presence/heartbeat')
  return data
}

/** The current user's own privacy-aware presence. */
export async function getMyPresence(): Promise<HumanPresence> {
  const { data } = await api.get('/api/presence/me')
  return data
}

/** Batched human + agent presence for member-facing rosters. */
export async function getEcosystemPresence(): Promise<EcosystemPresenceSnapshot> {
  const { data } = await api.get('/api/presence/ecosystem')
  return data
}
