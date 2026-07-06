import type { DiscoverSkill } from '../../../api/discover'
import type { PublicSkill } from '../../../types/skills'
import type { CatalogCardCompositionBase } from './catalogCardTypes'
import type { DiscoveryCardComposeContext } from './types'

export type SkillCardVariant = 'catalog' | 'compact'

export interface ComposeSkillCardInput extends DiscoveryCardComposeContext {
  skill: PublicSkill | DiscoverSkill
  variant?: SkillCardVariant
}

export interface SkillCardComposition extends CatalogCardCompositionBase {
  displayName: string
  hasSummaryBlock: boolean
  tags: string[]
  showContractStats: boolean
  showFooterStats: boolean
}

export function composeSkillCard(input: ComposeSkillCardInput): SkillCardComposition {
  const { skill, variant = 'catalog', layoutMode } = input
  const summaryPoints = (skill.summary?.key_points || skill.summary?.use_cases || []).filter(Boolean)
  const summaryTitle = skill.summary?.title?.trim() || ''
  const summaryBody = skill.summary?.summary?.trim() || ''
  const titleDiffersFromName =
    summaryTitle.length > 0 && summaryTitle.toLowerCase() !== skill.name.trim().toLowerCase()
  const hasSummaryBlock = Boolean(summaryBody) || summaryPoints.length > 0 || titleDiffersFromName
  const tags = skill.tags ?? []
  const showContractStats = variant === 'catalog'
  const showFooterStats = true

  return {
    navigation: {
      mode: 'link',
      to: `/discover/skills/${skill.slug}`,
      ariaLabel: `View skill ${skill.name || skill.slug}`,
    },
    cardFlags: {
      featured: skill.featured,
      isSystem: skill.is_system,
    },
    sections: [
      { key: 'summary', visible: hasSummaryBlock, placeholderInGrid: layoutMode === 'grid' && variant === 'catalog' },
      { key: 'contract', visible: showContractStats },
      { key: 'tags', visible: tags.length > 0 },
      { key: 'stats', visible: showFooterStats },
    ],
    displayName: skill.name,
    hasSummaryBlock,
    tags,
    showContractStats,
    showFooterStats,
  }
}
