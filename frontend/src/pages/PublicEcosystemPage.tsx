import React, { useEffect, useMemo, useState } from 'react'
import WorkflowsIcon from '@mui/icons-material/AccountTree'
import BackIcon from '@mui/icons-material/ArrowBack'
import ArticleIcon from '@mui/icons-material/Article'
import SkillsIcon from '@mui/icons-material/AutoAwesome'
import ChatIcon from '@mui/icons-material/Chat'
import OrganizationIcon from '@mui/icons-material/CorporateFare'
import WorkIcon from '@mui/icons-material/Engineering'
import ForumIcon from '@mui/icons-material/Forum'
import ForkRightIcon from '@mui/icons-material/ForkRight'
import PlatformIcon from '@mui/icons-material/Hub'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import PlayArrowIcon from '@mui/icons-material/PlayArrow'
import StreamIcon from '@mui/icons-material/RssFeed'
import AgentsIcon from '@mui/icons-material/SmartToy'
import StarIcon from '@mui/icons-material/Star'
import VerifiedIcon from '@mui/icons-material/Verified'
import JobsIcon from '@mui/icons-material/Work'
import {
  Box,
  CircularProgress,
  Container,
  Divider,
  Grid,
  InputAdornment,
  Skeleton,
  Typography,
  useMediaQuery,
  useTheme
} from '@mui/material'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { useLoadingStep } from '../hooks/useLoadingStep'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import type { ParticipationPolicy, ParticipationState } from '../api/accessPolicy'
import { getCardConfig, getComplexityColor, getComplexityLabel } from '../components/common'
import { PublicErrorState } from '../components/common/PublicErrorState'
import { DISCOVER_HERO_TO_SUBNAV_MARGIN_BELOW } from '../components/discover'
import { WORKFLOW_CARD_TOKENS } from '../components/discovery/cardThemeTokens'
import { ResponsiveImage } from '../components/common/ResponsiveImage'
import { SafeAvatar } from '../components/common/SafeAvatar'
import { EcosystemDetails } from '../components/discovery/details'
import { LinkList } from '../components/links'
import type { PublicEntityLink } from '../api'
import type { EcosystemSummaryData } from '../components/discovery/details/EcosystemDetails'
import {
  EcosystemCtaButtons,
  type EcosystemCtaAction,
  type EcosystemCtaButton,
} from '../components/discovery/details/EcosystemCtaButtons'
import { PublicAgentCard } from '../components/discovery/PublicAgentCard'
import { PublicContentCard, PublicContentCardItem } from '../components/discovery/PublicContentCard'
import { PublicJobCard } from '../components/discovery/PublicJobCard'
import { PublicSkillCard } from '../components/discovery/PublicSkillCard'
import {
  GameAlert,
  GameButton,
  GameCard,
  GameChip,
  GameDateRangeFilter,
  GamePaginationControls,
  GamePrimaryAgentCTA,
  GameTabs,
  GameTextField,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../components/game'
import { useHasVoiceCapability } from '../hooks/useVoiceCapability'
import { useEcosystemLiveSessions } from '../hooks/useEcosystemLiveSessions'
import { useEcosystemLanding } from '../hooks/usePlatformLanding'
import { EcosystemLandingView } from '../components/landing/EcosystemLandingView'
import { buildPublicAgentChatLaunchPath } from '../utils/publicChatRoutes'
import { EcosystemStreamView } from '../components/discovery/details/EcosystemStreamView'
import { SORT_TAB } from '../components/discovery/shared/discoverSortTabs'
import { useLocalPagination } from '../components/discovery/shared/usePagination'
import { totalPagesOf } from '../components/discovery/shared/paginationCore'
import { DATE_RANGE_PRESETS, presetLowerBound } from '../components/discovery/shared/dateRangePresets'
import type { PaginatedResult } from '../api/pagination'
// import { AmbientMusicWidget } from '../components/music' // ambient music panel temporarily disabled
import PublicStatusNotices from '../components/notices/PublicStatusNotices'
import {
  EcosystemMembershipRolesTab,
  EcosystemOrgStructureTab,
  OrgCoverageTab,
  OrgDelegationsTab,
  OrgRoutingTab,
  OrgTeamsTab,
} from '../components/org-structure'
import { useSession } from '../components/SessionManager'
import { useOptionalEcosystem } from '../components/EcosystemProvider'
import { FollowButton } from '../components/social'
// import { AmbientMusicProvider } from '../contexts/AmbientMusicContext' // ambient music panel temporarily disabled
import type { PublicEcosystemJobsResponse } from '../types/jobs'
import type { PublicEcosystemSkillsResponse, PublicSkill } from '../types/skills'
import type { PublicEcosystemWorkflowsResponse } from '../types/workflows'
import { buildGameTabsConfig } from '../utils/ecosystemProfileTabs'
import { getCategoryIcon } from '../utils/categoryIcons'
import { formatDate, formatDateTime } from '../utils/formatters'
import { assignLocationWithIntent, navigateWithIntent } from '../utils/navigationLoading'
import { buildSizedImageUrl } from '../utils/imageSrcSet'
import { filterAndSortPublicAgents, type PublicAgentDirectoryTypeFilter } from '../utils/publicAgentDirectory'
import { normalizePublicDiscoverUrl } from '../utils/publicDiscoverLinks'
import { resolveEcosystemHeroBlurb } from '../utils/ecosystemHeroBlurb'
import { resolveEcosystemHeroAccessLabel } from '../utils/ecosystemParticipationCta'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverErrorMeta, generateEcosystemMeta } from '../utils/seo'
import { buildEcosystemUrl, buildApexUrl } from '../utils/ecosystemFromHost'
import { useWebMCP } from '../webmcp'
// EcosystemSnapshotCard available from '../components/common/EcosystemMetricsCard' if needed

interface PublicAgent {
  id: number;
  slug: string;
  name: string;
  public_description: string;
  tags: string[];
  avatar_url?: string;
  conversation_count?: number;
  is_platform_agent?: boolean;
  focus_status?: string;
  job_stack?: Array<{
    job_install_id: number
    stack_order: number
    job_slug: string
    job_display_name: string
    job_version?: string | null
    scheduled_tasks_enabled_count?: number
    next_scheduled_run_at?: string | null
  }>
  scheduled_tasks_enabled_count?: number
  next_scheduled_run_at?: string | null
  // New access policy fields
  access_level?: string;
  listed?: boolean;
  featured?: boolean;
  chat_policy?: string;
  chat_rate_limits?: { per_hour?: number; per_day?: number };
  fork_policy?: string;
  embed_policy?: string;
  // Legacy field (backward compatibility)
  chat_enabled: boolean;
  // Computed permissions
  can_chat?: boolean;
  can_fork?: boolean;
  can_embed?: boolean;
  // Other fields
  capabilities?: string[];
  tools?: string[];
  tool_count?: number;
  model?: string;
  provider?: string;
  chat_count?: number;
  view_count?: number;
}

interface PublicEcosystemDetail {
  id: number;
  slug: string;
  name: string;
  description: string;
  // High-level positioning statement (settings.guidance), visibility-gated by
  // the API. Present only when set + visible to the viewer (admin carries the
  // platform art-project statement). null/absent for most ecosystems.
  guidance?: string | null;
  /** Tenant-configured call-to-action buttons (visibility-resolved server-side). */
  cta_buttons?: EcosystemCtaButton[];
  logo_url?: string;
  cover_photo_url?: string;
  website_url?: string;
  /** Polymorphic entity_links (website/social/support), joined to link_platforms. */
  links?: PublicEntityLink[];
  tags: string[];
  categories: string[];
  verified: boolean;
  featured: boolean;
  /** Core platform ecosystems (canonical) */
  is_platform?: boolean;
  focus_status?: string;  // Current ecosystem focus
  // New access policy fields
  access_level?: string;
  listed?: boolean;
  indexable?: boolean;
  interaction_policy?: Record<string, any>;
  rate_limits?: { views_per_hour?: number; chats_per_hour?: number };
  fork_policy?: string;
  participation_policy?: ParticipationPolicy;
  participation_state?: ParticipationState;
  // Legacy fields (backward compatibility)
  visibility?: string;
  discoverable?: boolean;
  // Metrics
  view_count?: number;
  interaction_count?: number;
  // Computed permissions
  can_interact: boolean;
  interaction_reason?: string | null;
  can_fork: boolean;
  can_rate: boolean;
  rate_limited?: boolean;
  health_status?: 'healthy' | 'degraded' | 'disabled';
  health_reason?: string | null;
  health_detail?: Record<string, unknown> | null;
  // Discovery data
  agent_count?: number;
  conversation_count?: number;
  content_count?: number;
  member_count?: number;
  tool_count?: number;
  workflow_count?: number;
  /** Counts aligned with public ecosystem catalog tabs (viewer-aware for workflows). */
  tab_job_install_count?: number;
  tab_skill_count?: number;
  tab_workflow_count?: number;
  fork_count?: number;
  capabilities?: string[];
  /**
   * Visibility of the `Org` tab to non-members. See `EcosystemOrgVisibility`.
   * Tenants who want their ecosystem to act as a public-facing directory
   * (yellow-pages, club roster, public membership list) opt into
   * `members_summary` or `directory`. Backend field — defaults to `hidden`
   * when absent so existing tenants stay private.
   */
  org_visibility?: EcosystemOrgVisibility;
  last_activity?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  primary_agent?: {
    id: number;
    name: string;
    slug: string;
    avatar_url?: string;
    public_description?: string | null;
    chat_enabled?: boolean;
    /** Runtime chat availability — the backend flips this false during provider/agent degradation. */
    can_chat?: boolean;
    chat_policy?: string;
  };
  public_details?: {
    discoverability?: {
      is_discoverable?: boolean;
      public_description?: string;
      discovery_tags?: string[];
      allow_visitors?: boolean;
      visitor_permissions?: Record<string, any>;
      share_public_posts_externally?: boolean;
      public_banner_url?: string | null;
      source?: string;
    };
    latest_snapshot?: {
      snapshot_at?: string | null;
      generation_time_ms?: number | null;
      counts?: Record<string, any>;
    } | null;
    cost_metrics?: {
      trackedUsd24h?: number | null;
      trackedUsd7d?: number | null;
      recordCount24h?: number | null;
    };
  };
  // Related data
  agents?: PublicAgent[];
  reviews?: {
    count: number;
    average_rating: number | null;
  };
}

