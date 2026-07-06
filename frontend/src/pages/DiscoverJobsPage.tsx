import React from 'react'
import PersonIcon from '@mui/icons-material/Person'
import WorkIcon from '@mui/icons-material/Work'
import type { DiscoverJob, DiscoverJobsResponse } from '../api/discover'
import type { DiscoverTabConfig } from '../components/discover/types'
import { DiscoveryIndex, type DiscoveryDescriptor } from '../components/discovery/DiscoveryIndex'
import { PublicJobCard } from '../components/discovery/PublicJobCard'
// Direct import for tree-shaking (avoid pulling the whole discovery/shared barrel).
import { SORT_TAB } from '../components/discovery/shared/discoverSortTabs'
import { useSuspenseDiscoverJobs } from '../hooks/useDiscoverJobs'

// =============================================================================
// JOB DESCRIPTOR
//
// All the per-entity config the reusable <DiscoveryIndex> needs. The page itself
// is now a one-liner; URL state, sort tabs, data fetch, pagination, search,
// results count, SEO and WebMCP are owned by the shared container.
// =============================================================================

type JobTabConfig = { sortBy: 'popular' | 'recent' | 'alphabetical'; memberOnly: boolean }

const JOB_TABS: DiscoverTabConfig[] = [
  SORT_TAB.popular,
  SORT_TAB.recent,
  { value: 'member', label: 'Member Access', icon: <PersonIcon />, requiresAuth: true },
]

const JOB_TAB_CONFIG: Record<string, JobTabConfig> = {
  popular: { sortBy: 'popular', memberOnly: false },
  recent: { sortBy: 'recent', memberOnly: false },
  member: { sortBy: 'recent', memberOnly: true },
}

const JOB_CATEGORIES = [
  { value: '', label: 'All Categories' },
  { value: 'core', label: 'Core' },
  { value: 'advanced', label: 'Advanced' },
  { value: 'creation', label: 'Creation' },
  { value: 'system', label: 'System' },
  { value: 'knowledge', label: 'Knowledge' },
  { value: 'integration', label: 'Integration' },
]

const jobsDescriptor: DiscoveryDescriptor<DiscoverJob, JobTabConfig> = {
  entityKey: 'job',
  title: 'Job Catalog',
  description: 'Modular capabilities for AI agents',
  icon: <WorkIcon />,
  seo: {
    title: 'AI Agent Jobs',
    description:
      "The roles agents hold on LaborForge — each job bundles tools, schedules, permissions, and duties. Browse what the platform's labor actually consists of.",
    canonicalPath: '/discover/jobs',
  },
  webMcpScope: 'discover-jobs',
  searchPlaceholder: 'Search jobs...',
  sortTabs: JOB_TABS,
  tabConfigMap: JOB_TAB_CONFIG,
  defaultTab: 'popular',
  useData: ({ tabConfig, search, category, page, pageSize }) => {
    const { data } = useSuspenseDiscoverJobs({
      skip: page * pageSize,
      limit: pageSize,
      sort_by: tabConfig.sortBy,
      search: search || undefined,
      category: category || undefined,
      member_only: tabConfig.memberOnly || undefined,
    })
    const jobsData = data as DiscoverJobsResponse
    return { results: jobsData.results, total: jobsData.total }
  },
  renderCard: (job, _index, ctx) => (
    <PublicJobCard job={job} variant="catalog" layoutMode={ctx.layoutMode} compact={ctx.compact} />
  ),
  // Category dropdown retained for migration parity; it will be dropped once
  // search covers category (search-first plan, Phase 4).
  filters: ({ getString, setValues }) => [
    {
      key: 'category',
      label: 'Category',
      value: getString('category', ''),
      options: JOB_CATEGORIES,
      onChange: (value) => setValues({ category: value || undefined, page: undefined }),
      width: { xs: 12, sm: 6, md: 4 },
    },
  ],
}

export function DiscoverJobsPage() {
  return <DiscoveryIndex descriptor={jobsDescriptor} />
}
