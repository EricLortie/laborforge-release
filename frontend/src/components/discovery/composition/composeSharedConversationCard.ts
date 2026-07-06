import type { CatalogCardCompositionBase } from './catalogCardTypes'
import type { DiscoveryCardComposeContext } from './types'

export interface ComposeSharedConversationItem {
  conversation_id: number
  title: string
  share_url: string
  access_level?: string | null
  message_count: number
  updated_at?: string | null
  created_at?: string | null
  conversation_type?: string | null
  agent_participants?: Array<{ id: number; slug?: string | null; name?: string | null }>
  agent_name?: string | null
  ecosystem?: { name?: string | null; slug?: string | null } | null
  summary?: { title?: string | null; one_liner?: string | null; summary?: string | null } | null
}

export interface ComposeSharedConversationCardInput extends DiscoveryCardComposeContext {
  item: ComposeSharedConversationItem
  href: string
  showEcosystem?: boolean
  openLabel?: string
}

export interface SharedConversationCardComposition extends CatalogCardCompositionBase {
  typeLabel: string | null
  agentsLine: string | null
  summarySnippet: string
  showSummaryInset: boolean
  eyebrowLabel: string | null
}

function buildAgentsLine(item: ComposeSharedConversationItem): string | null {
  const parts = item.agent_participants
  if (Array.isArray(parts) && parts.length > 0) {
    const names = parts.map((p) => String(p?.name || '').trim()).filter(Boolean)
    const visible = names.slice(0, 4)
    const remaining = names.length - visible.length
    if (visible.length === 0) return null
    return `Agents: ${visible.join(', ')}${remaining > 0 ? ` +${remaining} more` : ''}`
  }
  if (item.agent_name?.trim()) {
    return `Agents: ${item.agent_name.trim()}`
  }
  return null
}

export function composeSharedConversationCard(
  input: ComposeSharedConversationCardInput
): SharedConversationCardComposition {
  const { item, showEcosystem = true, openLabel = 'Read' } = input
  const summarySnippet =
    (item.summary?.one_liner || '').trim() || (item.summary?.summary || '').trim()
  const agentsLine = buildAgentsLine(item)
  const eyebrowLabel =
    showEcosystem && item.ecosystem?.name ? String(item.ecosystem.name) : null

  return {
    navigation: {
      mode: 'link',
      to: input.href,
      ariaLabel: item.title || 'View conversation',
    },
    cardFlags: {},
    sections: [{ key: 'summary', visible: Boolean(summarySnippet) }],
    actions: [
      {
        kind: 'read',
        label: openLabel,
        agentId: `shared-conversation-${item.conversation_id}`,
        agentAction: 'open',
      },
    ],
    typeLabel: item.conversation_type
      ? item.conversation_type.replace(/[-_]/g, ' ').trim()
      : null,
    agentsLine,
    summarySnippet,
    showSummaryInset: Boolean(summarySnippet),
    eyebrowLabel,
  }
}
