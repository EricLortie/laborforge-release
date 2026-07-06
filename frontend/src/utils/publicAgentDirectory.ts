
export type PublicAgentDirectoryTypeFilter = 'all' | 'system' | 'non_system'

export interface PublicAgentDirectoryAgent {
  id: number
  slug: string
  name: string
  display_name?: string
  public_description?: string
  tags?: string[]
  chat_enabled: boolean
  can_chat?: boolean
  is_platform_agent?: boolean
  ecosystem?: { slug: string; name: string }
}

export interface PublicAgentDirectoryFilterOptions {
  search?: string
  type?: PublicAgentDirectoryTypeFilter
  onlyChatNow?: boolean
}

export function getPublicAgentDisplayName(agent: PublicAgentDirectoryAgent): string {
  return (agent.display_name || agent.name || '').trim()
}

export function getPublicAgentCanChatNow(agent: PublicAgentDirectoryAgent): boolean {
  // "can_chat" is server-computed availability (rate limits/policy). Fall back to chat_enabled for legacy payloads.
  if (typeof agent.can_chat === 'boolean') return agent.can_chat
  return Boolean(agent.chat_enabled)
}

function _matchesSearch(agent: PublicAgentDirectoryAgent, qRaw: string): boolean {
  const q = (qRaw || '').trim().toLowerCase()
  if (!q) return true

  const parts = [
    agent.name,
    agent.display_name,
    agent.public_description,
    (agent.tags || []).join(' '),
    agent.ecosystem?.name,
    agent.ecosystem?.slug,
  ]
    .filter(Boolean)
    .join(' ')
    .toLowerCase()

  return parts.includes(q)
}

export function filterAndSortPublicAgents<T extends PublicAgentDirectoryAgent>(
  agents: T[],
  opts?: PublicAgentDirectoryFilterOptions
): T[] {
  const type = opts?.type || 'all'
  const onlyChatNow = Boolean(opts?.onlyChatNow)
  const search = opts?.search || ''

  const filtered = (agents || []).filter((a) => {
    if (!_matchesSearch(a, search)) return false

    if (type === 'system' && !a.is_platform_agent) return false
    if (type === 'non_system' && a.is_platform_agent) return false

    if (onlyChatNow && !getPublicAgentCanChatNow(a)) return false
    return true
  })

  // Sort: chat-capable now first, then alphabetical by display name.
  return filtered.sort((a, b) => {
    const aChat = getPublicAgentCanChatNow(a) ? 1 : 0
    const bChat = getPublicAgentCanChatNow(b) ? 1 : 0
    if (aChat !== bChat) return bChat - aChat

    const an = getPublicAgentDisplayName(a).toLowerCase()
    const bn = getPublicAgentDisplayName(b).toLowerCase()
    if (an < bn) return -1
    if (an > bn) return 1

    // Stable tiebreaker: slug
    const as = (a.slug || '').toLowerCase()
    const bs = (b.slug || '').toLowerCase()
    if (as < bs) return -1
    if (as > bs) return 1
    return 0
  })
}















