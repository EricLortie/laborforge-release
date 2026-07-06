import React, { useMemo } from 'react'
import ContentIcon from '@mui/icons-material/Article'
import ToolIcon from '@mui/icons-material/Build'
import FocusIcon from '@mui/icons-material/CenterFocusWeak'
import ChatIcon from '@mui/icons-material/Chat'
import ConversationIcon from '@mui/icons-material/Forum'
import CapabilityIcon from '@mui/icons-material/Hub'
import AgentIcon from '@mui/icons-material/SmartToy'
import ViewIcon from '@mui/icons-material/Visibility'
import { Box, Typography } from '@mui/material'
import type { SxProps, Theme } from '@mui/material/styles'
import { useNavigate } from 'react-router-dom'
import { useNotices } from '../../hooks/useNotices'
import { navigateWithIntent } from '../../utils/navigationLoading'
import { agentChatPresence } from '../../utils/presence'
import { CARD_MIN_HEIGHTS, EntityBadges, getCardConfig } from '../common'
import { SafeAvatar } from '../common/SafeAvatar'
import { AgentAvatar } from '../avatar/AgentAvatar'
import { GameAvatarWithStatusDot, GameBadge, GameButton, GameCard, GameEntityAge } from '../game'
import { FollowButton, followGradientContainedButtonSx } from '../social'
import { CardLink, CardStatsBar, type StatItem } from './shared'
import { DISCOVERY_CARD_TOKENS } from './cardThemeTokens'
import { buildDiscoveryGameCardGlossProps, discoveryCatalogTileContainerSx, discoveryCardStickyFooterSx } from './shell'
import {
  composeAgentCard,
  type AgentMetricsStatKey,
  type DiscoveryCardLayoutMode,
  type DiscoveryCardSurface,
} from './composition'

/** How many job titles to show before "+N more" on discovery cards */
const JOB_STACK_PREVIEW_COUNT = 5

/** Shared geometry for Chat / Follow (MUI) + View profile (`GameButton`) in two-button footers. */
const AGENT_CARD_ACTION_ROW_BUTTON_SX: SxProps<Theme> = {
  minHeight: 40,
  height: 40,
  maxHeight: 40,
  boxSizing: 'border-box',
  py: 0,
  fontSize: '0.75rem',
  // Match the uppercase casing of the GameButton "View Profile" CTA so the
  // footer reads consistently (CHAT / FOLLOW alongside VIEW PROFILE).
  textTransform: 'uppercase',
}

interface PublicAgentCardProps {
  agent: {
    id: number;
    slug: string;
    name: string;
    display_name?: string;
    tagline?: string;
    public_description?: string;
    avatar_url?: string;
    /** Hero/banner image rendered above the avatar on premium surfaces. */
    hero_url?: string;
    /** Free-form tag list; the card shows the first few as chips. */
    tags?: string[];
    /**
     * Procedural avatar recipe (visualizer, wireframe, sprite, live2d).
     * Read by `<AgentAvatar>` to pick the boring-avatars palette for the
     * identity tier at card size. Missing this field is what stripped the
     * per-tenant palette story on `/discover/agents` after PR #498 +
     * PR #502 had wired the DB end of it correctly.
     */
    avatar_config?: any;
    conversation_count?: number;
    is_platform_agent?: boolean;
    is_primary_agent?: boolean;
    focus_status?: string;
    access_level?: string;
    listed?: boolean;
    featured?: boolean;
    chat_policy?: string;
    // Server-computed chat readiness (PresenceService). Authoritative — not re-derived.
    chat_status?: 'available' | 'restricted' | 'unavailable';
    chat_status_color?: 'green' | 'yellow' | 'red';
    chat_rate_limits?: { per_hour?: number; per_day?: number };
    fork_policy?: string;
    embed_policy?: string;
    chat_enabled?: boolean;
    can_chat?: boolean;
    can_fork?: boolean;
    can_embed?: boolean;
    rate_limited?: boolean;
    capabilities?: string[];
    tools?: string[];
    tool_count?: number;
    model?: string;
    provider?: string;
    chat_count?: number;
    view_count?: number;
    content_authored_count?: number;
    job_stack?: Array<{
      job_install_id: number;
      stack_order: number;
      job_slug: string;
      job_display_name: string;
      job_version?: string | null;
      scheduled_tasks_enabled_count?: number;
      next_scheduled_run_at?: string | null;
    }>;
    scheduled_tasks_enabled_count?: number;
    next_scheduled_run_at?: string | null;
    ecosystem?: {
      id?: number;
      slug: string;
      name: string;
      logo_url?: string;
      access_level?: string;
    };
    // Health/degradation status
    health_status?: 'healthy' | 'degraded' | 'disabled';
    health_reason?: string | null;
    is_degraded?: boolean;
    is_ecosystem_member?: boolean;
    viewer_ecosystem_membership?: string | null;
    created_at?: string;
  };
  ecosystemSlug: string;
  ecosystemCanInteract?: boolean;
  isAuthenticated?: boolean;
  onChatClick?: (agentSlug: string) => void;
  showEcosystem?: boolean;
  premium?: boolean;
  /** Trim secondary blocks for dense carousels (landing). */
  compact?: boolean;
  /** Discover surface — affects signal vs engagement deduplication. */
  surface?: DiscoveryCardSurface;
  /** Grid = stable optional panels; comfortable = omit empties (@see DISCOVERY_CARD_SHELL). */
  layoutMode?: DiscoveryCardLayoutMode;
}

