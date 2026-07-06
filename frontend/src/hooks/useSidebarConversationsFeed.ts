import { useEffect, useMemo, useState } from 'react'
import {
  api,
  getRecentConversationsAcrossEcosystems,
  type Conversation,
  type RecentConversationItem,
} from '../api'

/**
 * Shared data + toggle hook for the sidebar conversation feed.
 *
 * Backs both the desktop sidebar panel and the mobile bottom-sheet flyout so
 * the scope (`this` / `all`) and grouping (`flat` / `by-ecosystem`) toggles
 * stay in sync across surfaces — the user sees the same view wherever they
 * open the panel.
 */

export type ScopeMode = 'this' | 'all'
export type GroupMode = 'flat' | 'by-ecosystem'

export interface SidebarConvRow {
  id: number
  slug?: string | null
  title?: string | null
  agentName?: string | null
  ecosystemId: number
  ecosystemSlug?: string | null
  ecosystemName?: string | null
  lastActivityAt?: string | null
  lastAssistantMessageAt?: string | null
  lastUserMessageAt?: string | null
  firstMessage?: string | null
  conversationSource?: string | null
}

export interface GroupedSection {
  ecosystemId: number
  ecosystemName: string
  ecosystemSlug: string | null
  items: SidebarConvRow[]
}

export const SCOPE_STORAGE_KEY = 'sidebar.conversations.scope'
export const GROUP_STORAGE_KEY = 'sidebar.conversations.group'

/** Default fetch size for “this ecosystem” sidebar / flyout lists. */
export const SIDEBAR_CONVERSATIONS_THIS_ECOSYSTEM_DEFAULT_LIMIT = 40
/** Default fetch size for “all ecosystems” cross-tenant recent list (API max 200). */
export const SIDEBAR_CONVERSATIONS_ALL_ECOSYSTEMS_DEFAULT_LIMIT = 100

const readStoredScope = (): ScopeMode => {
  try {
    return localStorage.getItem(SCOPE_STORAGE_KEY) === 'all' ? 'all' : 'this'
  } catch {
    return 'this'
  }
}

const readStoredGroup = (): GroupMode => {
  try {
    return localStorage.getItem(GROUP_STORAGE_KEY) === 'by-ecosystem'
      ? 'by-ecosystem'
      : 'flat'
  } catch {
    return 'flat'
  }
}

const fromConversation = (c: Conversation): SidebarConvRow => {
  const meta = c.conversation_metadata as { conversation_context?: { source?: string } } | undefined
  const source = meta?.conversation_context?.source ?? null
  return {
    id: c.id,
    slug: c.slug,
    title: c.display_name || c.title || null,
    agentName: c.agent_name,
    ecosystemId: c.ecosystem_id,
    ecosystemSlug: null,
    ecosystemName: null,
    lastActivityAt: c.last_activity_at || c.updated_at,
    lastAssistantMessageAt: c.last_assistant_message_at,
    lastUserMessageAt: c.last_user_message_at,
    firstMessage: c.first_message || null,
    conversationSource: source,
  }
}

const fromRecentItem = (r: RecentConversationItem): SidebarConvRow => ({
  id: r.id,
  slug: r.slug,
  title: r.title,
  agentName: r.agent_name,
  ecosystemId: r.ecosystem_id,
  ecosystemSlug: r.ecosystem_slug,
  ecosystemName: r.ecosystem_name,
  lastActivityAt: r.last_activity_at,
  lastAssistantMessageAt: null,
  lastUserMessageAt: null,
  firstMessage: r.first_message ?? null,
  conversationSource: r.conversation_source ?? null,
})

export interface UseSidebarConversationsFeedOptions {
  ecosystemId?: number | null
  enabled?: boolean
  thisEcosystemLimit?: number
  allEcosystemsLimit?: number
}

export interface UseSidebarConversationsFeedResult {
  rows: SidebarConvRow[]
  loading: boolean
  scope: ScopeMode
  setScope: (scope: ScopeMode) => void
  group: GroupMode
  setGroup: (group: GroupMode) => void
  grouped: GroupedSection[] | null
}

export function useSidebarConversationsFeed(
  options: UseSidebarConversationsFeedOptions = {}
): UseSidebarConversationsFeedResult {
  const {
    ecosystemId,
    enabled = true,
    thisEcosystemLimit = SIDEBAR_CONVERSATIONS_THIS_ECOSYSTEM_DEFAULT_LIMIT,
    allEcosystemsLimit = SIDEBAR_CONVERSATIONS_ALL_ECOSYSTEMS_DEFAULT_LIMIT,
  } = options

  const [scope, setScopeState] = useState<ScopeMode>(readStoredScope)
  const [group, setGroupState] = useState<GroupMode>(readStoredGroup)
  const [rows, setRows] = useState<SidebarConvRow[]>([])
  const [loading, setLoading] = useState(false)

  const setScope = (next: ScopeMode) => {
    setScopeState(next)
    try {
      localStorage.setItem(SCOPE_STORAGE_KEY, next)
    } catch {
      /* noop */
    }
  }

  const setGroup = (next: GroupMode) => {
    setGroupState(next)
    try {
      localStorage.setItem(GROUP_STORAGE_KEY, next)
    } catch {
      /* noop */
    }
  }

  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    const load = async () => {
      setLoading(true)
      try {
        if (scope === 'all') {
          const data = await getRecentConversationsAcrossEcosystems({
            limit: allEcosystemsLimit,
          })
          if (!cancelled) setRows(data.items.map(fromRecentItem))
        } else {
          if (!ecosystemId) {
            if (!cancelled) setRows([])
            return
          }
          const response = await api.get<Conversation[]>('/api/conversations', {
            params: { ecosystem_id: ecosystemId, limit: thisEcosystemLimit, status: 'active' },
          })
          if (!cancelled) setRows((response.data || []).map(fromConversation))
        }
      } catch (err) {
        console.error('Failed to fetch sidebar conversations:', err)
        if (!cancelled) setRows([])
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    load()
    return () => {
      cancelled = true
    }
  }, [scope, ecosystemId, enabled, thisEcosystemLimit, allEcosystemsLimit])

  const grouped = useMemo<GroupedSection[] | null>(() => {
    if (scope !== 'all' || group !== 'by-ecosystem') return null
    const byEco = new Map<number, GroupedSection>()
    for (const row of rows) {
      const key = row.ecosystemId
      if (!byEco.has(key)) {
        byEco.set(key, {
          ecosystemId: key,
          ecosystemName: row.ecosystemName || `Ecosystem ${key}`,
          ecosystemSlug: row.ecosystemSlug || null,
          items: [],
        })
      }
      byEco.get(key)!.items.push(row)
    }
    const sections = Array.from(byEco.values())
    sections.sort((a, b) => {
      if (ecosystemId != null) {
        if (a.ecosystemId === ecosystemId) return -1
        if (b.ecosystemId === ecosystemId) return 1
      }
      return a.ecosystemName.localeCompare(b.ecosystemName)
    })
    return sections
  }, [rows, scope, group, ecosystemId])

  return { rows, loading, scope, setScope, group, setGroup, grouped }
}
