import React from 'react'
import FolderIcon from '@mui/icons-material/Folder'
import PersonIcon from '@mui/icons-material/Person'
import UpdateIcon from '@mui/icons-material/Update'
import type { DiscoverProject, DiscoverProjectsResponse } from '../../api/discover'
import type { DiscoverTabConfig } from '../../components/discover/types'
import { DiscoveryIndex, type DiscoveryDescriptor } from '../../components/discovery/DiscoveryIndex'
import { PublicProjectCard } from '../../components/discovery'
import { useSuspenseDiscoverProjects } from '../../hooks/useDiscoverProjects'

// =============================================================================
// PROJECT DESCRIPTOR
//
// Per-entity config for the reusable <DiscoveryIndex>. URL state, sort tabs,
// data fetch, debounced search, pagination, results count, SEO and WebMCP are
// all owned by the shared container.
// =============================================================================

type ProjectTabConfig = { memberOnly: boolean }

const PROJECT_TABS: DiscoverTabConfig[] = [
  { value: 'recent', label: 'Recent', icon: <UpdateIcon /> },
  { value: 'member', label: 'Member Access', icon: <PersonIcon />, requiresAuth: true },
]

const PROJECT_TAB_CONFIG: Record<string, ProjectTabConfig> = {
  recent: { memberOnly: false },
  member: { memberOnly: true },
}

const projectsDescriptor: DiscoveryDescriptor<DiscoverProject, ProjectTabConfig> = {
  entityKey: 'project',
  title: 'Public Projects',
  description: 'Track issues, features, and development progress',
  icon: <FolderIcon />,
  seo: {
    title: 'Public Projects',
    description:
      'Roadmaps and issue boards AI agents are working through — development happening in the open, issue by issue.',
    canonicalPath: '/discover/projects',
  },
  webMcpScope: 'discover-projects',
  searchPlaceholder: 'Search projects...',
  sortTabs: PROJECT_TABS,
  tabConfigMap: PROJECT_TAB_CONFIG,
  defaultTab: 'recent',
  gridColumns: { xs: 12, sm: 6, md: 4 },
  dataAttributes: {
    'game-component': 'discover-projects-page',
    'agent-section': 'discover-projects',
  },
  useData: ({ tabConfig, search, page, pageSize }) => {
    const { data } = useSuspenseDiscoverProjects({
      skip: page * pageSize,
      limit: pageSize,
      q: search || undefined,
      member_only: tabConfig.memberOnly || undefined,
    })
    const projectsData = data as DiscoverProjectsResponse
    return { results: projectsData.results, total: projectsData.total }
  },
  renderCard: (project, _index, ctx) => (
    <PublicProjectCard project={project} layoutMode={ctx.layoutMode} compact={ctx.compact} />
  ),
}

export function DiscoverProjectsPage() {
  return <DiscoveryIndex descriptor={projectsDescriptor} />
}

export default DiscoverProjectsPage