export function PublicAgentCard({
  agent,
  ecosystemSlug,
  ecosystemCanInteract = false,
  isAuthenticated = false,
  onChatClick,
  showEcosystem = true,
  premium = false,
  compact = false,
  surface = 'discover',
  layoutMode = 'comfortable',
}: PublicAgentCardProps) {
  const navigate = useNavigate();

  // React Query dedupes this across all cards on the page — one network call
  // per surface. When the platform is advertising a site-wide degradation
  // banner every agent gets flagged `rate_limited` as a downstream effect, so
  // the per-card "Throttled" chip becomes redundant noise.
  const { capabilitySummary } = useNotices({ refetchInterval: 60000, ecosystemId: null })
  const platformDegraded = Boolean(capabilitySummary?.degradation?.active)

  const composition = useMemo(
    () =>
      composeAgentCard({
        agent,
        compact,
        surface,
        layoutMode,
        ecosystemCanInteract,
        platformDegraded,
        isAuthenticated,
      }),
    [agent, compact, surface, layoutMode, ecosystemCanInteract, platformDegraded, isAuthenticated]
  )

  const handleViewDetails = () => {
    navigateWithIntent(navigate, `/discover/agent/${agent.slug}`);
  };

  const handleChat = () => {
    if (onChatClick) {
      onChatClick(agent.slug);
    } else {
      // Always navigate to the chat page - it will handle unavailable states
      navigateWithIntent(navigate, `/discover/agents/${agent.slug}`);
    }
  };

  const chatPolicy = agent.chat_policy || (agent.chat_enabled === false ? 'disabled' : 'rate_limited');
  const chatEnabled = chatPolicy !== 'disabled' && agent.chat_enabled !== false;
  const canChatNow = agent.can_chat !== false;
  // Runtime gate: an agent whose model/provider is degraded reports can_chat
  // false even when policy allows chat. Respect it so the card shows Follow
  // instead of a Chat button that would dead-end on the chat page.
  const showChatAction = chatEnabled && ecosystemCanInteract && canChatNow;
  // Chat-availability dot from the backend's authoritative chat_status (never re-derived).
  const chatPresence = agentChatPresence(agent);
  /** Gradient Chat replaces Follow whenever policy + ecosystem allow chat (runtime `can_chat` may still be false). */
  const showChatPrimary = showChatAction;

  const jobCount = agent.job_stack?.length ?? 0;
  const capabilityCount = agent.capabilities?.length ?? 0;
  const toolCount = agent.tool_count ?? agent.tools?.length ?? 0;
  const providerLabel = agent.provider?.trim() || null;
  const modelLabel = agent.model?.trim() || null;
  const topCapabilities = (agent.capabilities || []).filter(Boolean).slice(0, 2);

  const summaryStats: StatItem[] = useMemo(() => [
    {
      icon: <AgentIcon sx={{ fontSize: 14 }} />,
      value: jobCount,
      label: 'Jobs',
      hideIfZero: true,
      color: 'var(--game-warning)',
    },
    {
      icon: <ContentIcon sx={{ fontSize: 14 }} />,
      value: agent.content_authored_count ?? 0,
      label: 'Content',
      hideIfZero: true,
      color: 'var(--game-success)',
    },
    {
      icon: <ConversationIcon sx={{ fontSize: 14 }} />,
      value: agent.chat_count ?? 0,
      label: 'Chats',
      hideIfZero: true,
      color: 'var(--game-primary)',
    },
    {
      icon: <ViewIcon sx={{ fontSize: 14 }} />,
      value: agent.view_count ?? 0,
      label: 'Views',
      hideIfZero: true,
    },
  ], [agent.chat_count, agent.content_authored_count, agent.view_count, jobCount])

  const metaStats: StatItem[] = useMemo(() => {
    const order = composition.metricsStatOrder.filter(
      (k: AgentMetricsStatKey) => k !== 'jobs' || composition.includeJobsInMetricsBar
    )
    const row = (key: AgentMetricsStatKey): StatItem | null => {
      if (key === 'tools') {
        return {
          icon: <ToolIcon sx={{ fontSize: 14 }} />,
          value: toolCount,
          label: 'Tools available',
          hideIfZero: true,
          color: 'var(--game-primary)',
        }
      }
      if (key === 'capabilities') {
        return {
          icon: <CapabilityIcon sx={{ fontSize: 14 }} />,
          value: capabilityCount,
          label: 'Capabilities',
          hideIfZero: true,
          color: 'var(--game-secondary)',
        }
      }
      return {
        icon: <AgentIcon sx={{ fontSize: 14 }} />,
        value: jobCount,
        label: 'Jobs',
        hideIfZero: true,
        color: 'var(--game-warning)',
      }
    }
    return order.map((k) => row(k)).filter(Boolean) as StatItem[]
  }, [
    composition.metricsStatOrder,
    composition.includeJobsInMetricsBar,
    toolCount,
    capabilityCount,
    jobCount,
  ]);

  // Featured uses the same animated border treatment as landing / ecosystem cards (not a text pill).
  const cardConfig = getCardConfig({
    featured: agent.featured,
    isPrimary: agent.is_primary_agent,
    isPlatform: agent.is_platform_agent,
  });

  return (
    <CardLink to={`/discover/agent/${agent.slug}`} ariaLabel={`View ${agent.name}`}>
    <GameCard
      variant="default"
      size="sm"
      interactive
      cornerAccents
      {...buildDiscoveryGameCardGlossProps(cardConfig, { premium })}
      agentId={`agent-${agent.id}`}
      agentName={agent.name}
      agentContext={{ slug: agent.slug, profile: composition.profile }}
      sx={discoveryCatalogTileContainerSx(cardConfig, {
        minHeight: Math.max(CARD_MIN_HEIGHTS.agent, 360),
      })}
    >
      {/* Ecosystem context (only on global views) */}
      {showEcosystem && agent.ecosystem?.name && (
        <Box
          sx={{
            px: 2,
            pt: 1.5,
            pb: 0,
          }}
        >
          <Typography
            variant="caption"
            sx={{
              fontWeight: 600,
              color: 'var(--game-text-muted)',
              fontSize: '0.7rem',
              letterSpacing: '0.05em',
            }}
          >
            {agent.ecosystem.name}
          </Typography>
        </Box>
      )}

      {/* Header with prominent avatar */}
      <Box
        sx={{
          px: 2,
          pt: showEcosystem && agent.ecosystem?.name ? 1 : 2,
          pb: 1.5,
          display: 'flex',
          alignItems: 'flex-start',
          gap: 2,
        }}
      >
        {/* Large, prominent avatar.
            Uses the AgentAvatar dispatcher so every agent gets the right
            identity-tier render — image URL when available, boring-avatars
            marble/bauhaus seeded from the agent slug otherwise. The
            generic AgentIcon fallback is intentionally NOT used here
            anymore; boring-avatars guarantees a deterministic per-agent
            visual at 64px without needing WebGL. */}
        <GameAvatarWithStatusDot
          tone={chatPresence?.tone}
          label={chatPresence?.label}
          show={Boolean(chatPresence)}
          size="md"
        >
        <Box
          sx={{
            width: 64,
            height: 64,
            borderRadius: '50%',
            overflow: 'hidden',
            border: '3px solid',
            borderColor: cardConfig.glowColor,
            boxShadow: cardConfig.animatedBorder
              ? `0 0 16px ${cardConfig.glowColor}60`
              : '0 0 8px var(--game-primary-glow)',
            flexShrink: 0,
          }}
        >
          <AgentAvatar
            agent={{
              id: agent.id,
              slug: agent.slug,
              name: agent.name,
              display_name: agent.display_name,
              avatar_url: agent.avatar_url,
              avatar_config: agent.avatar_config as any,
            }}
            size={64}
            intent="identity"
          />
        </Box>
        </GameAvatarWithStatusDot>

        {/* Name and status */}
        <Box sx={{ flex: 1, minWidth: 0, pt: 0.5 }}>
          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75, mb: 0.5 }}>
            <Typography
              variant="h6"
              sx={{
                fontWeight: 700,
                fontSize: '1.1rem',
                lineHeight: 1.2,
                color: 'var(--game-text-primary)',
                fontFamily: 'var(--game-font-heading)',
              }}
            >
              {agent.name}
            </Typography>
            {/* Entity badges using shared component */}
            <EntityBadges
              featured={Boolean(agent.featured)}
              isPrimary={agent.is_primary_agent}
              isPlatform={agent.is_platform_agent && !agent.is_primary_agent}
              health={agent.health_status}
              showHealth={agent.health_status !== 'healthy'}
              size="small"
            />
          </Box>

          {composition.statusLine ? (
            <Typography
              variant="caption"
              sx={{
                color:
                  composition.statusLine.tone === 'danger'
                    ? 'var(--game-danger)'
                    : composition.statusLine.tone === 'warning'
                      ? 'var(--game-warning)'
                      : 'var(--game-text-muted)',
                fontSize: '0.75rem',
              }}
            >
              {composition.statusLine.text}
            </Typography>
          ) : null}

          <GameEntityAge createdAt={agent.created_at} tone="entity" sx={{ mt: 0.5, display: 'flex' }} />

          <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, mt: 0.75 }}>
            {composition.accessChipLabel && (
              <Typography
                variant="caption"
                sx={{
                  px: 0.75,
                  py: 0.125,
                  borderRadius: 999,
                  border: `1px solid ${DISCOVERY_CARD_TOKENS.panelBorder}`,
                  bgcolor: DISCOVERY_CARD_TOKENS.neutralChipBg,
                  color: 'var(--game-text-muted)',
                  letterSpacing: '0.04em',
                  fontSize: '0.62rem',
                  fontWeight: 600,
                }}
              >
                {composition.accessChipLabel}
              </Typography>
            )}
            {composition.showThrottleChip && (
              <Typography
                variant="caption"
                sx={{
                  px: 0.75,
                  py: 0.125,
                  borderRadius: 999,
                  border: `1px solid ${DISCOVERY_CARD_TOKENS.dangerBorder}`,
                  bgcolor: DISCOVERY_CARD_TOKENS.dangerBg,
                  color: 'var(--game-danger)',
                  textTransform: 'uppercase',
                  letterSpacing: '0.06em',
                  fontSize: '0.62rem',
                }}
              >
                Throttled
              </Typography>
            )}
          </Box>

          {composition.viewerContextLine ? (
            <Typography
              variant="caption"
              sx={{
                display: 'block',
                mt: 0.65,
                color: 'var(--game-success)',
                fontSize: '0.7rem',
                lineHeight: 1.35,
                fontWeight: 600,
                fontFamily: 'var(--game-font-body)',
              }}
            >
              {composition.viewerContextLine}
            </Typography>
          ) : null}

          <CardStatsBar
            items={summaryStats}
            variant="expanded"
            gap={1.15}
            sx={{ mt: 0.75 }}
          />

          {composition.signalLine ? (
            <Typography
              variant="caption"
              sx={{
                display: 'block',
                mt: composition.viewerContextLine ? 0.5 : 0.75,
                color: 'var(--game-primary)',
                fontSize: '0.72rem',
                lineHeight: 1.35,
                fontFamily: 'var(--game-font-body)',
              }}
            >
              {composition.signalLine}
            </Typography>
          ) : null}
        </Box>
      </Box>

      {/* Content */}
      <Box sx={{ flexGrow: 1, px: 2, pb: 1.5 }}>
        <Typography
          variant="body2"
          title={agent.public_description || undefined}
          sx={{
            mb: 1.25,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            display: '-webkit-box',
            WebkitLineClamp: 3,
            WebkitBoxOrient: 'vertical',
            lineHeight: 1.5,
            fontSize: '0.85rem',
            color: 'var(--game-text-secondary)',
            fontFamily: 'var(--game-font-body)',
          }}
        >
          {agent.public_description || 'No description available'}
        </Typography>

        <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1.25 }}>
          {composition.bodySectionOrder.map((section) => {
            if (section === 'metrics') {
              const showMetrics =
                metaStats.some((item) => !item.hideIfZero || item.value) ||
                (!compact && (providerLabel || modelLabel))
              if (!showMetrics && !composition.showMetricsPlaceholder) return null
              if (!showMetrics && composition.showMetricsPlaceholder) {
                return (
                  <Box
                    key="metrics"
                    sx={{
                      p: compact ? 0.75 : 1,
                      borderRadius: 1,
                      bgcolor: DISCOVERY_CARD_TOKENS.panelBg,
                      border: `1px solid ${DISCOVERY_CARD_TOKENS.panelBorder}`,
                      minHeight: 40,
                      display: 'flex',
                      alignItems: 'center',
                    }}
                  >
                    <Typography variant="caption" sx={{ color: 'var(--game-text-muted)', fontSize: '0.68rem' }}>
                      {composition.metricsEmptyLabel ?? 'No activity metrics yet'}
                    </Typography>
                  </Box>
                )
              }
              return (
                <Box
                  key="metrics"
                  sx={{
                    p: compact ? 0.75 : 1,
                    borderRadius: 1,
                    bgcolor: DISCOVERY_CARD_TOKENS.panelBg,
                    border: `1px solid ${DISCOVERY_CARD_TOKENS.panelBorder}`,
                  }}
                >
                  <CardStatsBar items={metaStats} variant="dense" gap={0.75} iconSize={13} />
                  {!compact && (providerLabel || modelLabel) && (
                    <Typography
                      variant="caption"
                      sx={{
                        display: 'block',
                        mt: 0.75,
                        color: 'var(--game-text-muted)',
                        fontSize: '0.68rem',
                        textTransform: 'uppercase',
                        letterSpacing: '0.05em',
                      }}
                    >
                      Runtime: {providerLabel || 'unknown'}
                      {modelLabel ? ` / ${modelLabel}` : ''}
                    </Typography>
                  )}
                </Box>
              )
            }
            if (section === 'capabilities' && composition.showCapabilityStrip) {
              return (
                <Box key="capabilities">
                  <Typography
                    variant="caption"
                    sx={{
                      display: 'block',
                      mb: 0.5,
                      color: 'var(--game-text-muted)',
                      fontSize: '0.65rem',
                      textTransform: 'uppercase',
                      letterSpacing: '0.08em',
                      fontWeight: 700,
                    }}
                  >
                    Core capabilities
                  </Typography>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5 }}>
                    {topCapabilities.map((capability) => (
                      <Typography
                        key={capability}
                        variant="caption"
                        sx={{
                          px: 0.75,
                          py: 0.25,
                          borderRadius: 999,
                          bgcolor: DISCOVERY_CARD_TOKENS.secondaryBg,
                          border: `1px solid ${DISCOVERY_CARD_TOKENS.secondaryBorder}`,
                          color: 'var(--game-secondary)',
                          fontSize: '0.68rem',
                          lineHeight: 1.4,
                        }}
                      >
                        {capability.replace(/_/g, ' ')}
                      </Typography>
                    ))}
                  </Box>
                </Box>
              )
            }
            if (section === 'focus' && !compact && agent.focus_status) {
              return (
                <Box
                  key="focus"
                  sx={{
                    p: 1,
                    borderRadius: 1,
                    bgcolor: DISCOVERY_CARD_TOKENS.infoBg,
                    border: `1px solid ${DISCOVERY_CARD_TOKENS.panelBorder}`,
                    display: 'flex',
                    alignItems: 'flex-start',
                    gap: 0.75,
                  }}
                >
                  <FocusIcon
                    sx={{ fontSize: 14, color: 'var(--game-primary)', mt: 0.125, flexShrink: 0 }}
                  />
                  <Box>
                    <Typography
                      variant="caption"
                      sx={{
                        display: 'block',
                        color: 'var(--game-text-muted)',
                        fontSize: '0.6rem',
                        fontWeight: 600,
                        textTransform: 'uppercase',
                        letterSpacing: '0.08em',
                        mb: 0.125,
                      }}
                    >
                      Current focus
                    </Typography>
                    <Typography
                      variant="caption"
                      sx={{
                        color: 'var(--game-text-primary)',
                        fontStyle: 'italic',
                        lineHeight: 1.3,
                        fontSize: '0.75rem',
                      }}
                    >
                      {agent.focus_status}
                    </Typography>
                  </Box>
                </Box>
              )
            }
            if (section === 'jobs' && agent.job_stack && agent.job_stack.length > 0) {
              return (
                <Box key="jobs">
                  <Typography
                    variant="caption"
                    sx={{
                      display: 'block',
                      mb: 0.5,
                      color: 'var(--game-text-muted)',
                      fontSize: '0.65rem',
                      textTransform: 'uppercase',
                      letterSpacing: '0.08em',
                      fontWeight: 700,
                    }}
                  >
                    Jobs
                  </Typography>
                  <Box sx={{ display: 'flex', flexWrap: 'wrap', gap: 0.5, alignItems: 'center' }}>
                    {agent.job_stack.slice(0, JOB_STACK_PREVIEW_COUNT).map((job) => (
                      <GameBadge
                        key={job.job_install_id}
                        size="xs"
                        variant="outlined"
                        severity="warning"
                        textCasing="none"
                      >
                        {job.job_display_name}
                      </GameBadge>
                    ))}
                    {agent.job_stack.length > JOB_STACK_PREVIEW_COUNT && (
                      <GameBadge size="xs" variant="soft" severity="neutral" textCasing="none">
                        +{agent.job_stack.length - JOB_STACK_PREVIEW_COUNT} more
                      </GameBadge>
                    )}
                  </Box>
                </Box>
              )
            }
            return null
          })}
        </Box>
      </Box>

      {composition.showEngagementFooter && (
        <Box
          sx={{
            px: 2,
            py: 1,
            borderTop: DISCOVERY_CARD_TOKENS.actionTopBorder,
            bgcolor: 'var(--game-surface-medium)',
          }}
        >
          <CardStatsBar
            items={[
              {
                icon: <ContentIcon sx={{ fontSize: 14 }} />,
                value: agent.content_authored_count ?? 0,
                label: 'Content',
                hideIfZero: true,
                color: 'var(--game-success)',
              },
              {
                icon: <ConversationIcon sx={{ fontSize: 14 }} />,
                value: agent.chat_count ?? 0,
                label: 'Chats',
                hideIfZero: true,
                color: 'var(--game-primary)',
              },
              {
                icon: <ViewIcon sx={{ fontSize: 14 }} />,
                value: agent.view_count ?? 0,
                label: 'Views',
                hideIfZero: true,
              },
            ]}
            variant="dense"
            gap={1}
          />
        </Box>
      )}

      {/* Primary social action: Chat (same chrome as Follow) when chat works; else Follow. Always offer View Profile. */}
      <Box
        sx={{
          px: 2,
          py: 1.5,
          borderTop: DISCOVERY_CARD_TOKENS.actionTopBorder,
          display: 'flex',
          gap: 1,
          alignItems: 'stretch',
          '& > *': { flex: 1, minWidth: 0 },
          ...discoveryCardStickyFooterSx,
        }}
      >
        {showChatPrimary ? (
          <GameButton
            variant="primary"
            size="sm"
            fullWidth
            startIcon={<ChatIcon sx={{ fontSize: 18 }} />}
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              handleChat();
            }}
            data-agent-id={`chat-agent-${agent.id}`}
            data-agent-action="chat"
            sx={{ ...followGradientContainedButtonSx, ...AGENT_CARD_ACTION_ROW_BUTTON_SX }}
          >
            Chat
          </GameButton>
        ) : (
          <FollowButton
            targetType="agent"
            targetId={agent.id}
            size="small"
            label="Follow"
            fullWidth
            sx={AGENT_CARD_ACTION_ROW_BUTTON_SX}
          />
        )}
        <GameButton
          variant="secondary"
          size="md"
          fullWidth
          startIcon={<AgentIcon sx={{ fontSize: 18 }} />}
          onClick={(e) => {
            e?.stopPropagation();
            handleViewDetails();
          }}
          agentId={`view-agent-${agent.id}`}
          agentAction="view"
          sx={{
            boxSizing: 'border-box',
            height: 40,
            minHeight: 40,
            maxHeight: 40,
            fontSize: '0.7rem',
            padding: '0 10px',
            letterSpacing: '0.06em',
            lineHeight: 1.1,
          }}
        >
          View Profile
        </GameButton>
      </Box>
    </GameCard>
    </CardLink>
  );
}
