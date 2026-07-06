/**
 * Membership Role CRUD client.
 *
 * Thin wrapper over /api/org/membership-roles (see
 * modules/api/membership_roles.py).  Keeps the same shape as
 * ../api/orgStructure.ts so hooks and components can pick between the
 * two role namespaces without learning new idioms.
 */

import { api } from './index'

export type AccessTier = 'owner' | 'admin' | 'member' | 'viewer'

export interface MembershipRole {
  id: number
  slug: string
  display_name: string
  description: string | null
  access_tier: AccessTier
  ecosystem_id: number | null
  badge_color: string
  badge_icon: string | null
  role_config: Record<string, unknown>
  is_system: boolean
  is_active: boolean
  sort_order: number
  created_at: string | null
  updated_at: string | null
  member_count: number | null
}

export interface MembershipRoleCreateRequest {
  slug: string
  display_name: string
  description?: string | null
  access_tier?: AccessTier
  badge_color?: string
  badge_icon?: string | null
  sort_order?: number
  role_config?: Record<string, unknown>
}

export interface MembershipRoleUpdateRequest {
  display_name?: string
  description?: string | null
  access_tier?: AccessTier
  badge_color?: string
  badge_icon?: string | null
  sort_order?: number
  role_config?: Record<string, unknown>
  is_active?: boolean
}

const ecosystemHeaders = (ecosystemId?: number) => (
  ecosystemId ? { headers: { 'X-Ecosystem-ID': ecosystemId.toString() } } : undefined
)

export async function listMembershipRoles(ecosystemId?: number): Promise<MembershipRole[]> {
  const res = await api.get<MembershipRole[]>('/api/org/membership-roles/', ecosystemHeaders(ecosystemId))
  return res.data
}

export async function getMembershipRole(slug: string): Promise<MembershipRole> {
  const res = await api.get<MembershipRole>(
    `/api/org/membership-roles/${encodeURIComponent(slug)}`
  )
  return res.data
}

export async function createMembershipRole(
  payload: MembershipRoleCreateRequest,
  ecosystemId?: number,
): Promise<MembershipRole> {
  const res = await api.post<MembershipRole>('/api/org/membership-roles/', payload, ecosystemHeaders(ecosystemId))
  return res.data
}

export async function updateMembershipRole(
  slug: string,
  payload: MembershipRoleUpdateRequest,
  ecosystemId?: number,
): Promise<MembershipRole> {
  const res = await api.put<MembershipRole>(
    `/api/org/membership-roles/${encodeURIComponent(slug)}`,
    payload,
    ecosystemHeaders(ecosystemId),
  )
  return res.data
}

export async function deleteMembershipRole(slug: string, ecosystemId?: number): Promise<void> {
  await api.delete(`/api/org/membership-roles/${encodeURIComponent(slug)}`, ecosystemHeaders(ecosystemId))
}
