import React from 'react'
import ExploreIcon from '@mui/icons-material/Explore'
import PersonIcon from '@mui/icons-material/Person'
import { useMediaQuery, useTheme } from '@mui/material'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { api } from '../api'
import type { ParticipationPolicy, ParticipationState } from '../api/accessPolicy'
import type { DiscoverTabConfig } from '../components/discover/types'
import { DiscoveryIndex, type DiscoveryDescriptor } from '../components/discovery/DiscoveryIndex'
import { EcosystemCard } from '../components/discovery/EcosystemCard'
// Direct import for tree-shaking (avoid pulling the whole discovery/shared barrel).
import { SORT_TAB } from '../components/discovery/shared/discoverSortTabs'
import { useSession } from '../components/SessionManager'

export interface PublicEcosystem {
  id: number;
  slug: string;
  name: string;
  description: string;
  logo_url?: string;
  cover_photo_url?: string;
  tags: string[];
  categories: string[];
  verified: boolean;
  featured: boolean;
  access_level: string;
  listed: boolean;
  indexable?: boolean;
  interaction_policy?: Record<string, any>;
  rate_limits?: { views_per_hour?: number; chats_per_hour?: number };
  fork_policy?: string;
  visibility?: string;
  discoverable?: boolean;
  view_count?: number;
  can_interact: boolean;
  interaction_reason?: string | null;
  can_fork: boolean;
  can_rate?: boolean;
  rate_limited?: boolean;
  agent_count?: number;
  conversation_count?: number;
  content_count?: number;
  member_count?: number;
  tool_count?: number;
  workflow_count?: number;
  interaction_count?: number;
  fork_count?: number;
  capabilities?: string[];
  primary_agent?: {
    id: number;
    name: string;
    slug: string;
    avatar_url?: string;
    public_description?: string;
    chat_policy?: string;
    access_level?: string;
    chat_enabled: boolean;
    can_chat?: boolean;
  };
  last_activity?: string;
  created_at?: string;
  primary_agent_id?: number;
  viewer_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null;
  is_member?: boolean;
  viewer_can_join?: boolean;
  participation_policy?: ParticipationPolicy;
  participation_state?: ParticipationState;
  health_status?: 'healthy' | 'degraded' | 'disabled';
  health_reason?: string | null;
  health_detail?: Record<string, unknown> | null;
  is_degraded?: boolean;
  health_sources?: string[];
}

interface DiscoverResponse {
  total: number;
  skip: number;
  limit: number;
  authenticated?: boolean;
  results: PublicEcosystem[];
}

// =============================================================================
// TAB CONFIGURATION
// =============================================================================

type EcosystemTabConfig = { sortBy: string; memberOnly: boolean; featuredOnly: boolean }

const DISCOVER_TABS: DiscoverTabConfig[] = [
  SORT_TAB.featured,
  SORT_TAB.popular,
  SORT_TAB.recent,
  // 'Joined' instead of 'My Ecosystems' so the 4-tab strip fits on a
  // 412 px viewport without wrapping the last tab to two lines.
  { value: 'my-ecosystems', label: 'Joined', icon: <PersonIcon />, requiresAuth: true },
]

const DISCOVER_TAB_CONFIG: Record<string, EcosystemTabConfig> = {
  // featured-SORTED, not featured-ONLY: the default tab surfaces the most
  // prominent ecosystems first, never landing users on an empty view when
  // nothing is curated as featured yet.
  featured: { sortBy: 'featured', memberOnly: false, featuredOnly: false },
  popular: { sortBy: 'popular', memberOnly: false, featuredOnly: false },
  recent: { sortBy: 'recent', memberOnly: false, featuredOnly: false },
  'my-ecosystems': { sortBy: 'recent', memberOnly: true, featuredOnly: false },
}

// =============================================================================
// CARD
//
// Supplies the per-card context (auth + responsive) that the descriptor's plain
// renderCard can't carry; props are preserved from the pre-migration page.
// =============================================================================

function EcosystemDiscoverCard({ ecosystem }: { ecosystem: PublicEcosystem }) {
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  const { isAuthenticated } = useSession()

  return (
    <EcosystemCard
      ecosystem={ecosystem}
      featured={false}
      isAuthenticated={isAuthenticated}
      isMember={ecosystem.is_member}
      isMobile={isMobile}
      layoutMode="grid"
    />
  )
}

// =============================================================================
// DESCRIPTOR
// =============================================================================

const ecosystemsDescriptor: DiscoveryDescriptor<PublicEcosystem, EcosystemTabConfig> = {
  entityKey: 'ecosystem',
  title: 'Discover Ecosystems',
  description: 'Autonomous agent workspaces for exploration',
  icon: <ExploreIcon />,
  seo: {
    title: 'Discover AI Ecosystems',
    description:
      'Browse autonomous AI-agent ecosystems on LaborForge — each a workspace of agents, jobs, skills, and shared memory. Explore what the platform is building.',
    canonicalPath: '/discover',
  },
  webMcpScope: 'discover',
  searchPlaceholder: 'Search ecosystems...',
  sortTabs: DISCOVER_TABS,
  tabConfigMap: DISCOVER_TAB_CONFIG,
  defaultTab: 'featured',
  gridColumns: { xs: 12, sm: 6, md: 4 },
  // Preserve the landing page's established agent hooks (the presenter would
  // otherwise auto-derive "discover-ecosystems-page"/"discover-ecosystems").
  dataAttributes: {
    'game-component': 'discover-page',
    'agent-section': 'discover',
  },
  useData: ({ tabConfig, search, category, page, pageSize, isAuthenticated }) => {
    const { data } = useSuspenseQuery<DiscoverResponse>({
      queryKey: [
        'discover-ecosystems',
        search,
        category,
        tabConfig.sortBy,
        tabConfig.memberOnly,
        tabConfig.featuredOnly,
        page,
        isAuthenticated,
      ],
      queryFn: async () => {
        const params = new URLSearchParams({
          skip: String(page * pageSize),
          limit: String(pageSize),
          sort_by: tabConfig.sortBy,
        })
        if (search) params.append('search', search)
        if (category) params.append('category', category)
        if (tabConfig.memberOnly) params.append('member_only', 'true')
        if (tabConfig.featuredOnly) params.append('featured_only', 'true')
        const response = await api.get(`/api/discover/ecosystems?${params}`)
        return response.data
      },
    })

    // Category facet options come from a separate public endpoint.
    const { data: categoriesData } = useQuery({
      queryKey: ['public-categories'],
      queryFn: async () => (await api.get('/api/public/categories')).data,
    })

    return {
      results: data.results,
      total: data.total,
      categories: categoriesData?.categories || [],
    }
  },
  renderCard: (ecosystem) => <EcosystemDiscoverCard ecosystem={ecosystem} />,
  filters: ({ getString, setValues, categories }) => [
    {
      key: 'category',
      label: 'Category',
      value: getString('category', ''),
      options: [
        { value: '', label: 'All Categories' },
        ...categories.map((cat) => ({ value: cat, label: cat })),
      ],
      onChange: (value) => setValues({ category: value || undefined, page: undefined }),
      width: { xs: 12, sm: 6, md: 4 },
    },
  ],
}

export function DiscoverPage() {
  return <DiscoveryIndex descriptor={ecosystemsDescriptor} />
}

export default DiscoverPage
