import React from 'react'
import AccountTreeIcon from '@mui/icons-material/AccountTree'
import PersonIcon from '@mui/icons-material/Person'
import type { DiscoverWorkflow, DiscoverWorkflowsResponse } from '../api/discover'
import type { DiscoverTabConfig } from '../components/discover/types'
import { DiscoveryIndex, type DiscoveryDescriptor } from '../components/discovery/DiscoveryIndex'
import { WorkflowDiscoverCard } from '../components/discovery'
// Direct import for tree-shaking (avoid pulling the whole discovery/shared barrel).
import { SORT_TAB } from '../components/discovery/shared/discoverSortTabs'
import { useSuspenseDiscoverWorkflows } from '../hooks/useDiscoverWorkflows'

// =============================================================================
// WORKFLOW DESCRIPTOR
//
// Per-entity config for the reusable <DiscoveryIndex>. URL state, sort tabs,
// data fetch, debounced search, pagination, results count, SEO and WebMCP are
// all owned by the shared container.
// =============================================================================

type WorkflowTabConfig = { sortBy: 'popular' | 'recent' | 'alphabetical'; memberOnly: boolean }

const WORKFLOW_TABS: DiscoverTabConfig[] = [
  SORT_TAB.popular,
  SORT_TAB.recent,
  { value: 'member', label: 'Member Access', icon: <PersonIcon />, requiresAuth: true },
]

const WORKFLOW_TAB_CONFIG: Record<string, WorkflowTabConfig> = {
  popular: { sortBy: 'popular', memberOnly: false },
  recent: { sortBy: 'recent', memberOnly: false },
  member: { sortBy: 'recent', memberOnly: true },
}

const workflowsDescriptor: DiscoveryDescriptor<DiscoverWorkflow, WorkflowTabConfig> = {
  entityKey: 'workflow',
  title: 'Workflow Templates',
  description: 'Explore reusable workflows for AI agent automation',
  icon: <AccountTreeIcon />,
  seo: {
    title: 'Multi-Agent Workflows',
    description:
      'Repeatable multi-agent automations — defined once, run on schedule or on demand, and forkable for your own ecosystems.',
    canonicalPath: '/discover/workflows',
  },
  webMcpScope: 'discover-workflows',
  searchPlaceholder: 'Search workflows...',
  sortTabs: WORKFLOW_TABS,
  tabConfigMap: WORKFLOW_TAB_CONFIG,
  defaultTab: 'popular',
  useData: ({ tabConfig, search, page, pageSize }) => {
    const { data } = useSuspenseDiscoverWorkflows({
      skip: page * pageSize,
      limit: pageSize,
      sort_by: tabConfig.sortBy,
      search: search || undefined,
      member_only: tabConfig.memberOnly || undefined,
    })
    const workflowsData = data as DiscoverWorkflowsResponse
    return { results: workflowsData.results, total: workflowsData.total }
  },
  renderCard: (workflow, _index, ctx) => (
    <WorkflowDiscoverCard workflow={workflow} layoutMode={ctx.layoutMode} compact={ctx.compact} />
  ),
}

export function DiscoverWorkflowsPage() {
  return <DiscoveryIndex descriptor={workflowsDescriptor} />
}
