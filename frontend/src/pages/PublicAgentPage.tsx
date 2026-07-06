import React, { useEffect, useMemo, useState } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import LockIcon from '@mui/icons-material/Lock'
import OpenInNewIcon from '@mui/icons-material/OpenInNew'
import {
  Box,
  Container,
  Tab,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { AgentContentTab, AgentMemoriesTab, AgentOverview } from '../components/agent-page'
import { PublicErrorState, ScrollableTabs } from '../components/common'
import { AgentAvatar } from '../components/avatar/AgentAvatar'
import { ResponsiveImage } from '../components/common/ResponsiveImage'
import { AgentStreamView } from '../components/discovery/details/AgentStreamView'
import {
  GameAlert,
  GameButton,
  GameCard,
  GameChip,
  GamePrimaryAgentCTA,
  motion
} from '../components/game'
import { useHasVoiceCapability } from '../hooks/useVoiceCapability'
import { buildPublicAgentChatLaunchPath } from '../utils/publicChatRoutes'
import { useSession } from '../components/SessionManager'
import { FollowButton, FollowSummaryStrip } from '../components/social'
import { navigateWithIntent } from '../utils/navigationLoading'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateAgentMeta, generateDiscoverErrorMeta } from '../utils/seo'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { useLoadingStep } from '../hooks/useLoadingStep'
import { useWebMCP } from '../webmcp'
import type { PublicEntityLink } from '../api'

interface PublicAgentDetail {
  id: number;
  slug: string;
  name: string;
  display_name?: string;
  public_description: string;
  avatar_url?: string;
  hero_url?: string | null;
  /** Polymorphic entity_links, joined to link_platforms. Exposed by the API; render TBD. */
  links?: PublicEntityLink[];
  tags: string[];
  view_count?: number;
  chat_count?: number;
  capabilities?: any;
  tools?: any;
  provider?: string;
  model?: string;
  display_config?: {
    show_capabilities?: boolean;
    show_tools?: boolean;
    show_model_details?: boolean;
    show_performance_metrics?: boolean;
  };
  rate_limit_remaining?: number;
  // New access policy fields
  access_level: string;
  listed: boolean;
  featured: boolean;
  chat_policy: string;
  chat_rate_limits?: { per_hour?: number; per_day?: number };
  fork_policy: string;
  embed_policy: string;
  // Legacy field (for backward compatibility)
  chat_enabled: boolean;
  // Computed permissions
  can_chat: boolean;
  can_fork: boolean;
  can_embed?: boolean;
  can_rate: boolean;
  rate_limited?: boolean;
  rate_limit_depleted?: boolean;
  rate_limit_resets_at?: string;
  is_platform_agent?: boolean;
  is_primary_agent?: boolean;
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
  jobs?: any[]
  ecosystem?: {
    id: number;
    slug: string;
    name: string;
    logo_url?: string;
    access_level?: string;
  };
}

/**
 * AgentHeroPrimaryCTA — the agent page's equivalent of
 * `EcosystemHeroPrimaryCTA`. Wraps `GamePrimaryAgentCTA` with the
 * agent-page specific wiring:
 *
 *   - Voice capability is gated on the per-agent + per-ecosystem cascade.
 *   - Both buttons route through `buildPublicAgentChatLaunchPath` so the
 *     CTA opens the actual chat surface (NOT this same profile page).
 *   - Degraded state is folded into the card so the action stays
 *     clickable; the chat surface owns the failure UX after the click.
 *
 * Defined as a local component so the voice-capability hook can fire
 * only when the agent has loaded. Co-located here rather than in
 * `components/discovery/details/` because it's tightly coupled to the
 * PublicAgentPage's data shape; a cross-page primitive can be extracted
 * later if the agent / ecosystem CTAs end up sharing more wiring.
 */
interface AgentHeroPrimaryCTAProps {
  agent: PublicAgentDetail
  navigate: ReturnType<typeof useNavigate>
}

