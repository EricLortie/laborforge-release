/**
 * DiscoverAgentsPage
 *
 * Public discovery page for browsing agents across ecosystems. Migrated onto the
 * reusable <DiscoveryIndex>: URL state, sort tabs, debounced search, data fetch,
 * pagination, results count, SEO and WebMCP all live in the shared container.
 */

import React from 'react'
import PersonIcon from '@mui/icons-material/Person'
import SmartToyIcon from '@mui/icons-material/SmartToy'
import { useSuspenseQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import {
  discoverAgents,
  type DiscoverAgent,
  type DiscoverAgentsResponse,
} from '../api/discover'
import type { DiscoverTabConfig } from '../components/discover/types'
import { DiscoveryIndex, type DiscoveryDescriptor } from '../components/discovery/DiscoveryIndex'
import { PublicAgentCard } from '../components/discovery'
// Direct import for tree-shaking (avoid pulling the whole discovery/shared barrel).
import { SORT_TAB } from '../components/discovery/shared/discoverSortTabs'
import { useSession } from '../components/SessionManager'

// =============================================================================
// TAB CONFIGURATION
// =============================================================================

type AgentTabConfig = { sortBy: 'name' | 'recent' | 'popular'; memberOnly: boolean }

const AGENT_TABS: DiscoverTabConfig[] = [
  { value: 'all', label: 'All Agents', icon: <SmartToyIcon /> },
  SORT_TAB.popular,
  SORT_TAB.recent,
  { value: 'member', label: 'Member Access', icon: <PersonIcon />, requiresAuth: true },
]

const AGENT_TAB_CONFIG: Record<string, AgentTabConfig> = {
  all: { sortBy: 'name', memberOnly: false },
  popular: { sortBy: 'popular', memberOnly: false },
  recent: { sortBy: 'recent', memberOnly: false },
  member: { sortBy: 'recent', memberOnly: true },
}

// =============================================================================
// CARD
//
// Adapts the DiscoverAgent response shape to PublicAgentCard's input and supplies
// the per-card context (auth + navigation) that the descriptor's plain renderCard
// can't carry. The field mapping is preserved verbatim from the pre-migration page.
// =============================================================================

function AgentDiscoverCard({
  agent,
  layoutMode,
  compact,
}: {
  agent: DiscoverAgent
  layoutMode?: import('../components/discovery/shell').DiscoveryCardLayoutMode
  compact?: boolean
}) {
  const navigate = useNavigate()
  const { isAuthenticated } = useSession()

  return (
    <PublicAgentCard
      agent={{
        id: agent.id,
        slug: agent.slug,
        name: agent.display_name || agent.name,
        public_description: agent.public_description || agent.tagline,
        avatar_url: agent.avatar_url,
        // The card's <AgentAvatar> reads `avatar_config.colors.scheme` to pick
        // the boring-avatars palette per tenant. Dropping it here is what kept
        // POLYGONE/Hipster/Athenaeum/Sonder all rendering on the default
        // cyberpunk palette even after the seeder finally populated the right
        // values (PR #502). Sister fields the API ships and the card reads:
        // `display_name`, `tagline`, `hero_url`, `tags`.
        avatar_config: agent.avatar_config,
        display_name: agent.display_name,
        tagline: agent.tagline,
        hero_url: agent.hero_url || undefined,
        tags: agent.tags,
        access_level: agent.access_level,
        listed: agent.listed,
        featured: agent.featured,
        chat_policy: agent.chat_policy,
        chat_rate_limits: agent.chat_rate_limits || undefined,
        fork_policy: agent.fork_policy || undefined,
        embed_policy: agent.embed_policy || undefined,
        chat_enabled: agent.chat_enabled,
        can_chat: agent.can_chat,
        can_fork: agent.can_fork,
        can_embed: agent.can_embed,
        rate_limited: agent.rate_limited,
        capabilities: agent.capabilities,
        tools: agent.tools,
        tool_count: agent.tool_count,
        provider: agent.provider,
        model: agent.model,
        chat_count: agent.chat_count,
        view_count: agent.view_count,
        content_authored_count: agent.content_authored_count,
        job_stack: agent.job_stack,
        scheduled_tasks_enabled_count: agent.scheduled_tasks_enabled_count,
        next_scheduled_run_at: agent.next_scheduled_run_at,
        ecosystem: agent.ecosystem_slug
          ? {
              slug: agent.ecosystem_slug,
              name: agent.ecosystem_name || agent.ecosystem_slug,
            }
          : undefined,
        is_ecosystem_member: agent.is_ecosystem_member,
        viewer_ecosystem_membership: agent.viewer_ecosystem_membership,
      } as any}
      ecosystemSlug={agent.ecosystem_slug || ''}
      ecosystemCanInteract={true}
      isAuthenticated={isAuthenticated}
      showEcosystem={true}
      surface="discover"
      layoutMode={layoutMode ?? 'grid'}
      compact={compact ?? false}
      onChatClick={() => navigate(`/discover/agents/${agent.slug}`)}
    />
  )
}

// =============================================================================
// DESCRIPTOR
// =============================================================================

const agentsDescriptor: DiscoveryDescriptor<DiscoverAgent, AgentTabConfig> = {
  entityKey: 'agent',
  title: 'Discover Agents',
  description: 'Chat with AI agents across ecosystems',
  icon: <SmartToyIcon />,
  seo: {
    title: 'Discover AI Agents',
    description:
      'Chat with AI agents across LaborForge ecosystems — each with its own persona, tools, jobs, and memory. Browse the public roster and start a conversation.',
    canonicalPath: '/discover/agents',
  },
  webMcpScope: 'discover-agents',
  searchPlaceholder: 'Search agents...',
  sortTabs: AGENT_TABS,
  tabConfigMap: AGENT_TAB_CONFIG,
  defaultTab: 'all',
  gridColumns: { xs: 12, sm: 6, md: 6, lg: 4, xl: 3 },
  // The presenter auto-derives data-game-component="discover-agents-page" and
  // data-agent-section="discover-agents" from entityKey, so no explicit override.
  useData: ({ tabConfig, search, page, pageSize, isAuthenticated }) => {
    const { data } = useSuspenseQuery<DiscoverAgentsResponse>({
      queryKey: ['discover-agents', search, tabConfig.sortBy, tabConfig.memberOnly, page, isAuthenticated],
      queryFn: async () =>
        discoverAgents({
          skip: page * pageSize,
          limit: pageSize,
          sort_by: tabConfig.sortBy,
          search: search || undefined,
          member_only: tabConfig.memberOnly || undefined,
        }),
    })
    return { results: data.results, total: data.total }
  },
  renderCard: (agent, _index, ctx) => (
    <AgentDiscoverCard agent={agent} layoutMode={ctx.layoutMode} compact={ctx.compact} />
  ),
}

export function DiscoverAgentsPage() {
  return <DiscoveryIndex descriptor={agentsDescriptor} />
}

export default DiscoverAgentsPage