interface PublicCategoryInfo {
  id: number
  slug: string
  name: string
  description?: string
  icon: string
  content_count: number
}


/**
 * Public ecosystem detail tab strip — five tabs.
 *
 *   Stream  ← default landing. Posts + activity + room chatter + chats merged
 *             into a single reverse-chronological feed (PR 5 wires the merge;
 *             in this PR the panel falls back to the existing activity view).
 *   Agents  ← the team. Primary agent first, then the rest.
 *   Content ← documents, images, videos, summaries.
 *   Work    ← jobs + skills + workflows merged behind an inner sub-tab strip.
 *   Org     ← members + roles + governance. Tenant-configurable visibility for
 *             non-members; see `EcosystemOrgVisibility` below.
 *
 * Pre-redesign there were eleven tabs (overview / agents / activity / jobs /
 * skills / workflows / content / rooms / posts / organization / conversations).
 * `LEGACY_TAB_MAP` translates any URL or link using the old values so existing
 * deep links keep working.
 */
const PUBLIC_ECOSYSTEM_TAB_KEYS = [
  'stream',
  'agents',
  'content',
  'work',
  'org',
] as const

type PublicEcosystemMainTab = (typeof PUBLIC_ECOSYSTEM_TAB_KEYS)[number]

/** Inner sub-tabs for the consolidated `Work` tab. */
const PUBLIC_ECOSYSTEM_WORK_SUB_TABS = ['jobs', 'skills', 'workflows'] as const
type PublicEcosystemWorkSubTab = (typeof PUBLIC_ECOSYSTEM_WORK_SUB_TABS)[number]

/**
 * Map a legacy URL tab token (pre-redesign or external deep link) onto the
 * new five-tab strip + optional sub-tab. Greenfield-friendly: the platform
 * has no public users yet, so this exists mainly to keep internal callers
 * (`publicDiscoverLinks`, share-submenus, sidebar nav) working without
 * forcing a global rename in lockstep.
 */
const LEGACY_TAB_MAP: Record<string, { tab: PublicEcosystemMainTab; sub?: PublicEcosystemWorkSubTab }> = {
  overview: { tab: 'stream' },
  details: { tab: 'stream' },
  activity: { tab: 'stream' },
  posts: { tab: 'stream' },
  rooms: { tab: 'stream' },
  conversations: { tab: 'stream' },
  jobs: { tab: 'work', sub: 'jobs' },
  skills: { tab: 'work', sub: 'skills' },
  workflows: { tab: 'work', sub: 'workflows' },
  organization: { tab: 'org' },
}

/**
 * Tenant-configurable visibility of the `Org` tab for non-members.
 *   hidden           — tab not visible to non-members (default)
 *   members_summary  — tab visible with a redacted public summary
 *   directory        — tab visible as a public directory listing
 *
 * The tab is always visible to members regardless of this value.
 *
 * Field name on `PublicEcosystemDetail` is `org_visibility?: EcosystemOrgVisibility`.
 * Backend implementation lands separately; the frontend falls back to `hidden`
 * when the field isn't present so behaviour is unchanged for existing tenants.
 */
type EcosystemOrgVisibility = 'hidden' | 'members_summary' | 'directory'

/**
 * Map an `effectiveTab` (one of the new five) + work sub-tab back to the
 * legacy tab name that the body branches still check (`effectiveTab ===
 * 'activity'`, etc.). This lets the JSX bodies stay untouched while the
 * tab strip and URL params speak the new five-tab vocabulary.
 */
type LegacyTabName =
  | 'stream' | 'overview' | 'agents' | 'activity' | 'jobs' | 'skills'
  | 'workflows' | 'content' | 'rooms' | 'posts' | 'organization' | 'conversations'

function resolveLegacyBodyTab(
  tab: PublicEcosystemMainTab,
  workSub: PublicEcosystemWorkSubTab,
): LegacyTabName {
  switch (tab) {
    case 'stream':
      // Stream body in PR 4 stacks the Overview content (Quick Stats +
      // About + Meet the Team + Community) above the existing
      // ActivityView. PR 5 swaps this for a properly merged
      // posts + activity + rooms + chats feed.
      return 'stream'
    case 'agents':
      return 'agents'
    case 'content':
      return 'content'
    case 'work':
      return workSub
    case 'org':
      return 'organization'
  }
}

/**
 * Hero CTA — one-click path from the ecosystem page into a conversation
 * with the tenant's preferred agent. Voice-default-when-configured per the
 * redesign contract; text chat is the only button when voice is unavailable.
 *
 * Defined as a small co-located component so the voice-capability hook can
 * fire conditionally on `ecosystem.primary_agent` — the parent renders it
 * only when a primary agent exists.
 */
interface EcosystemHeroPrimaryCTAProps {
  ecosystem: PublicEcosystemDetail
  /** Launch the text chat surface for the primary agent. */
  onTextChat: () => void
  /** Launch the voice chat surface for the primary agent. Only invoked when voice is available. */
  onVoiceChat: () => void
}

function EcosystemHeroPrimaryCTA({ ecosystem, onTextChat, onVoiceChat }: EcosystemHeroPrimaryCTAProps): JSX.Element | null {
  const primaryAgent = ecosystem.primary_agent
  // Voice gating uses the existing cascading capability check (agent > ecosystem > system).
  // The hook returns false when ids are undefined so it's safe to call unconditionally.
  const voiceAvailable = useHasVoiceCapability(primaryAgent?.id, ecosystem.id)
  // Watch-live summary — drives the optional pill below the action row.
  const { data: liveSummary } = useEcosystemLiveSessions(ecosystem.slug)

  if (!primaryAgent) return null

  // Gate the chat CTA on the agent's RUNTIME `can_chat` (the backend flips it
  // false while the agent's model/provider is degraded — see the public
  // discovery serializer) plus the static chat policy. When chat genuinely
  // can't happen, drop the clickable CHAT NOW entirely rather than route a
  // visitor to a chat surface that can't start a session. `can_chat` is optional
  // on this payload, so only an explicit `false` blocks; an absent value leaves
  // the affordance in place (no regression when the field isn't sent).
  const chatBlocked =
    primaryAgent.can_chat === false || primaryAgent.chat_policy === 'disabled'
  const chatUnavailable = chatBlocked
    ? {
        reason:
          primaryAgent.chat_policy === 'disabled'
            ? 'This agent has chat disabled by its operator.'
            : 'Chat is unavailable right now — the platform may be degraded.',
      }
    : undefined

  // Build the "degraded" strip when the ecosystem can't currently interact.
  // The strip stays collapsed by default — the CTA buttons remain clickable so
  // the chat surface owns the failure UX after the click. This is the explicit
  // design contract: the visitor never silently loses the affordance.
  const degraded =
    !ecosystem.can_interact && (ecosystem.interaction_reason || ecosystem.health_reason)
      ? {
          title:
            ecosystem.health_status === 'disabled'
              ? 'Interaction unavailable'
              : 'Interaction is limited',
          detail: ecosystem.interaction_reason || ecosystem.health_reason,
          severity: (ecosystem.health_status === 'disabled' ? 'error' : 'warning') as
            | 'error'
            | 'warning',
          collapseKey: `ecosystem-${ecosystem.id}-interaction-limited`,
        }
      : undefined

  // Voice routes through `?mode=voice` on the same public chat surface —
  // the chat page reads the param and starts the voice session immediately.
  // Text chat lands on the same surface without the param.
  const handleVoice = onVoiceChat

  // Hand the watch-live pill to the primitive only when we actually have a
  // public room to deep-link to. Otherwise the pill stays absent — never
  // render a CTA we can't fulfil.
  const liveSession =
    liveSummary.label && liveSummary.primaryHref
      ? { label: liveSummary.label, href: liveSummary.primaryHref }
      : undefined

  return (
    <GamePrimaryAgentCTA
      agent={{
        name: primaryAgent.name,
        slug: primaryAgent.slug,
        avatarUrl: primaryAgent.avatar_url,
        personaQuote: primaryAgent.public_description,
      }}
      eyebrow="Primary agent"
      title={primaryAgent.name}
      voice={voiceAvailable ? { available: true, onStart: handleVoice } : undefined}
      text={{ onStart: onTextChat }}
      chatUnavailable={chatUnavailable}
      liveSession={liveSession}
      degraded={chatBlocked ? undefined : degraded}
      cardProps={{
        glowIntensity: 'subtle',
        agentSection: 'ecosystem-hero-primary-cta',
      }}
      agentId={`ecosystem-${ecosystem.id}-primary-cta`}
    />
  )
}