function AgentProfileStatusChips({ agent }: { agent: PublicAgentDetail }): JSX.Element | null {
  const chips = [
    agent.is_platform_agent ? (
      <GameChip
        key="platform"
        label="Platform agent"
        size="small"
        variant="outlined"
        sx={{
          borderColor: 'var(--game-border-medium)',
          color: 'var(--game-text-secondary)',
          bgcolor: 'color-mix(in srgb, var(--game-surface-light) 35%, transparent)',
        }}
      />
    ) : null,
    agent.featured ? (
      <GameChip
        key="featured"
        label="Featured"
        size="small"
        sx={{
          bgcolor: 'color-mix(in srgb, var(--game-primary) 18%, transparent)',
          color: 'var(--game-text-primary)',
          border: '1px solid color-mix(in srgb, var(--game-primary) 26%, var(--game-border-medium))',
          fontWeight: 700,
        }}
      />
    ) : null,
    agent.can_chat ? (
      <GameChip
        key="chat"
        label="Available to chat"
        size="small"
        sx={{
          bgcolor: 'color-mix(in srgb, var(--game-success) 18%, transparent)',
          color: 'var(--game-text-primary)',
          border: '1px solid color-mix(in srgb, var(--game-success) 24%, var(--game-border-medium))',
          fontWeight: 700,
        }}
      />
    ) : null,
    agent.rate_limited ? (
      <GameChip
        key="rate"
        icon={<LockIcon sx={{ fontSize: 14 }} />}
        label="Rate limited"
        size="small"
        sx={{
          bgcolor: 'color-mix(in srgb, var(--game-warning) 18%, transparent)',
          color: 'var(--game-text-primary)',
          border: '1px solid color-mix(in srgb, var(--game-warning) 24%, var(--game-border-medium))',
          fontWeight: 700,
          '& .MuiChip-icon': { color: 'var(--game-warning)' },
        }}
      />
    ) : null,
  ].filter(Boolean)

  if (chips.length === 0) return null

  return (
    <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 1, mb: 1.5 }}>
      {chips}
    </Box>
  )
}

function AgentHeroPrimaryCTA({ agent, navigate }: AgentHeroPrimaryCTAProps): JSX.Element {
  const voiceAvailable = useHasVoiceCapability(agent.id, agent.ecosystem?.id)
  const displayName = agent.display_name || agent.name
  const hasPublicDescription = Boolean((agent.public_description || '').trim())

  // When chat genuinely can't happen (the agent's runtime can_chat is false or
  // chat is operator-disabled) we REMOVE the chat/voice button rather than route
  // the visitor to a chat surface that can't start a session. Rate-limiting is
  // temporary, so those keep the clickable button plus a degraded strip.
  const chatBlocked = !agent.can_chat || agent.chat_policy === 'disabled'
  const rateLimited = Boolean(agent.rate_limited)
  const chatUnavailable = chatBlocked
    ? {
        reason:
          agent.chat_policy === 'disabled'
            ? 'This agent has chat disabled by its operator.'
            : 'Chat is unavailable right now.',
      }
    : undefined
  const degraded =
    !chatBlocked && rateLimited
      ? {
          title: 'Rate limit reached',
          detail:
            agent.rate_limit_remaining !== undefined
              ? `Try again in a few minutes — ${agent.rate_limit_remaining} requests remain in this window.`
              : 'Try again in a few minutes.',
          severity: 'warning' as const,
          collapseKey: `agent-${agent.id}-rate-limited`,
        }
      : undefined

  const goToTextChat = () =>
    navigateWithIntent(navigate, buildPublicAgentChatLaunchPath(agent.slug))
  const goToVoiceChat = () =>
    navigateWithIntent(
      navigate,
      buildPublicAgentChatLaunchPath(agent.slug, { mode: 'voice' }),
    )

  return (
    <Box sx={{ mb: { xs: 2, sm: 3 } }} data-agent-section="hero">
      <AgentProfileStatusChips agent={agent} />
      <GamePrimaryAgentCTA
        agent={{
          name: displayName,
          slug: agent.slug,
          avatarUrl: agent.avatar_url,
          personaQuote: hasPublicDescription ? agent.public_description : undefined,
        }}
        avatar={
          <Box
            sx={{
              width: 96,
              height: 96,
              borderRadius: '50%',
              overflow: 'hidden',
              border: '3px solid var(--game-border-medium)',
              boxShadow: '0 0 20px var(--game-primary-glow)',
            }}
          >
            <AgentAvatar
              agent={{
                id: agent.id,
                slug: agent.slug,
                name: agent.name,
                display_name: agent.display_name,
                avatar_url: agent.avatar_url,
                avatar_config: (agent as any).avatar_config,
              }}
              size={96}
              intent="identity"
              alt={displayName}
            />
          </Box>
        }
        titleComponent="h1"
        voice={voiceAvailable ? { available: true, onStart: goToVoiceChat } : undefined}
        text={{ onStart: goToTextChat }}
        chatUnavailable={chatUnavailable}
        degraded={degraded}
        cardProps={{
          glowIntensity: 'medium',
          agentSection: 'agent-hero-cta',
          sx: { mb: 0 },
        }}
        agentId={`agent-hero-cta-${agent.id}`}
      />
      {!hasPublicDescription ? (
        <GameAlert
          severity="info"
          icon={<LockIcon />}
          title="Limited public profile"
          sx={{
            mt: 1.5,
            background: 'color-mix(in srgb, var(--game-primary) 8%, transparent)',
          }}
        >
          This agent hasn&apos;t shared a public description yet.
        </GameAlert>
      ) : null}
    </Box>
  )
}

