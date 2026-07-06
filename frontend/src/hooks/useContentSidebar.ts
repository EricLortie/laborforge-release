import { useQuery, type UseQueryResult } from '@tanstack/react-query'
import { api } from '../api'

/**
 * Server-resolved widget stack for a public content piece's sidebar.
 *
 * The backend owns which widgets appear, in what order, and (for
 * cached-tier widgets) their hydrated data. The frontend renders what
 * comes back. See `docs/architecture/CONTENT_SIDEBAR_WIDGETS_PLAN.md` and
 * `modules/api/public/content.py::get_public_content_sidebar`.
 *
 * Forward-compatible by design: the renderer switches on `type` and
 * ignores any widget type it doesn't know, so a newer backend (more
 * widgets) and an older frontend coexist without breakage.
 */

/** A single resolved widget. `data` is null for client/existing-tier widgets. */
export interface SidebarWidget {
  type: string
  order: number
  config: Record<string, unknown>
  data: Record<string, any> | null
  state: 'ready' | 'empty' | 'error'
}

export interface ContentSidebarResponse {
  content_id: number
  ecosystem_slug: string
  category: string | null
  widgets: SidebarWidget[]
}

// ---- Per-widget `data` shapes (kept in sync with the server hydrators) ----

export interface KeyTakeawaysData {
  title: string
  key_points: string[]
  tags: string[]
  sentiment: string
  category: string | null
}

export interface AgentPanelAgent {
  role: string
  id: number
  slug: string
  name: string
  display_name?: string | null
  avatar_url?: string | null
  can_chat?: boolean
  chat_policy?: string | null
  ecosystem?: { id: number; slug: string; name: string } | null
}

export interface AgentPanelData {
  agents: AgentPanelAgent[]
}

export interface RelatedReadItem {
  id: number
  slug: string
  title?: string | null
  one_liner?: string | null
  category?: string | null
  category_name?: string | null
  icon?: string | null
  file_type?: string | null
}

export interface RelatedReadsData {
  scope: string | null
  items: RelatedReadItem[]
}

export interface CollectionNavSibling {
  id: number
  slug: string
  title?: string | null
  position?: number | null
}

export interface CollectionNavData {
  collection: { id: number; slug: string; title: string; collection_type: string }
  position: number
  total: number
  prev: CollectionNavSibling | null
  next: CollectionNavSibling | null
}

/**
 * React Query hook for the content-sidebar endpoint.
 *
 * `contentId` may be null/undefined while a parent query resolves the
 * content row; the query is disabled until it's a positive integer.
 */
export function useContentSidebar(
  contentId: number | null | undefined,
): UseQueryResult<ContentSidebarResponse> {
  return useQuery<ContentSidebarResponse>({
    queryKey: ['public-content-sidebar', contentId],
    queryFn: async () => {
      const response = await api.get<ContentSidebarResponse>(
        `/api/public/content/${contentId}/sidebar`,
      )
      return response.data
    },
    enabled: typeof contentId === 'number' && contentId > 0,
    retry: 1,
    // The stack is data-driven (summary, collection, ranked agents). Cache
    // per session; clicking around won't change it materially.
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  })
}
