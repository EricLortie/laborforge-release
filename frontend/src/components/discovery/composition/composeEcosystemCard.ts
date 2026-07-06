import type { CatalogCardAction, CatalogCardCompositionBase } from './catalogCardTypes'
import type { DiscoveryCardComposeContext } from './types'
import { ecosystemHealthOperationalLabel, ecosystemHealthStatusTone } from '../shell/ecosystemCardStatus'
import type { DiscoveryStatusTone } from '../shell'

export interface ComposeEcosystemCardEcosystem {
  id: number
  name: string
  slug: string
  description?: string
  access_level?: string
  verified: boolean
  featured: boolean
  is_platform?: boolean
  tags: string[]
  categories: string[]
  agent_count?: number
  conversation_count?: number
  content_count?: number
  member_count?: number
  workflow_count?: number
  can_interact?: boolean
  primary_agent?: {
    id: number
    name: string
    slug: string
    avatar_url?: string
    public_description?: string
    chat_enabled: boolean
    can_chat?: boolean
    chat_policy?: string
    access_level?: string
  }
  cover_photo_url?: string
  health_status?: 'healthy' | 'degraded' | 'disabled'
  health_sources?: string[]
  is_member?: boolean
  viewer_can_join?: boolean
}

export interface ComposeEcosystemCardInput extends DiscoveryCardComposeContext {
  ecosystem: ComposeEcosystemCardEcosystem
  isAuthenticated?: boolean
  isMember?: boolean
  showPrimaryChat?: boolean
}

export interface EcosystemCardComposition extends CatalogCardCompositionBase {
  displayTags: string[]
  showMetricsPanel: boolean
  showPrimaryAgentInset: boolean
  healthTooltip?: string
}

export function composeEcosystemCard(input: ComposeEcosystemCardInput): EcosystemCardComposition {
  const { ecosystem, layoutMode, isAuthenticated = false, showPrimaryChat = false } = input
  const isActualMember = ecosystem.is_member || input.isMember
  const displayTags =
    (ecosystem.categories?.length > 0 ? ecosystem.categories : ecosystem.tags)?.slice(0, 2) || []
  const healthSources = ecosystem.health_sources ?? []
  const statusText = ecosystemHealthOperationalLabel(ecosystem.health_status, healthSources)
  const statusTone = ecosystemHealthStatusTone(ecosystem.health_status) as DiscoveryStatusTone
  const hasPrimaryAgent = Boolean(ecosystem.primary_agent?.name)
  const showPrimaryAgentInset = layoutMode === 'grid' || hasPrimaryAgent

  const actions: CatalogCardAction[] = []
  if (isAuthenticated) {
    if (showPrimaryChat) {
      actions.push({ kind: 'chat', label: 'Chat', agentAction: 'chat' })
    } else {
      actions.push({ kind: 'follow', label: 'Follow' })
    }
    actions.push({ kind: 'explore', label: 'Explore' })
  } else {
    actions.push({ kind: 'secondary', label: 'Sign in to join' })
    actions.push({ kind: 'explore', label: 'Explore' })
  }

  return {
    navigation: {
      mode: 'link',
      to: `/discover/ecosystem/${ecosystem.slug}`,
      ariaLabel: `Explore ${ecosystem.name}`,
    },
    cardFlags: {
      featured: ecosystem.featured,
      isSystem: ecosystem.is_platform,
      accessLevel: ecosystem.access_level,
      isMember: isActualMember,
    },
    sections: [
      { key: 'tags', visible: displayTags.length > 0 },
      {
        key: 'metrics',
        visible: true,
        placeholderInGrid: layoutMode === 'grid',
        emptyLabel: 'No published workflows, tools, or public conversations yet.',
      },
      {
        key: 'primaryAgent',
        visible: hasPrimaryAgent,
        placeholderInGrid: layoutMode === 'grid',
        emptyLabel: 'No primary agent listed',
      },
    ],
    statusLine: statusText ? { text: statusText, tone: statusTone } : null,
    actions,
    displayTags,
    showMetricsPanel: true,
    showPrimaryAgentInset,
  }
}
