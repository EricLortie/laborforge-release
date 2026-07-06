import { useQuery } from '@tanstack/react-query'
import { api } from '../api'

/**
 * Cross-ecosystem notification hooks for the sidebar "All my ecosystems"
 * mode. The single-ecosystem flow continues to use the existing
 * /api/notifications endpoint; these hooks drive the grouped view.
 */

export type NotificationPreset = 'required-decisions' | 'reported-feedback'

export interface CrossEcosystemNotificationItem {
  id: number
  ecosystem_id: number
  type: string
  category: string
  priority: 'critical' | 'high' | 'normal' | 'low' | string
  title: string
  message: string
  data?: Record<string, any>
  resource_refs?: Record<string, any>
  action_url?: string | null
  is_read: boolean
  created_at: string
  updated_at?: string | null
  group_key?: string | null
  group_count?: number
}

export interface CrossEcosystemGroup {
  ecosystem_id: number
  ecosystem_slug: string
  ecosystem_name: string
  brand_palette?: {
    primary?: string
    secondary?: string
  } | null
  unread_count: number
  total_count: number
  items: CrossEcosystemNotificationItem[]
}

export interface CrossEcosystemNotificationsResponse {
  total_unread: number
  total_items: number
  ecosystem_count: number
  groups: CrossEcosystemGroup[]
}

export interface CrossEcosystemNotificationsParams {
  unread_only?: boolean
  category?: string
  priority?: string
  preset?: NotificationPreset
  since_hours?: number
  per_ecosystem_limit?: number
  ecosystem_ids?: number[]
}

function buildParams(params: CrossEcosystemNotificationsParams): Record<string, any> {
  const out: Record<string, any> = {}
  if (params.unread_only) out.unread_only = true
  if (params.category) out.category = params.category
  if (params.priority) out.priority = params.priority
  if (params.preset) out.preset = params.preset
  if (params.since_hours) out.since_hours = params.since_hours
  if (params.per_ecosystem_limit) out.per_ecosystem_limit = params.per_ecosystem_limit
  if (params.ecosystem_ids && params.ecosystem_ids.length > 0) {
    out.ecosystem_ids = params.ecosystem_ids.join(',')
  }
  return out
}

export function useCrossEcosystemNotifications(
  params: CrossEcosystemNotificationsParams = {},
  enabled = true,
) {
  return useQuery<CrossEcosystemNotificationsResponse, Error>({
    queryKey: ['notifications', 'cross-ecosystem', params],
    queryFn: async () => {
      const resp = await api.get<CrossEcosystemNotificationsResponse>(
        '/api/notifications/cross-ecosystem',
        { params: buildParams(params) },
      )
      return resp.data
    },
    enabled,
    staleTime: 15_000,
    refetchOnWindowFocus: true,
  })
}

export interface EcosystemUnreadCountItem {
  ecosystem_id: number
  ecosystem_slug: string
  ecosystem_name: string
  unread_count: number
  by_category: Record<string, number>
}

export interface CrossEcosystemUnreadCountResponse {
  total: number
  ecosystems: EcosystemUnreadCountItem[]
}

export function useCrossEcosystemUnreadCount(
  params: { preset?: NotificationPreset } = {},
  enabled = true,
) {
  return useQuery<CrossEcosystemUnreadCountResponse, Error>({
    queryKey: ['notifications', 'cross-ecosystem', 'unread-count', params],
    queryFn: async () => {
      const resp = await api.get<CrossEcosystemUnreadCountResponse>(
        '/api/notifications/unread-count/cross-ecosystem',
        { params: params.preset ? { preset: params.preset } : {} },
      )
      return resp.data
    },
    enabled,
    staleTime: 30_000,
    refetchOnWindowFocus: true,
  })
}