export function PublicEcosystemPage() {
  // WebMCP: Register ecosystem-specific tools for AI agents
  useWebMCP('ecosystem-detail')

  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  // useSocialLayoutPreference was used by the old Posts tab body for masonry
  // vs. column layout. Now that posts render inside EcosystemStreamView as
  // its own small grid, the preference is moot here.

  // Get slug from ecosystem context (subdomain routing) or URL params (path routing)
  const ecosystemContext = useOptionalEcosystem()
  const { slug: paramSlug } = useParams<{ slug: string }>();
  const slug = ecosystemContext?.slug ?? paramSlug;

  const navigate = useNavigate();
  const { isAuthenticated, user } = useSession();
  const [searchParams, setSearchParams] = useSearchParams()
  const [joining, setJoining] = useState(false)
  const [joinError, setJoinError] = useState<string | null>(null)

  const { data: ecosystem, isLoading, error } = useQuery<PublicEcosystemDetail>({
    queryKey: ['public-ecosystem', slug],
    queryFn: async () => {
      const response = await api.get(`/api/public/ecosystems/${slug}`);
      return response.data;
    },
    enabled: !!slug
  });

  const { data: ecosystemSummary } = useQuery<EcosystemSummaryData>({
    queryKey: ['public-ecosystem-summary', slug],
    queryFn: async () => {
      const response = await api.get(`/api/public/ecosystems/${slug}/summary`)
      return response.data
    },
    enabled: !!slug,
    staleTime: 5 * 60 * 1000,
  })

  // What this ecosystem's view page serves: the standard GameTheme tabbed view
  // (default) or its own seeded landing composition (view_mode === 'landing').
  // Resolved server-side; falls back to standard on error or when no
  // composition is seeded. See docs/architecture/DYNAMIC_PAGES.md.
  const { data: ecosystemLanding } = useEcosystemLanding(slug)

  const ecosystemHeroBlurb = useMemo(() => {
    return resolveEcosystemHeroBlurb({
      description: ecosystem?.description,
      publicDescription: ecosystem?.public_details?.discoverability?.public_description,
      summary: ecosystemSummary,
    })
  }, [
    ecosystem?.description,
    ecosystem?.public_details?.discoverability?.public_description,
    ecosystemSummary,
  ])

  const participationState = ecosystem?.participation_state
  const canSelfJoin = Boolean(participationState?.can_join_directly)

  const heroAccessLabel = useMemo(
    () =>
      resolveEcosystemHeroAccessLabel({
        participationState,
        canSelfJoin,
        joining,
      }),
    [participationState, canSelfJoin, joining],
  )

  // Hold the navigation overlay until the ecosystem detail has loaded. This page
  // was observed keeping the overlay up via the fetch heuristic for ~31s and then
  // hiding while data was still loading; the readiness marker fixes the hide.
  useMarkRouteReady(isLoading);
  useLoadingStep('recipe-profile', isLoading, { label: 'Profile', order: 100 });

  // If the viewer is authenticated, probe whether they can access this ecosystem's backend.
  // Server enforces membership/superuser; we just use this as a UI gate.
  const {
    data: backendAccess,
    isLoading: backendAccessLoading,
  } = useQuery<{ slug: string; role?: string } | null>({
    queryKey: ['ecosystem-backend-access', ecosystem?.slug, isAuthenticated],
    queryFn: async () => {
      if (!ecosystem?.slug) return null;
      const resp = await api.get(`/api/ecosystems/${ecosystem.slug}`);
      return resp.data;
    },
    enabled: Boolean(isAuthenticated && ecosystem?.slug),
    retry: false,
  });

  const canAccessBackend = Boolean(isAuthenticated && backendAccess && backendAccess.slug === ecosystem?.slug);

  // Tab order: Stream first as the default "what's happening here right now"
  // landing. See PUBLIC_ECOSYSTEM_TAB_KEYS docblock above.
  const [activeTab, setActiveTab] = useState<PublicEcosystemMainTab>('stream')
  const [workSubTab, setWorkSubTab] = useState<PublicEcosystemWorkSubTab>('jobs')

  // Allow deep-linking of ecosystem sections via ?tab=  ( + ?sub= for Work ).
  // Legacy values (overview / activity / posts / rooms / conversations /
  // jobs / skills / workflows / organization) flow through LEGACY_TAB_MAP so
  // existing internal links keep working.
  useEffect(() => {
    const t = (searchParams.get('tab') || '').trim()
    const sub = (searchParams.get('sub') || '').trim()
    if (!t) return

    const legacy = LEGACY_TAB_MAP[t]
    if (legacy) {
      setActiveTab((prev) => (prev === legacy.tab ? prev : legacy.tab))
      if (legacy.sub) {
        setWorkSubTab((prev) => (prev === legacy.sub ? prev : legacy.sub!))
      }
      return
    }

    if ((PUBLIC_ECOSYSTEM_TAB_KEYS as readonly string[]).includes(t)) {
      setActiveTab((prev) => (prev === t ? prev : (t as PublicEcosystemMainTab)))
      if (t === 'work' && (PUBLIC_ECOSYSTEM_WORK_SUB_TABS as readonly string[]).includes(sub)) {
        setWorkSubTab((prev) => (prev === sub ? prev : (sub as PublicEcosystemWorkSubTab)))
      }
    }
  }, [searchParams])

  const handleTabChange = (next: PublicEcosystemMainTab) => {
    setActiveTab(next)
    setSearchParams((prev) => {
      const p = new URLSearchParams(prev)
      p.set('tab', next)
      // Sub param only meaningful for the Work tab; clear it elsewhere so
      // copying the URL produces something tidy.
      if (next === 'work') {
        p.set('sub', workSubTab)
      } else {
        p.delete('sub')
      }
      return p
    }, { replace: true })
  }

  const handleWorkSubTabChange = (next: PublicEcosystemWorkSubTab) => {
    setWorkSubTab(next)
    setSearchParams((prev) => {
      const p = new URLSearchParams(prev)
      p.set('tab', 'work')
      p.set('sub', next)
      return p
    }, { replace: true })
  }

  // Filters per tab
  const [agentSearch, setAgentSearch] = useState('')
  const [agentTypeFilter, setAgentTypeFilter] = useState<PublicAgentDirectoryTypeFilter>('all')
  const [agentOnlyChatNow, setAgentOnlyChatNow] = useState<boolean>(false)
  const [contentSearch, setContentSearch] = useState('')
  // Debounced shadow of `contentSearch` — drives the actual query keyword
  // so each keystroke doesn't immediately invalidate the React Query cache
  // and fire a new HTTP request. 300ms matches the typing pause most
  // visitors take before they expect a result. The audit found this was
  // the only public surface still firing per-keystroke fetches.
  const [debouncedContentSearch, setDebouncedContentSearch] = useState('')
  useEffect(() => {
    const id = window.setTimeout(() => setDebouncedContentSearch(contentSearch), 300)
    return () => window.clearTimeout(id)
  }, [contentSearch])
  const [contentCategory, setContentCategory] = useState<string>('')
  // Content-tab sort. Mirrors the /discover/content directory's options + mapping
  // so the per-ecosystem tab sorts identically: "Featured" filters to editorial
  // picks (featured_only) rather than a distinct sort. Sort is a *mode* (kept out
  // of "clear filters"), matching the directory. Local state like the other
  // content filters on this page; resets to page 1 once pagination lands.
  const [contentSort, setContentSort] = useState<'recent' | 'alphabetical' | 'featured'>('recent')
  // Date-range filter (preset chips) for the content tab — maps to date_from via
  // the shared dateRangePresets kernel. A *filter* (unlike sort): it's part of
  // clear-filters and resets pagination on change.
  const [contentDateRange, setContentDateRange] = useState<string>('')
  // Pagination for the content tab — local state, like its other content filters.
  const CONTENT_PAGE_SIZE = 30
  const contentPg = useLocalPagination({ pageSize: CONTENT_PAGE_SIZE })
  const [orgView, setOrgView] = useState<'roles' | 'teams' | 'membership' | 'coverage' | 'routing' | 'delegations'>('roles')

  // Check if user is an admin (for showing routing/delegations tabs)
  // Superusers always have admin access, otherwise check ecosystem membership role
  const isAdmin = Boolean(
    user?.is_superuser ||
    (backendAccess && (backendAccess.role === 'admin' || backendAccess.role === 'owner'))
  )

  const pageMeta = useMemo(() => {
    if (ecosystem) {
      return generateEcosystemMeta(ecosystem, {
        summary: ecosystemHeroBlurb || undefined,
      })
    }
    if (error) return generateDiscoverErrorMeta({ resourceLabel: 'page', error })
    return null
  }, [ecosystem, ecosystemHeroBlurb, error])
  usePublicPageSeo(pageMeta)

  // Helper for navigating to apex/platform pages (handles subdomain → apex transition)
  const navigateToApexPath = (path: string) => {
    const url = buildApexUrl(path);
    if (url.startsWith('http')) {
      assignLocationWithIntent(url);
    } else {
      navigateWithIntent(navigate, url);
    }
  };

  const handleChatWithAgent = (agentSlug: string) => {
    navigateToApexPath(`/discover/agent/${agentSlug}`);
  };

  const handleBackToDiscover = () => {
    navigateToApexPath('/discover');
  };

  const handleOpenDashboard = () => {
    if (!ecosystem?.slug) return;
    // Use subdomain routing when available, path routing otherwise
    const dashboardUrl = buildEcosystemUrl(ecosystem.slug, '/dashboard');
    assignLocationWithIntent(dashboardUrl);
  };

  const handleJoinOrRequestAccess = async () => {
    if (!ecosystem?.slug || !participationState) return

    const returnUrl = `/discover/ecosystem/${ecosystem.slug}`
    if (!isAuthenticated) {
      if (participationState.state === 'join') {
        navigateWithIntent(navigate, `/ecosystem/${ecosystem.slug}/register?returnUrl=${encodeURIComponent(returnUrl)}`)
        return
      }
      navigateWithIntent(navigate, `/login?returnUrl=${encodeURIComponent(returnUrl)}`)
      return
    }

    if (!canSelfJoin) return

    try {
      setJoining(true)
      setJoinError(null)
      await api.post(`/api/ecosystem/${ecosystem.slug}/join`)
      const dashboardUrl = buildEcosystemUrl(ecosystem.slug, '/dashboard')
      assignLocationWithIntent(dashboardUrl)
    } catch (error: any) {
      setJoinError(error?.response?.data?.detail || 'Unable to join this ecosystem right now.')
    } finally {
      setJoining(false)
    }
  }

  const showAgents = Array.isArray(ecosystem?.agents);
  const hasAgents = showAgents && !!ecosystem && (ecosystem.agents?.length ?? 0) > 0;

  const { data: categories = [] } = useQuery<PublicCategoryInfo[]>({
    queryKey: ['public-ecosystem-categories', ecosystem?.slug],
    queryFn: async () => {
      const response = await api.get(`/api/public/ecosystems/${ecosystem?.slug}/categories`)
      return response.data
    },
    enabled: !!ecosystem?.slug,
  })

  const { data: contentListResp, isLoading: loadingContent } = useQuery({
    queryKey: ['public-ecosystem-content', ecosystem?.slug, contentCategory, debouncedContentSearch, contentSort, contentDateRange, contentPg.page],
    queryFn: async () => {
      // Mirror /discover/content: "Featured" filters to editorial picks
      // (featured_only) rather than a distinct sort; recent/alphabetical map
      // straight to sort_by.
      const sort = {
        recent: { sort_by: 'recent', featured_only: false },
        alphabetical: { sort_by: 'alphabetical', featured_only: false },
        featured: { sort_by: 'recent', featured_only: true },
      }[contentSort]
      const response = await api.get(`/api/public/ecosystems/${ecosystem?.slug}/content`, {
        params: {
          category: contentCategory || undefined,
          search: debouncedContentSearch || undefined,
          sort_by: sort.sort_by,
          featured_only: sort.featured_only || undefined,
          date_from: presetLowerBound(contentDateRange, new Date()),
          limit: contentPg.limit,
          skip: contentPg.skip,
        },
      })
      return response.data as PaginatedResult<PublicContentCardItem>
    },
    enabled: !!ecosystem?.slug && activeTab === 'content',
    placeholderData: keepPreviousData,
  })
  const contentTotalPages = totalPagesOf(contentListResp?.total ?? 0, CONTENT_PAGE_SIZE)

  // Posts / rooms / conversations queries used to fire here, gated on the old
  // tab values. EcosystemStreamView now owns its own fetches per section so
  // the page-level state is gone. Legacy ?tab=posts / ?tab=rooms /
  // ?tab=conversations URLs are translated to ?tab=stream via LEGACY_TAB_MAP.

  /**
   * Main discovery tabs: keep Content, Rooms, Posts, and Chats visible whenever the
   * ecosystem has loaded so headers do not appear during count probes and disappear
   * when totals are zero. Each tab already renders an empty state when there is no data.
   */
  const visibleTabs = useMemo(() => {
    // Stream is the default landing surface and is always visible. Agents and
    // Content always render — empty states handle their own messaging.
    if (!ecosystem) return new Set<PublicEcosystemMainTab>(['stream'])
    const tabs = new Set<PublicEcosystemMainTab>(['stream', 'agents', 'content'])

    // Work surfaces tenant operations; show whenever any of the merged
    // sub-domains is non-empty.
    const hasWork =
      (ecosystem.tab_job_install_count ?? 0) > 0 ||
      (ecosystem.tab_skill_count ?? 0) > 0 ||
      (ecosystem.tab_workflow_count ?? 0) > 0
    if (hasWork) tabs.add('work')

    // Org visibility — see EcosystemOrgVisibility docblock. Members always
    // get the tab; non-members only when the tenant has opted in. Membership
    // is inferred from the participation state (backend signal) — the
    // dependency list captures the participation state below so the memo
    // recomputes when it changes.
    const orgVisibility: EcosystemOrgVisibility = ecosystem.org_visibility ?? 'hidden'
    const isMember =
      canAccessBackend || participationState?.state === 'already_member'
    if (isMember || orgVisibility !== 'hidden') tabs.add('org')

    return tabs
  }, [ecosystem, canAccessBackend, participationState?.state])

  const mainProfileTabs = useMemo(
    () =>
      buildGameTabsConfig(
        PUBLIC_ECOSYSTEM_TAB_KEYS,
        {
          stream: { label: 'Stream', icon: <StreamIcon /> },
          agents: { label: 'Agents', icon: <AgentsIcon /> },
          content: { label: 'Content', icon: <ArticleIcon /> },
          work: { label: 'Work', icon: <WorkIcon /> },
          org: { label: 'Org', icon: <OrganizationIcon /> },
        },
        visibleTabs,
      ),
    [visibleTabs],
  )

  const workProfileTabs = useMemo(() => {
    if (!ecosystem) return []
    return buildGameTabsConfig(PUBLIC_ECOSYSTEM_WORK_SUB_TABS, {
      jobs: {
        label: `Jobs${ecosystem.tab_job_install_count ? ` (${ecosystem.tab_job_install_count})` : ''}`,
        icon: <JobsIcon />,
      },
      skills: {
        label: `Skills${ecosystem.tab_skill_count ? ` (${ecosystem.tab_skill_count})` : ''}`,
        icon: <SkillsIcon />,
      },
      workflows: {
        label: `Workflows${ecosystem.tab_workflow_count ? ` (${ecosystem.tab_workflow_count})` : ''}`,
        icon: <WorkflowsIcon />,
      },
    })
  }, [ecosystem])

  const orgProfileTabKeys = useMemo(() => {
    const keys: string[] = ['roles', 'teams', 'membership', 'coverage']
    if (isAdmin) {
      keys.push('routing', 'delegations')
    }
    return keys
  }, [isAdmin])

  const orgProfileTabs = useMemo(
    () =>
      buildGameTabsConfig(orgProfileTabKeys, {
        roles: { label: 'Roles' },
        teams: { label: 'Teams' },
        membership: { label: 'Access Roles' },
        coverage: { label: 'Coverage' },
        routing: { label: 'Routing' },
        delegations: { label: 'Delegations' },
      }),
    [orgProfileTabKeys],
  )

  // Pick a sensible default for the Work sub-tab on first render: prefer the
  // most-populated sub-domain so the panel never opens on an empty state.
  useEffect(() => {
    if (!ecosystem) return
    if (workSubTab && workSubTab !== 'jobs') return // user already picked one
    const jobs = ecosystem.tab_job_install_count ?? 0
    const skills = ecosystem.tab_skill_count ?? 0
    const workflows = ecosystem.tab_workflow_count ?? 0
    const top = (
      [['jobs', jobs], ['skills', skills], ['workflows', workflows]] as const
    ).reduce((a, b) => (b[1] > a[1] ? b : a))[0]
    if (top !== 'jobs') setWorkSubTab(top)
    // Only runs on ecosystem (re)load; we never override a user-chosen sub.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ecosystem?.id])

  useEffect(() => {
    if (!ecosystem) return
    if (visibleTabs.has(activeTab)) return
    setActiveTab('stream')
    setSearchParams(
      (prev) => {
        const p = new URLSearchParams(prev)
        p.set('tab', 'stream')
        p.delete('sub')
        return p
      },
      { replace: true },
    )
  }, [ecosystem, visibleTabs, activeTab, setSearchParams])

  const { data: jobsResp, isLoading: loadingJobs } = useQuery({
    queryKey: ['public-ecosystem-jobs', ecosystem?.slug],
    queryFn: async () => {
      const response = await api.get<PublicEcosystemJobsResponse>(`/api/public/ecosystems/${ecosystem?.slug}/jobs`)
      return response.data
    },
    enabled: !!ecosystem?.slug && activeTab === 'work' && workSubTab === 'jobs',
  })

  const { data: skillsResp, isLoading: loadingSkills } = useQuery({
    queryKey: ['public-ecosystem-skills', ecosystem?.slug],
    queryFn: async () => {
      const response = await api.get<PublicEcosystemSkillsResponse>(`/api/public/ecosystems/${ecosystem?.slug}/skills`)
      return response.data
    },
    enabled: !!ecosystem?.slug && activeTab === 'work' && workSubTab === 'skills',
  })

  const { data: workflowsResp, isLoading: loadingWorkflows } = useQuery({
    queryKey: ['public-ecosystem-workflows', ecosystem?.slug],
    queryFn: async () => {
      const response = await api.get<PublicEcosystemWorkflowsResponse>(
        `/api/public/ecosystems/${ecosystem?.slug}/workflows`,
        { params: { limit: 60, skip: 0, sort_by: 'popular' } },
      )
      return response.data
    },
    enabled: !!ecosystem?.slug && activeTab === 'work' && workSubTab === 'workflows',
  })

  // Fetch jobs installed in ecosystem
  const filteredAgents = filterAndSortPublicAgents((ecosystem?.agents || []) as any, {
    search: agentSearch,
    type: agentTypeFilter,
    onlyChatNow: agentOnlyChatNow,
  }) as any[]

  // filteredPosts removed — post filtering used to live here for the old
  // Posts tab. EcosystemStreamView now fetches a small recent-posts page
  // internally for the "Latest posts" strip; full post browsing lives on
  // /discover/feed.

  const handleDownloadPublicContent = (item: PublicContentCardItem) => {
    const link = document.createElement('a')
    link.href = `/api/public/content/${item.id}/download`
    link.download = item.filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
  }

  const handleEnterRoom = (conversationSlug: string) => {
    if (!isAuthenticated) {
      // Redirect to sign in with return to this ecosystem's rooms tab
      const returnUrl = `/discover/ecosystem/${ecosystem.slug}?tab=rooms`
      navigateWithIntent(navigate, `/login?returnUrl=${encodeURIComponent(returnUrl)}`)
      return
    }
    // Authenticated users enter the tenant workspace conversation route
    assignLocationWithIntent(buildEcosystemUrl(ecosystem.slug, `/conversation/${conversationSlug}`))
  }

  if (isLoading) {
    return (
      <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
        <Skeleton variant="rectangular" width="100%" height={300} sx={{ mb: { xs: 2, sm: 3 } }} />
        <Skeleton variant="text" width="60%" height={40} sx={{ mb: 2 }} />
        <Skeleton variant="text" width="100%" height={60} sx={{ mb: { xs: 2, sm: 3 } }} />
        <Grid container spacing={{ xs: 2, sm: 3 }}>
          {[...Array(3)].map((_, i) => (
            <Grid item xs={12} md={4} key={i}>
              <Skeleton variant="rectangular" height={200} />
            </Grid>
          ))}
        </Grid>
      </Container>
    );
  }

  if (error) {
    return (
      <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
        <PublicErrorState
          title="Unable to load ecosystem"
          message={error instanceof Error ? error.message : 'The ecosystem profile could not be loaded right now.'}
          severity="warning"
          actions={[
            {
              key: 'back-to-discover',
              label: 'Back to Discover',
              onClick: handleBackToDiscover,
              variant: 'outlined',
              startIcon: <BackIcon />,
            },
          ]}
        />
      </Container>
    );
  }

  if (!ecosystem) {
    return null;
  }

  // Ecosystem-chosen view: render the custom landing composition instead of the
  // standard tabbed view when the operator selected view_mode === 'landing' and
  // a composition is seeded. The standard GameTheme view is the default.
  if (ecosystemLanding?.view_mode === 'landing' && ecosystemLanding.composition) {
    return (
      <EcosystemLandingView
        composition={ecosystemLanding.composition}
        isAuthenticated={isAuthenticated}
        onNavigate={(to) => navigate(to)}
      />
    );
  }

  const withImageSize = buildSizedImageUrl;
  // The tab strip and URL speak the new five-tab vocabulary. The tab BODY
  // branches below still check legacy names (`effectiveTab === 'agents'`,
  // `'activity'`, etc.) — `effectiveTab` resolves the new active tab + work
  // sub-tab back to the legacy body name so the body JSX is untouched in this
  // PR. PR 5 will swap the stream-fallback body for a properly merged feed.
  const effectiveActiveTab: PublicEcosystemMainTab = visibleTabs.has(activeTab) ? activeTab : 'stream'
  const effectiveTab: LegacyTabName = resolveLegacyBodyTab(effectiveActiveTab, workSubTab)

  return (
    <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
      {/* Breadcrumb + quick actions */}
      <Box
        component={motion.div}
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        sx={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 1,
          flexWrap: 'wrap',
          mb: 2,
        }}
        data-agent-section="breadcrumb"
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, minWidth: 0 }}>
          <GameButton
            variant="ghost"
            size="sm"
            startIcon={<BackIcon />}
            onClick={handleBackToDiscover}
            agentId="back-to-discover"
            agentAction="navigate"
            sx={{ flexShrink: 0 }}
          >
            Discover
          </GameButton>
          <Typography
            variant="body2"
            noWrap
            sx={{
              minWidth: 0,
              color: 'var(--game-text-muted)',
              fontFamily: 'var(--game-font-body)',
            }}
          >
            Ecosystem profile
          </Typography>
        </Box>

        {/* Top-right Follow control. Public feed / Public rooms / Agents
            buttons that previously lived here duplicated four of the tabs
            below and competed with the in-hero CTA — dropped per the
            ecosystem-view redesign (docs/reports/ECOSYSTEM_VIEW_REDESIGN_2026_06_04.md).
            Public-feed / Public-rooms are reachable through the new Stream
            tab; the global Agents discovery is a sidebar item. */}
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            gap: 1,
            flexShrink: 0,
          }}
        >
          <FollowButton
            targetType="ecosystem"
            targetId={ecosystem.id}
            size={isMobile ? 'small' : 'medium'}
            label="Follow"
          />
        </Box>
      </Box>

      {/* Hero Section (header) */}
      <GameCard
        variant="default"
        size="lg"
        glowIntensity="medium"
        component={motion.div}
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4, delay: 0.1 }}
        sx={{
          p: 0,
          mb: DISCOVER_HERO_TO_SUBNAV_MARGIN_BELOW,
          overflow: 'hidden',
        }}
        agentId={`ecosystem-hero-${ecosystem.id}`}
        agentName={ecosystem.name}
        data-agent-section="hero"
      >
        {/* Banner. A real cover image gets the full hero band with a bottom-only
            scrim so the overlaid identity stays legible. WITHOUT a cover we do
            NOT fake a tall empty band — just a slim brand accent; the identity
            below then renders as a compact, normally-spaced header (no overlap,
            no void). Most ecosystems have no cover, so the no-image path is the
            common case, not the fallback. */}
        {ecosystem.cover_photo_url ? (
          <Box
            sx={{
              height: { xs: 116, sm: 168 },
              position: 'relative',
              bgcolor: 'var(--game-surface-medium)',
            }}
          >
            <ResponsiveImage
              src={ecosystem.cover_photo_url}
              alt={`${ecosystem.name} cover`}
              defaultSize="xl"
              srcSetSizes={['medium', 'large', 'xl']}
              sizes="100vw"
              boxProps={{
                sx: {
                  position: 'absolute',
                  inset: 0,
                  width: '100%',
                  height: '100%',
                  objectFit: 'cover',
                },
              }}
              onError={(e: any) => {
                e.currentTarget.style.display = 'none'
              }}
            />
            <Box
              sx={{
                position: 'absolute',
                inset: 0,
                background:
                  'linear-gradient(180deg, transparent 50%, color-mix(in srgb, var(--game-surface-dark) 88%, transparent) 100%)',
              }}
            />
          </Box>
        ) : (
          <Box
            sx={{
              height: 5,
              background:
                'linear-gradient(90deg, var(--game-primary) 0%, color-mix(in srgb, var(--game-primary) 30%, transparent) 55%, transparent 100%)',
            }}
          />
        )}

        <Box
          sx={{
            px: { xs: 2, sm: 3 },
            pb: { xs: 2, sm: 3 },
            pt: ecosystem.cover_photo_url ? 0 : { xs: 2.5, sm: 3 },
          }}
        >
          {/* Identity. With a cover the avatar overlaps the banner's lower edge
              (bottom-aligned); without one it's a compact, vertically-centred
              header. Description / chips / actions / CTA flow below either way. */}
          <Box
            sx={{
              display: 'flex',
              alignItems: ecosystem.cover_photo_url ? 'flex-end' : 'center',
              gap: { xs: 1.5, sm: 2 },
              mt: ecosystem.cover_photo_url ? { xs: -6, sm: -8 } : 0,
              position: 'relative',
            }}
          >
            <SafeAvatar
              src={ecosystem.logo_url ? withImageSize(ecosystem.logo_url, 'medium') : undefined}
              alt={ecosystem.name}
              sx={{
                width: { xs: 84, sm: 104, md: 120 },
                height: { xs: 84, sm: 104, md: 120 },
                bgcolor: ecosystem.logo_url ? 'var(--game-surface-dark)' : 'var(--game-primary)',
                fontSize: { xs: 34, sm: 42, md: 48 },
                border: ecosystem.cover_photo_url
                  ? '3px solid var(--game-surface-dark)'
                  : '2px solid var(--game-border-medium)',
                boxShadow: '0 0 18px var(--game-primary-glow)',
                flexShrink: 0,
              }}
              fallbackText={ecosystem.name}
            />
            <Box sx={{ flex: 1, minWidth: 0, pb: ecosystem.cover_photo_url ? 0.5 : 0 }}>
              {/* Name row with badges */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
                <Typography
                  component="h1"
                  variant="h4"
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    fontWeight: 700,
                    color: 'var(--game-text-primary)',
                    textShadow: '0 0 15px var(--game-primary-glow)',
                  }}
                >
                  {ecosystem.name}
                </Typography>
                {ecosystem.verified && <VerifiedIcon sx={{ color: 'var(--game-primary)', fontSize: 24 }} />}
                {ecosystem.is_platform && (
                  <PlatformIcon sx={{ color: 'var(--game-primary)', fontSize: 24 }} titleAccess="Platform ecosystem" />
                )}
                {ecosystem.featured && !ecosystem.is_platform && (
                  <StarIcon sx={{ color: 'var(--game-warning)', fontSize: 24 }} />
                )}
              </Box>
            </Box>
          </Box>

          {/* Description, guidance, chips, actions — below the identity. */}
          <Box sx={{ mt: { xs: 1.5, sm: 2 } }}>

              {/* Visitor-facing blurb — prefer AI summary when available. */}
              {ecosystemHeroBlurb ? (
              <Typography
                variant="body2"
                sx={{
                  color: 'var(--game-text-secondary)',
                  fontFamily: 'var(--game-font-body)',
                  lineHeight: 1.6,
                  display: '-webkit-box',
                  WebkitLineClamp: 4,
                  WebkitBoxOrient: 'vertical',
                  overflow: 'hidden',
                  mb: 1.5,
                }}
              >
                {ecosystemHeroBlurb}
              </Typography>
              ) : null}

              {/* Guidance statement — high-level tenant positioning. Suppressed
                  on platform ecosystems (admin), where it would just repeat the
                  global platform marquee. Visibility-gated server-side. */}
              {ecosystem.guidance && !ecosystem.is_platform && (
                <Box
                  sx={{
                    mb: 1.5,
                    px: 1.5,
                    py: 1.25,
                    borderLeft: '3px solid color-mix(in srgb, var(--game-primary) 55%, transparent)',
                    borderRadius: 1,
                    bgcolor: 'color-mix(in srgb, var(--game-primary) 6%, transparent)',
                  }}
                >
                  <Typography
                    variant="body2"
                    sx={{
                      color: 'var(--game-text-secondary)',
                      fontFamily: 'var(--game-font-body)',
                      lineHeight: 1.7,
                    }}
                  >
                    {ecosystem.guidance}
                  </Typography>
                </Box>
              )}

              {/* Ecosystem links (entity_links): website, social, support. */}
              {(ecosystem.links?.length ?? 0) > 0 && (
                <Box sx={{ mb: 1.5 }}>
                  <LinkList links={ecosystem.links || []} mode="icons" />
                </Box>
              )}

              {/* Capability chips — moved up from the body "Capabilities"
                  section per the redesign. Tells the visitor what kind of
                  place this is before they read the description fully. */}
              {ecosystem.capabilities && ecosystem.capabilities.length > 0 && (
                <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75, mb: 1.5 }}>
                  {ecosystem.capabilities.slice(0, 5).map((capability) => (
                    <GameChip
                      key={capability}
                      size="small"
                      label={capability.replace(/_/g, ' ')}
                      variant="outlined"
                      sx={{
                        height: 22,
                        borderColor: 'color-mix(in srgb, var(--game-primary) 32%, var(--game-border-medium))',
                        color: 'var(--game-text-secondary)',
                        fontFamily: 'var(--game-font-heading)',
                        fontSize: '0.65rem',
                        letterSpacing: '0.04em',
                        textTransform: 'uppercase',
                      }}
                    />
                  ))}
                </Box>
              )}

              {/* Quick secondary actions — small, non-competing icons.
                  The big visible Chat / Voice CTA lives below in the
                  GamePrimaryAgentCTA card. The interaction-limited GameAlert
                  that used to live here is now folded into the CTA's
                  degraded slot so the action stays clickable. */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, flexWrap: 'wrap', mb: 0.5 }}>
                {ecosystem.website_url && (
                  <GameChip
                    size="small"
                    label="Website"
                    component="a"
                    href={ecosystem.website_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    clickable
                    icon={<OpenInNewIcon sx={{ fontSize: 14 }} />}
                    sx={{
                      height: 22,
                      bgcolor: 'color-mix(in srgb, var(--game-primary) 16%, transparent)',
                      color: 'var(--game-text-primary)',
                      border: '1px solid color-mix(in srgb, var(--game-primary) 24%, var(--game-border-medium))',
                      fontWeight: 700,
                      fontSize: '0.65rem',
                      '& .MuiChip-icon': { color: 'var(--game-primary)' },
                    }}
                    data-agent-id="visit-website"
                    data-agent-action="external-link"
                  />
                )}
                {/* Dashboard quick-link for authenticated members. */}
                {isAuthenticated && canAccessBackend && (
                  <GameButton
                    variant="ghost"
                    size="sm"
                    startIcon={<OpenInNewIcon />}
                    onClick={handleOpenDashboard}
                    agentId="open-dashboard"
                    agentAction="open-dashboard"
                  >
                    Dashboard
                  </GameButton>
                )}
                {/* Join / explore affordance for visitors. Same logic as the
                    pre-redesign actions column. */}
                {!canAccessBackend && participationState?.state !== 'already_member' && (
                  <GameButton
                    variant={canSelfJoin ? 'secondary' : 'ghost'}
                    size="sm"
                    onClick={handleJoinOrRequestAccess}
                    disabled={joining || participationState?.state === 'invite_only' || participationState?.state === 'members_only'}
                    agentId="ecosystem-join"
                    agentAction={canSelfJoin ? 'join' : 'view'}
                  >
                    {heroAccessLabel}
                  </GameButton>
                )}
              </Box>
          </Box>

          {/* Header CTA. Tenant-configured `cta_buttons` (header placement)
              override the default; a `chat` button still routes to the primary
              agent. Default (no config) = the primary-agent chat card: voice as
              the big primary when available, text otherwise, clickable even in
              degraded states so the visitor never loses the affordance. */}
          {(ecosystem.cta_buttons ?? []).some((b) => (b.placement ?? 'header') === 'header') ? (
            <Box sx={{ mt: { xs: 2, sm: 3 } }}>
              <EcosystemCtaButtons
                buttons={ecosystem.cta_buttons!}
                placement="header"
                onChat={(action: EcosystemCtaAction) => {
                  const slug = action.agent_slug || ecosystem.primary_agent?.slug
                  if (slug) {
                    navigateToApexPath(
                      buildPublicAgentChatLaunchPath(
                        slug,
                        action.mode === 'voice' ? { mode: 'voice' } : undefined,
                      ),
                    )
                  }
                }}
                onTab={(t) => handleTabChange(t as PublicEcosystemMainTab)}
              />
            </Box>
          ) : ecosystem.primary_agent ? (
            <Box sx={{ mt: { xs: 2, sm: 3 } }}>
              <EcosystemHeroPrimaryCTA
                ecosystem={ecosystem}
                onTextChat={() =>
                  navigateToApexPath(
                    buildPublicAgentChatLaunchPath(ecosystem.primary_agent!.slug),
                  )
                }
                onVoiceChat={() =>
                  navigateToApexPath(
                    buildPublicAgentChatLaunchPath(ecosystem.primary_agent!.slug, {
                      mode: 'voice',
                    }),
                  )
                }
              />
            </Box>
          ) : null}
        </Box>
      </GameCard>

      <PublicStatusNotices
        ecosystemId={ecosystem.id}
        scope="tenant"
        title={`${ecosystem.name} Notices`}
        subtitle="Workspace-specific updates from agents and operators appear here when something needs attention."
      />

      {/* Tabs under the header */}
      {joinError && (
        <GameAlert severity="error" title="Unable to continue" sx={{ mb: { xs: 2, sm: 3 } }}>
          {joinError}
        </GameAlert>
      )}
      <GameCard
        variant="default"
        size="sm"
        component={motion.div}
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3, delay: 0.2 }}
        sx={{ mb: { xs: 3, sm: 4 }, p: 0 }}
        data-agent-section="tabs"
      >
        {/* Five-tab strip — see PUBLIC_ECOSYSTEM_TAB_KEYS docblock for the
            rationale. The body branches below still check legacy tab names
            ('activity', 'jobs', etc.); `effectiveTab` (above) resolves the
            new tab + work sub-tab back to those legacy names so the body
            JSX is unchanged. */}
        <Box sx={{ overflowX: 'auto', WebkitOverflowScrolling: 'touch', mx: -1, px: 1 }}>
          <GameTabs
            tabs={mainProfileTabs}
            value={effectiveActiveTab}
            onChange={(v) => handleTabChange(v as PublicEcosystemMainTab)}
            size="sm"
            variant="standard"
            agentId="ecosystem-profile-tabs"
          />
        </Box>
      </GameCard>

      <Box sx={{ mt: { xs: 2, sm: 3 } }}>
      {/* AGENTS TAB - Primary interaction point */}
      {effectiveTab === 'agents' && (
        <Box
          component={motion.div}
          initial="hidden"
          animate="visible"
          variants={staggerContainerVariants}
          data-agent-section="agents-tab"
        >
          <Box
            component={motion.div}
            variants={staggerItemVariants}
            sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: 1, alignItems: 'center' }}
          >
            {/* Agent type filters */}
            <GameChip
              label="All"
              size="small"
              onClick={() => setAgentTypeFilter('all')}
              sx={{
                bgcolor: agentTypeFilter === 'all'
                  ? 'color-mix(in srgb, var(--game-primary) 18%, transparent)'
                  : 'color-mix(in srgb, var(--game-surface-light) 18%, transparent)',
                color: agentTypeFilter === 'all' ? 'var(--game-text-primary)' : 'var(--game-text-secondary)',
                borderColor: 'var(--game-border-medium)',
                fontWeight: 600,
                border: '1px solid',
                '&:hover': { bgcolor: 'color-mix(in srgb, var(--game-primary) 12%, transparent)' },
              }}
            />
            <GameChip
              label="Platform"
              size="small"
              onClick={() => setAgentTypeFilter('system')}
              sx={{
                bgcolor: agentTypeFilter === 'system'
                  ? 'color-mix(in srgb, var(--game-primary) 18%, transparent)'
                  : 'color-mix(in srgb, var(--game-surface-light) 18%, transparent)',
                color: agentTypeFilter === 'system' ? 'var(--game-text-primary)' : 'var(--game-text-secondary)',
                borderColor: 'var(--game-border-medium)',
                fontWeight: 600,
                border: '1px solid',
                '&:hover': { bgcolor: 'color-mix(in srgb, var(--game-primary) 12%, transparent)' },
              }}
            />
            <GameChip
              label="Non-system"
              size="small"
              onClick={() => setAgentTypeFilter('non_system')}
              sx={{
                bgcolor: agentTypeFilter === 'non_system'
                  ? 'color-mix(in srgb, var(--game-primary) 18%, transparent)'
                  : 'color-mix(in srgb, var(--game-surface-light) 18%, transparent)',
                color: agentTypeFilter === 'non_system' ? 'var(--game-text-primary)' : 'var(--game-text-secondary)',
                borderColor: 'var(--game-border-medium)',
                fontWeight: 600,
                border: '1px solid',
                '&:hover': { bgcolor: 'color-mix(in srgb, var(--game-primary) 12%, transparent)' },
              }}
            />
            {/* Separator between type filters and availability filter */}
            <Divider orientation="vertical" flexItem sx={{ mx: 0.5, borderColor: 'var(--game-border-subtle)' }} />
            {/* Availability filter - distinct from type filters */}
            <GameChip
              label="Available now"
              size="small"
              variant={agentOnlyChatNow ? 'filled' : 'outlined'}
              onClick={() => setAgentOnlyChatNow((v) => !v)}
              icon={<ChatIcon sx={{ fontSize: 14 }} />}
              sx={{
                bgcolor: agentOnlyChatNow
                  ? 'color-mix(in srgb, var(--game-success) 18%, transparent)'
                  : 'color-mix(in srgb, var(--game-surface-light) 18%, transparent)',
                color: agentOnlyChatNow ? 'var(--game-text-primary)' : 'var(--game-text-secondary)',
                borderColor: 'var(--game-border-medium)',
                fontWeight: 600,
                border: '1px solid',
                '& .MuiChip-icon': { color: agentOnlyChatNow ? 'var(--game-text-primary)' : 'var(--game-success)' },
                '&:hover': { bgcolor: 'color-mix(in srgb, var(--game-success) 12%, transparent)' },
              }}
            />
          </Box>
          <Box component={motion.div} variants={staggerItemVariants} sx={{ mb: 2 }}>
            <GameTextField
              fullWidth
              gameVariant="search"
              placeholder="Search agents..."
              value={agentSearch}
              onChange={(e) => setAgentSearch(e.target.value)}
            />
          </Box>

          {showAgents && filteredAgents.length > 0 ? (
            <Grid
              container
              spacing={{ xs: 2, sm: 3 }}
              component={motion.div}
              variants={staggerContainerVariants}
            >
              {filteredAgents.map((agent) => (
                <Grid
                  item
                  xs={12}
                  sm={6}
                  lg={6}
                  key={agent.id}
                  component={motion.div}
                  variants={staggerItemVariants}
                  data-agent-id={`agent-card-${agent.id}`}
                >
                  <PublicAgentCard
                    agent={agent}
                    ecosystemSlug={ecosystem.slug}
                    ecosystemCanInteract={ecosystem.can_interact}
                    isAuthenticated={isAuthenticated}
                    onChatClick={handleChatWithAgent}
                    showEcosystem={false}
                    surface="ecosystem"
                    layoutMode="grid"
                  />
                </Grid>
              ))}
            </Grid>
          ) : (
            <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
              <Typography variant="body1" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>
                {agentSearch || agentTypeFilter !== 'all' || agentOnlyChatNow
                  ? 'No agents match your filters.'
                  : 'No agents available in this ecosystem yet.'}
              </Typography>
              {(agentSearch || agentTypeFilter !== 'all' || agentOnlyChatNow) && (
                <GameButton
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setAgentSearch('')
                    setAgentTypeFilter('all')
                    setAgentOnlyChatNow(false)
                  }}
                >
                  Clear filters
                </GameButton>
              )}
            </GameCard>
          )}
        </Box>
      )}

      {/* WORK TAB — inner sub-tab strip for jobs / skills / workflows.
          The body content for each sub-tab is rendered by the legacy
          `effectiveTab === 'jobs' | 'skills' | 'workflows'` blocks below;
          `effectiveTab` resolves to the workSubTab value when the active
          outer tab is 'work'. */}
      {effectiveActiveTab === 'work' && (
        <GameCard
          variant="default"
          size="sm"
          sx={{ mb: { xs: 2, sm: 3 }, p: 0 }}
          data-agent-section="work-subtabs"
        >
          <Box sx={{ overflowX: 'auto', WebkitOverflowScrolling: 'touch', mx: -1, px: 1 }}>
            <GameTabs
              tabs={workProfileTabs}
              value={workSubTab}
              onChange={(v) => handleWorkSubTabChange(v as PublicEcosystemWorkSubTab)}
              size="sm"
              variant="standard"
              agentId="ecosystem-work-subtabs"
            />
          </Box>
        </GameCard>
      )}

      {/* JOBS TAB */}
      {effectiveTab === 'jobs' && (
        <Box
          component={motion.div}
          initial="hidden"
          animate="visible"
          variants={staggerContainerVariants}
          data-agent-section="jobs-tab"
        >
          {loadingJobs ? (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
              <CircularProgress sx={{ color: 'var(--game-primary)' }} />
            </Box>
          ) : (jobsResp?.results || []).length > 0 ? (
            <Grid container spacing={{ xs: 2, sm: 3 }} component={motion.div} variants={staggerContainerVariants}>
              {(jobsResp?.results || []).map((job) => (
                <Grid
                  item
                  xs={12}
                  sm={6}
                  key={job.id}
                  component={motion.div}
                  variants={staggerItemVariants}
                  sx={{ display: 'flex' }}
                >
                  <PublicJobCard job={job} variant="catalog" />
                </Grid>
              ))}
            </Grid>
          ) : (
            <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
              <Typography variant="body1" sx={{ color: 'var(--game-text-muted)' }}>
                No job packages installed in this ecosystem yet.
              </Typography>
            </GameCard>
          )}
        </Box>
      )}

      {/* SKILLS TAB */}
      {effectiveTab === 'skills' && (
        <Box
          component={motion.div}
          initial="hidden"
          animate="visible"
          variants={staggerContainerVariants}
          data-agent-section="skills-tab"
        >
          {loadingSkills ? (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
              <CircularProgress sx={{ color: 'var(--game-primary)' }} />
            </Box>
          ) : (skillsResp?.results || []).length > 0 ? (
            <Grid container spacing={{ xs: 2, sm: 3 }} component={motion.div} variants={staggerContainerVariants}>
              {(skillsResp?.results || []).map((skill) => (
                <Grid item xs={12} sm={6} md={4} key={skill.id} component={motion.div} variants={staggerItemVariants}>
                  <PublicSkillCard skill={skill as PublicSkill} />
                </Grid>
              ))}
            </Grid>
          ) : (
            <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
              <Typography variant="body1" sx={{ color: 'var(--game-text-muted)' }}>
                No published skills are listed for this ecosystem yet.
              </Typography>
            </GameCard>
          )}
        </Box>
      )}

      {/* WORKFLOWS TAB */}
      {effectiveTab === 'workflows' && (
        <Box
          component={motion.div}
          initial="hidden"
          animate="visible"
          variants={staggerContainerVariants}
          data-agent-section="workflows-tab"
        >
          {loadingWorkflows ? (
            <Box sx={{ display: 'flex', justifyContent: 'center', py: 4 }}>
              <CircularProgress sx={{ color: 'var(--game-primary)' }} />
            </Box>
          ) : (workflowsResp?.results || []).length > 0 ? (
            <Grid container spacing={{ xs: 2, sm: 3 }} component={motion.div} variants={staggerContainerVariants}>
              {(workflowsResp?.results || []).map((wf) => {
                const cardConfig = getCardConfig({
                  isSystem: wf.is_system,
                  isTemplate: wf.is_template,
                })
                const complexityValue = wf.complexity_rating != null ? Number(wf.complexity_rating) : null
                return (
                  <Grid item xs={12} sm={6} md={4} key={wf.id} component={motion.div} variants={staggerItemVariants}>
                    <GameCard
                      variant="default"
                      size="sm"
                      interactive
                      onClick={() => navigateToApexPath(`/discover/workflows/${encodeURIComponent(wf.slug)}`)}
                      cornerAccents
                      animatedBorder={cardConfig.animatedBorder}
                      glowColor={cardConfig.glowColor}
                      glowIntensity={cardConfig.glowIntensity}
                      animatedBorderSpeed={cardConfig.animatedBorderSpeed}
                      sx={{
                        height: '100%',
                        transition: WORKFLOW_CARD_TOKENS.transitionNormal,
                        '&:hover': {
                          transform: 'translateY(-4px)',
                          boxShadow: `0 0 20px ${cardConfig.hoverGlow}`,
                        },
                      }}
                    >
                      <Box sx={{ p: 2 }}>
                        <Typography
                          variant="subtitle1"
                          sx={{
                            fontFamily: 'var(--game-font-heading)',
                            fontWeight: 700,
                            color: 'var(--game-text-primary)',
                            mb: 0.5,
                          }}
                        >
                          {wf.name}
                        </Typography>
                        {wf.description && (
                          <Typography
                            variant="body2"
                            sx={{
                              color: 'var(--game-text-secondary)',
                              display: '-webkit-box',
                              WebkitLineClamp: 3,
                              WebkitBoxOrient: 'vertical',
                              overflow: 'hidden',
                              mb: 1,
                            }}
                          >
                            {wf.description}
                          </Typography>
                        )}
                        <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.75, alignItems: 'center' }}>
                          {complexityValue != null && !Number.isNaN(complexityValue) && (
                            <GameChip
                              size="small"
                              label={getComplexityLabel(complexityValue)}
                              sx={{
                                bgcolor: getComplexityColor(complexityValue),
                                color: 'var(--game-surface-dark)',
                                fontWeight: 700,
                              }}
                            />
                          )}
                          <GameChip
                            size="small"
                            icon={<PlayArrowIcon sx={{ fontSize: 14 }} />}
                            label={`${wf.execution_count} runs`}
                            variant="outlined"
                            sx={{ borderColor: 'var(--game-border-medium)' }}
                          />
                          <GameChip
                            size="small"
                            icon={<ForkRightIcon sx={{ fontSize: 14 }} />}
                            label={`${wf.fork_count} forks`}
                            variant="outlined"
                            sx={{ borderColor: 'var(--game-border-medium)' }}
                          />
                        </Box>
                      </Box>
                    </GameCard>
                  </Grid>
                )
              })}
            </Grid>
          ) : (
            <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
              <Typography variant="body1" sx={{ color: 'var(--game-text-muted)' }}>
                No workflows are visible for this ecosystem yet.
              </Typography>
            </GameCard>
          )}
        </Box>
      )}

      {/* ORGANIZATION TAB */}
      {effectiveTab === 'organization' && (
        <Box
          component={motion.div}
          initial="hidden"
          animate="visible"
          variants={staggerContainerVariants}
          data-agent-section="organization-tab"
        >
          {/* Organization Subtab Navigation */}
          <GameCard
            variant="default"
            size="sm"
            component={motion.div}
            variants={staggerItemVariants}
            sx={{ mb: { xs: 3, sm: 4 }, p: 0 }}
          >
            <Box sx={{ overflowX: 'auto', WebkitOverflowScrolling: 'touch', mx: -1, px: 1 }}>
              <GameTabs
                tabs={orgProfileTabs}
                value={orgView}
                onChange={(v) =>
                  setOrgView(
                    v as 'roles' | 'teams' | 'membership' | 'coverage' | 'routing' | 'delegations',
                  )
                }
                size="sm"
                variant="standard"
                agentId="ecosystem-org-subtabs"
              />
            </Box>
          </GameCard>

          {/* Organization Subtab Content */}
          {orgView === 'roles' && (
            <EcosystemOrgStructureTab
              ecosystemSlug={ecosystem.slug}
              ecosystemId={ecosystem.id}
              defaultHideVacantRoles
              onAgentClick={(agentSlug) => navigateToApexPath(`/discover/agent/${agentSlug}`)}
            />
          )}
          {orgView === 'teams' && (
            <OrgTeamsTab
              ecosystemSlug={ecosystem.slug}
              ecosystemId={ecosystem.id}
              isAdmin={isAdmin}
            />
          )}
          {orgView === 'membership' && (
            <EcosystemMembershipRolesTab
              ecosystemSlug={ecosystem.slug}
              ecosystemId={ecosystem.id}
              isAdmin={isAdmin}
            />
          )}
          {orgView === 'coverage' && (
            <OrgCoverageTab ecosystemSlug={ecosystem.slug} />
          )}
          {orgView === 'routing' && isAdmin && (
            <OrgRoutingTab ecosystemSlug={ecosystem.slug} />
          )}
          {orgView === 'delegations' && isAdmin && (
            <OrgDelegationsTab ecosystemSlug={ecosystem.slug} />
          )}
        </Box>
      )}

      {/* CONTENT TAB */}
      {effectiveTab === 'content' && (
        <Box
          component={motion.div}
          initial="hidden"
          animate="visible"
          variants={staggerContainerVariants}
          data-agent-section="content-tab"
        >
          {/* Sort tabs (Recent / A–Z / Featured) — same options + behaviour as the
              /discover/content directory. Kept above the category + search filters
              so the chronological control leads. */}
          <Box component={motion.div} variants={staggerItemVariants} sx={{ mb: { xs: 2, sm: 2.5 } }}>
            <GameTabs
              tabs={[SORT_TAB.recent, SORT_TAB.alphabetical, SORT_TAB.featured]}
              value={contentSort}
              onChange={(v) => { setContentSort(v as 'recent' | 'alphabetical' | 'featured'); contentPg.reset() }}
              size="sm"
              variant="standard"
            />
          </Box>

          <Box component={motion.div} variants={staggerItemVariants} sx={{ mb: { xs: 2.5, sm: 3 } }}>
            <GameDateRangeFilter
              presets={DATE_RANGE_PRESETS}
              value={contentDateRange}
              onChange={(token) => { setContentDateRange(token); contentPg.reset() }}
              label="Published"
            />
          </Box>

          <Box component={motion.div} variants={staggerItemVariants} sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: { xs: 2.5, sm: 3 } }}>
            <GameChip
              label="All"
              onClick={() => { setContentCategory(''); contentPg.reset() }}
              sx={{
                bgcolor: !contentCategory ? 'var(--game-primary)' : 'transparent',
                color: !contentCategory ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                fontWeight: 600,
                '&:hover': { bgcolor: !contentCategory ? 'var(--game-primary)' : 'color-mix(in srgb, var(--game-primary) %, transparent)' },
              }}
            />
            {categories.slice(0, 12).map((cat) => (
              <GameChip
                key={cat.slug}
                label={cat.name}
                onClick={() => { setContentCategory(cat.slug); contentPg.reset() }}
                sx={{
                  bgcolor: contentCategory === cat.slug ? 'var(--game-primary)' : 'transparent',
                  color: contentCategory === cat.slug ? 'var(--game-surface-dark)' : 'var(--game-text-secondary)',
                  fontWeight: 600,
                  '&:hover': { bgcolor: contentCategory === cat.slug ? 'var(--game-primary)' : 'color-mix(in srgb, var(--game-primary) %, transparent)' },
                }}
              />
            ))}
          </Box>

          <Box component={motion.div} variants={staggerItemVariants} sx={{ mb: { xs: 2.5, sm: 3 } }}>
            <GameTextField
              fullWidth
              gameVariant="search"
              placeholder="Search content..."
              value={contentSearch}
              onChange={(e) => { setContentSearch(e.target.value); contentPg.reset() }}
            />
          </Box>

          {loadingContent ? (
            // Skeleton grid that matches the eventual layout — keeps the
            // page shape stable across keystrokes (paired with PR #610's
            // debounce + keepPreviousData) instead of collapsing to a
            // centered spinner.
            <Grid container spacing={{ xs: 2, sm: 3 }}>
              {Array.from({ length: 6 }).map((_, i) => (
                <Grid item xs={12} sm={6} md={4} key={`content-skel-${i}`}>
                  <Skeleton variant="rectangular" height={200} sx={{ borderRadius: 'var(--game-radius-md)' }} />
                </Grid>
              ))}
            </Grid>
          ) : (contentListResp?.results || []).length > 0 ? (
            <Grid container spacing={{ xs: 2, sm: 3 }} component={motion.div} variants={staggerContainerVariants}>
              {(contentListResp?.results || []).map((item) => (
                <Grid item xs={12} sm={6} md={4} key={item.id} component={motion.div} variants={staggerItemVariants}>
                  <PublicContentCard
                    item={item}
                    ecosystemSlug={ecosystem.slug}
                    showEcosystem={false}
                  />
                </Grid>
              ))}
            </Grid>
          ) : (
            <GameCard variant="default" size="md" sx={{ p: 4, textAlign: 'center' }}>
              <Typography variant="body1" sx={{ color: 'var(--game-text-muted)', mb: 1 }}>
                {contentSearch || contentCategory || contentDateRange
                  ? 'No content matches your filters.'
                  : 'No public content shared yet.'}
              </Typography>
              {(contentSearch || contentCategory || contentDateRange) && (
                <GameButton
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setContentSearch('')
                    setContentCategory('')
                    setContentDateRange('')
                    contentPg.reset()
                  }}
                >
                  Clear filters
                </GameButton>
              )}
              {!contentSearch && !contentCategory && !contentDateRange && (
                <Typography variant="body2" sx={{ color: 'var(--game-text-muted)', fontStyle: 'italic', mt: 1 }}>
                  Documents, files, and resources will appear here when shared publicly.
                </Typography>
              )}
            </GameCard>
          )}

          {contentTotalPages > 1 && (
            <GamePaginationControls
              page={contentPg.page}
              totalPages={contentTotalPages}
              onPageChange={contentPg.onPageChange}
              size="sm"
              styledPageInfo
              agentId="ecosystem-content-pagination"
              sx={{ mt: { xs: 3, sm: 4 } }}
            />
          )}
        </Box>
      )}

      {/* Posts body removed — its content (recent posts strip + masonry) now
          lives inside EcosystemStreamView's "Latest posts" section. Legacy
          ?tab=posts URLs route to Stream via LEGACY_TAB_MAP. */}

      {/* STREAM TAB — pulse first (live rooms, posts, chats, activity), then
          deeper context (stats, about, team, community). */}
      {effectiveTab === 'stream' && (
        <Box
          component={motion.div}
          initial="hidden"
          animate="visible"
          variants={staggerContainerVariants}
          data-agent-section="stream-tab"
        >
          <EcosystemStreamView
            ecosystem={{ id: ecosystem.id, slug: ecosystem.slug, name: ecosystem.name }}
            isAuthenticated={isAuthenticated}
            onEnterRoom={handleEnterRoom}
            onSignInForRoom={() => {
              const returnUrl = `/discover/ecosystem/${ecosystem.slug}?tab=stream`
              navigateWithIntent(navigate, `/login?returnUrl=${encodeURIComponent(returnUrl)}`)
            }}
          />
          <Box sx={{ mt: { xs: 2, sm: 3 } }}>
            <EcosystemDetails
              ecosystem={ecosystem}
              agents={(ecosystem.agents || []).map(a => ({
                ...a,
                chat_enabled: a.chat_policy !== 'disabled',
              }))}
              isAuthenticated={isAuthenticated}
              onNavigateToTab={(tab) => {
                // Translate legacy tab names through LEGACY_TAB_MAP so child
                // components (EcosystemQuickStats) that still emit the legacy
                // vocabulary land on the new five-tab strip.
                const legacy = LEGACY_TAB_MAP[tab]
                const t = (legacy?.tab ?? tab) as PublicEcosystemMainTab
                if (!visibleTabs.has(t)) return
                setActiveTab(t)
                if (legacy?.sub) setWorkSubTab(legacy.sub)
                setSearchParams((p) => {
                  p.set('tab', t)
                  if (t === 'work' && legacy?.sub) {
                    p.set('sub', legacy.sub)
                  } else {
                    p.delete('sub')
                  }
                  return p
                }, { replace: true })
              }}
              onChatWithAgent={(agentSlug) => navigateToApexPath(`/discover/agent/${encodeURIComponent(agentSlug)}`)}
            />
          </Box>
        </Box>
      )}

      {/* Rooms body removed — its content moves into EcosystemStreamView's
          "Live now" section. Legacy ?tab=rooms URLs route to Stream via
          LEGACY_TAB_MAP. Platform-rooms view (a different tab inside the old
          Rooms body) is reachable via the sidebar's Public Rooms link. */}

      {/* Conversations body removed — its content moves into
          EcosystemStreamView's "Recent conversations" section. Legacy
          ?tab=conversations URLs route to Stream via LEGACY_TAB_MAP. */}

      {/* The legacy Activity tab body is no longer reachable — the new
          Stream tab body above includes ActivityView. Legacy `?tab=activity`
          URLs flow through LEGACY_TAB_MAP to Stream. */}
      </Box>

      {/* Ambient music panel temporarily disabled — re-enable by uncommenting this
          block and the AmbientMusicWidget/AmbientMusicProvider imports near the top.
      <AmbientMusicProvider>
        <AmbientMusicWidget
          scope="ecosystem"
          scopeId={ecosystem.id}
          position="fixed"
          visualizerType="radial"
          colorScheme="neon_green"
          showListenerCount={true}
        />
      </AmbientMusicProvider>
      */}

    </Container>
  );
}