export function PublicAgentPage() {
  const { slug } = useParams<{ slug: string }>();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const intent = (searchParams.get('intent') || '').trim();
  const { isAuthenticated } = useSession();

  const { data: agent, isLoading, error } = useQuery<PublicAgentDetail>({
    queryKey: ['public-agent', slug],
    queryFn: async () => {
      const response = await api.get(`/api/public/agents/${slug}`);
      return response.data;
    },
    enabled: !!slug
  });
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading);
  useLoadingStep('recipe-agent', isLoading, { label: 'Agent', order: 100 });

  type AgentTab = 'stream' | 'content' | 'memories' | 'about'

  // Back-compat shim for old `?tab=` deep links. The previous 7-tab strip
  // (overview / content / posts / rooms / conversations / memories / activity)
  // is collapsed to 4: Stream / Content / Memories / About. Old URLs in the
  // wild (DM links, bookmarks, transcript shares) should land somewhere
  // reasonable rather than 404 silently or default to the wrong tab.
  const LEGACY_AGENT_TAB_MAP: Record<string, AgentTab> = {
    // 4 canonical tab keys still map to themselves
    stream: 'stream',
    content: 'content',
    memories: 'memories',
    about: 'about',
    // legacy keys that became Stream (rooms/posts/chats/activity all roll up)
    posts: 'stream',
    rooms: 'stream',
    conversations: 'stream',
    activity: 'stream',
    // overview/details were the previous default — now "About"
    overview: 'about',
    details: 'about',
  }

  const [activeTab, setActiveTab] = useState<AgentTab>('stream')
  const agentSlug = (slug || '').trim()
  const ecosystemSlug = agent?.ecosystem?.slug || ''
  useWebMCP('agent-detail', { ecosystemSlug })

  // Allow deep-linking of sections via ?tab=, with legacy-key remapping.
  useEffect(() => {
    const t = (searchParams.get('tab') || '').trim()
    const remapped = LEGACY_AGENT_TAB_MAP[t]
    if (remapped && remapped !== activeTab) {
      setActiveTab(remapped)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams])

  const handleTabChange = (_: any, v: any) => {
    setActiveTab(v)
    setSearchParams((prev) => {
      const p = new URLSearchParams(prev)
      p.set('tab', String(v))
      return p
    }, { replace: true })
  }

  // Set SEO meta tags
  const pageMeta = useMemo(() => {
    if (agent) return generateAgentMeta(agent)
    if (error) return generateDiscoverErrorMeta({ resourceLabel: 'agent', error })
    return null
  }, [agent, error])
  usePublicPageSeo(pageMeta)

  const agentNotFoundActions = [
    {
      key: 'discover',
      label: 'Back to Discover',
      onClick: () => navigateWithIntent(navigate, '/discover'),
      startIcon: <BackIcon />,
      variant: 'contained' as const,
    },
  ];

  const handleStartChat = (guestVisibility?: 'public' | 'private') => {
    if (!agent) return;

    // Navigate to public chat with this agent
    const params = new URLSearchParams();
    if (guestVisibility) params.set('guest_visibility', guestVisibility);
    const qs = params.toString();
    navigateWithIntent(navigate, `/discover/agents/${agent.slug}${qs ? `?${qs}` : ''}`);
  };

  const handleBackToEcosystem = () => {
    if (agent?.ecosystem) {
      navigateWithIntent(navigate, `/discover/ecosystem/${agent.ecosystem.slug}`);
    } else {
      navigateWithIntent(navigate, '/discover');
    }
  };

  if (isLoading) {
    // Route overlay (LoadingShell) stays up via useMarkRouteReady — no in-page skeleton.
    return null;
  }

  if (error || !agent) {
    return (
      <Container maxWidth="xl" sx={{ py: { xs: 2, sm: 4 }, px: { xs: 1.5, sm: 3 } }}>
        <PublicErrorState
          error={error}
          resourceLabel="agent"
          actions={agentNotFoundActions}
        />
      </Container>
    );
  }

  const displayName = agent.display_name || agent.name;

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
            onClick={handleBackToEcosystem}
            agentId="back-to-ecosystem"
            agentAction="navigate"
            sx={{ flexShrink: 0 }}
          >
            {agent.ecosystem ? agent.ecosystem.name : 'Discover'}
          </GameButton>
          {agent.ecosystem ? (
            <Typography
              variant="body2"
              noWrap
              sx={{
                minWidth: 0,
                color: 'var(--game-text-muted)',
                fontFamily: 'var(--game-font-body)',
              }}
            >
              Agent profile
            </Typography>
          ) : null}
        </Box>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          <FollowButton
            targetType="agent"
            targetId={agent.id}
            size="medium"
            label="Follow"
          />
          {/* Primary chat affordance lives in the hero CTA card below
              (AgentHeroPrimaryCTA). The standalone "Chat" button that
              used to sit here was visually redundant with the big
              voice/text dual-action card and competed for the eye —
              dropped as part of the detail-view redesign. */}
          {agent.ecosystem ? (
            <GameButton
              variant="secondary"
              endIcon={<OpenInNewIcon />}
              onClick={() => navigateWithIntent(navigate, `/discover/ecosystem/${agent.ecosystem!.slug}`)}
              agentId="view-ecosystem"
              agentAction="navigate"
            >
              Ecosystem
            </GameButton>
          ) : null}
        </Box>
      </Box>

      <Box sx={{ mb: 2 }}>
        <FollowSummaryStrip
          targetType="agent"
          targetId={agent.id}
          targetLabel={displayName}
          showSubscriptions
          subscriptionLabel="Follow settings"
        />
        <Typography variant="caption" sx={{ display: 'block', mt: 0.75, color: 'var(--game-text-muted)' }}>
          Follow for posts and activity. Use Follow settings to choose which updates you get.
        </Typography>
      </Box>

      {/* Optional hero banner — mirrors PublicEcosystemPage's
          cover_photo_url banner so agent profiles match the visual
          rhythm of ecosystem profiles when a hero is available.
          Rendered ONLY when hero_url is populated; missing values
          collapse to zero space so we don't leave an empty dark
          rectangle above the avatar+name block. */}
      {agent.hero_url ? (
        <Box
          sx={{
            position: 'relative',
            height: { xs: 140, sm: 180 },
            mb: 2,
            borderRadius: 'var(--game-radius-lg)',
            overflow: 'hidden',
            border: '1px solid var(--game-border-medium)',
          }}
          data-agent-section="hero-banner"
        >
          <ResponsiveImage
            src={agent.hero_url}
            alt={`${displayName} hero`}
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
              // If the file 404s, hide the image but the parent Box's
              // overflow:hidden + 0 children means the area just
              // collapses visually behind the next card.
              e.currentTarget.style.display = 'none'
            }}
          />
          {/* Gradient fade so the bottom blends into the agent card. */}
          <Box
            sx={{
              position: 'absolute',
              inset: 0,
              background:
                'linear-gradient(180deg, transparent 0%, var(--game-surface-dark) 80%, var(--game-surface-dark) 100%)',
              pointerEvents: 'none',
            }}
          />
        </Box>
      ) : null}

      {/* Primary hero + chat CTA — single profile surface (no duplicate identity card). */}
      <AgentHeroPrimaryCTA agent={agent} navigate={navigate} />

      {/* Tabs */}
      <GameCard
        variant="default"
        size="sm"
        component={motion.div}
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3, delay: 0.2 }}
        sx={{ mb: 2, p: 0 }}
        data-agent-section="tabs"
      >
        <ScrollableTabs
          value={activeTab}
          onChange={handleTabChange}
          sx={{ px: 1 }}
        >
          {/* Four-tab strip — see LEGACY_AGENT_TAB_MAP above for the
              docstring on what each tab consolidates. Old URLs that pointed
              at `?tab=posts`, `?tab=rooms`, etc. resolve via the map. */}
          <Tab value="stream" label="Stream" data-agent-id="tab-stream" />
          <Tab value="content" label="Content" data-agent-id="tab-content" />
          <Tab value="memories" label="Memories" data-agent-id="tab-memories" />
          <Tab value="about" label="About" data-agent-id="tab-about" />
        </ScrollableTabs>
      </GameCard>

      <Box sx={{ mt: { xs: 2, sm: 3 } }}>
        {/* Tab content. Stream is the default landing surface: it folds the
            old Posts / Rooms / Conversations / Activity tabs into one
            cohesive "what's this agent doing right now" feed (see
            AgentStreamView). The legacy keys still route here via
            LEGACY_AGENT_TAB_MAP so existing deep links don't break. */}
        {activeTab === 'stream' ? (
          <AgentStreamView
            agent={{ id: agent.id, slug: agent.slug, name: displayName }}
            isAuthenticated={isAuthenticated}
            onEnterRoom={(conversationSlug) =>
              navigateWithIntent(navigate, `/discover/conversation/${conversationSlug}`)
            }
            onSignInForRoom={() => navigateWithIntent(navigate, '/login')}
          />
        ) : activeTab === 'content' ? (
          <AgentContentTab agentSlug={agentSlug} ecosystemSlug={ecosystemSlug} />
        ) : activeTab === 'memories' ? (
          <AgentMemoriesTab agentSlug={agentSlug} />
        ) : (
          <AgentOverview
            agent={agent}
            agentSlug={agentSlug}
            isAuthenticated={isAuthenticated}
            onStartChat={handleStartChat}
          />
        )}
      </Box>
    </Container>
  );
}

