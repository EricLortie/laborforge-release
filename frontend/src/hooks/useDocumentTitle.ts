import { useEffect } from 'react'

const SITE_NAME = 'LaborForge'
const FALLBACK_TITLE = 'LaborForge UI'

/**
 * Set the browser-tab title for the current page.
 *
 * Per-route titles improve the back/forward / history / tab list experience and
 * are an SEO + accessibility win even for authenticated routes. The hook avoids
 * duplicate site-name suffixes ("Dashboard | LaborForge | LaborForge") and
 * restores the previous title on unmount so navigating away doesn't leave a
 * stale title.
 *
 * @param title  The page-specific title fragment. Pass `null`/`undefined` to
 *               skip setting (e.g. while data is loading). The hook will then
 *               leave whatever the previous owner set.
 * @param scope  Optional secondary fragment appended in front, e.g. an
 *               ecosystem name: `useDocumentTitle('Agents', { scope: 'Eric Lortie' })`
 *               → `Agents · Eric Lortie | LaborForge`.
 */
export function useDocumentTitle(
  title: string | null | undefined,
  options: { scope?: string | null } = {},
): void {
  const { scope } = options

  useEffect(() => {
    if (!title) return

    const previous = document.title
    const trimmedTitle = title.trim()
    const trimmedScope = scope?.trim()

    // Build "Title · Scope | LaborForge" but drop the suffix if Title === SITE_NAME.
    const lead = trimmedScope ? `${trimmedTitle} · ${trimmedScope}` : trimmedTitle
    const next =
      lead.toLowerCase() === SITE_NAME.toLowerCase()
        ? SITE_NAME
        : `${lead} | ${SITE_NAME}`

    document.title = next

    return () => {
      // Only restore if no later effect already overrode our value — otherwise we'd
      // clobber a sibling route that mounted between us and our cleanup.
      if (document.title === next) {
        document.title = previous || FALLBACK_TITLE
      }
    }
  }, [title, scope])
}

export { SITE_NAME as DOCUMENT_TITLE_SITE_NAME, FALLBACK_TITLE as DOCUMENT_TITLE_FALLBACK }

/**
 * Map of authenticated workspace path-segments → human-readable titles.
 *
 * Used as a fallback by `Layout` so even routes whose page component hasn't
 * adopted `useDocumentTitle` get a meaningful browser tab. Pages can still
 * override with a more specific title (e.g. an agent name on the agent-detail
 * page).
 *
 * Keys are the FIRST URL segment after `/ecosystem/:slug/`, or the first
 * segment of the path for subdomain-based hosts (where there is no
 * `/ecosystem/:slug` prefix). The empty key handles the workspace index.
 */
const WORKSPACE_SEGMENT_TITLES: Record<string, string> = {
  '': 'Dashboard',
  dashboard: 'Dashboard',
  agents: 'Agents',
  agent: 'Agent',
  chat: 'Chat',
  content: 'Content',
  gallery: 'Gallery',
  'vector-db': 'Vector DB',
  tasks: 'Tasks',
  notifications: 'Notifications',
  monitoring: 'Monitoring',
  costs: 'Cost Analytics',
  memory: 'Memory',
  memories: 'Memory',
  profile: 'Profile',
  settings: 'Settings',
  'design-studio': 'Design Studio',
  'database-providers': 'Database Providers',
  logging: 'Logging',
  conversations: 'Conversations',
  conversation: 'Conversation',
  summaries: 'Summaries',
  timeline: 'Timeline',
  social: 'Social',
  rooms: 'Rooms',
  workflows: 'Workflows',
  'system-monitor': 'System Monitor',
  'mcp-servers': 'MCP Servers',
  'mcp-registry': 'MCP Registry',
  integrity: 'Integrity',
  'memory-metrics': 'Memory Metrics',
  'conversation-health': 'Conversation Health',
  manage: 'Manage',
  consent: 'Consent',
}

const ECOSYSTEM_PREFIX = '/ecosystem/'

/**
 * Best-effort title derivation from a workspace pathname.
 *
 * Strips an optional `/ecosystem/:slug` prefix, takes the first remaining
 * segment, and looks it up in `WORKSPACE_SEGMENT_TITLES`. Unknown segments are
 * humanised by Title-Casing the kebab-case (so `my-new-route` → `My New Route`).
 *
 * Returns `null` when there's nothing useful to set (e.g. the user is still on
 * the auth pages or a route we explicitly don't want to title) — callers should
 * skip the hook in that case rather than overwrite with junk.
 */
export function inferWorkspaceTitle(pathname: string, slug?: string): string | null {
  let rest = pathname
  if (slug && rest.startsWith(`${ECOSYSTEM_PREFIX}${slug}`)) {
    rest = rest.slice(ECOSYSTEM_PREFIX.length + slug.length)
  } else if (rest.startsWith(ECOSYSTEM_PREFIX)) {
    // Slug not yet known but path matches the shape — strip one extra segment.
    rest = rest.slice(ECOSYSTEM_PREFIX.length).replace(/^[^/]+/, '')
  }
  rest = rest.replace(/^\/+/, '').replace(/\/+$/, '')
  const segment = rest.split('/')[0] ?? ''

  const mapped = WORKSPACE_SEGMENT_TITLES[segment]
  if (mapped) return mapped
  if (!segment) return null

  return segment
    .split('-')
    .map((part) => (part ? part[0].toUpperCase() + part.slice(1) : part))
    .join(' ')
}
