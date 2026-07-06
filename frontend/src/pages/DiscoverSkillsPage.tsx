import React from 'react'
import AutoFixHighIcon from '@mui/icons-material/AutoFixHigh'
import PersonIcon from '@mui/icons-material/Person'
import type { DiscoverSkill, DiscoverSkillsResponse } from '../api/discover'
import type { DiscoverTabConfig } from '../components/discover/types'
import { DiscoveryIndex, type DiscoveryDescriptor } from '../components/discovery/DiscoveryIndex'
import { PublicSkillCard } from '../components/discovery/PublicSkillCard'
// Direct import for tree-shaking (avoid pulling the whole discovery/shared barrel).
import { SORT_TAB } from '../components/discovery/shared/discoverSortTabs'
import { useSuspenseDiscoverSkills } from '../hooks/useDiscoverSkills'

// =============================================================================
// SKILL DESCRIPTOR
//
// Per-entity config for the reusable <DiscoveryIndex>. URL state, sort tabs,
// data fetch, debounced search, pagination, results count, SEO and WebMCP are
// all owned by the shared container.
// =============================================================================

type SkillTabConfig = {
  sortBy: 'popular' | 'featured' | 'recent' | 'alphabetical'
  memberOnly: boolean
  featuredOnly: boolean
}

const SKILL_TABS: DiscoverTabConfig[] = [
  SORT_TAB.featured,
  SORT_TAB.popular,
  SORT_TAB.recent,
  { value: 'member', label: 'Member Access', icon: <PersonIcon />, requiresAuth: true },
]

const SKILL_TAB_CONFIG: Record<string, SkillTabConfig> = {
  featured: { sortBy: 'featured', memberOnly: false, featuredOnly: true },
  popular: { sortBy: 'popular', memberOnly: false, featuredOnly: false },
  recent: { sortBy: 'recent', memberOnly: false, featuredOnly: false },
  member: { sortBy: 'recent', memberOnly: true, featuredOnly: false },
}

const skillsDescriptor: DiscoveryDescriptor<DiscoverSkill, SkillTabConfig> = {
  entityKey: 'skill',
  title: 'Skill Catalog',
  description: 'Reusable prompt templates for AI agents',
  icon: <AutoFixHighIcon />,
  seo: {
    title: 'AI Agent Skills',
    description:
      'Reusable capabilities agents pick up and carry between ecosystems — coding, research, analysis, and content work, each defined once and shared.',
    canonicalPath: '/discover/skills',
  },
  webMcpScope: 'discover-skills',
  searchPlaceholder: 'Search skills...',
  sortTabs: SKILL_TABS,
  tabConfigMap: SKILL_TAB_CONFIG,
  defaultTab: 'popular',
  useData: ({ tabConfig, search, category, page, pageSize }) => {
    const { data } = useSuspenseDiscoverSkills({
      skip: page * pageSize,
      limit: pageSize,
      sort_by: tabConfig.sortBy,
      search: search || undefined,
      category: category || undefined,
      member_only: tabConfig.memberOnly || undefined,
      featured_only: tabConfig.featuredOnly || undefined,
    })
    const skillsData = data as DiscoverSkillsResponse
    return {
      results: skillsData.results,
      total: skillsData.total,
      categories: skillsData.categories || [],
    }
  },
  renderCard: (skill, _index, ctx) => (
    <PublicSkillCard skill={skill} variant="compact" layoutMode={ctx.layoutMode} compact={ctx.compact} />
  ),
  // Dynamic category dropdown built from the response facets (migration parity;
  // dropped once search covers category — search-first plan, Phase 4).
  filters: ({ getString, setValues, categories }) => [
    {
      key: 'category',
      label: 'Category',
      value: getString('category', ''),
      options: [
        { value: '', label: 'All Categories' },
        ...categories.map((cat) => ({
          value: cat,
          label: cat.charAt(0).toUpperCase() + cat.slice(1),
        })),
      ],
      onChange: (value) => setValues({ category: value || undefined, page: undefined }),
      width: { xs: 12, sm: 6, md: 4 },
    },
  ],
}

export function DiscoverSkillsPage() {
  return <DiscoveryIndex descriptor={skillsDescriptor} />
}

export default DiscoverSkillsPage
