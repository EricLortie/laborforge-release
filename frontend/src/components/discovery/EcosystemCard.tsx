import React from 'react'
import ArticleIcon from '@mui/icons-material/Article'
import ChatBubbleOutline from '@mui/icons-material/ChatBubbleOutline'
import Dashboard from '@mui/icons-material/Dashboard'
import ErrorOutline from '@mui/icons-material/ErrorOutline'
import LockOutlined from '@mui/icons-material/LockOutlined'
import PeopleIcon from '@mui/icons-material/People'
import SmartToy from '@mui/icons-material/SmartToy'
import Warning from '@mui/icons-material/Warning'
import {
  Box,
  CardContent,
  Stack,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { buildEcosystemUrl } from '../../utils/ecosystemFromHost'
import { buildSizedImageUrl } from '../../utils/imageSrcSet'
import { assignLocationWithIntent, navigateWithIntent } from '../../utils/navigationLoading'
import { buildPublicAgentChatPath } from '../../utils/publicChatRoutes'
import { primaryAgentChatEligible } from './ecosystemCardChat'
import {
  CARD_MIN_HEIGHTS,
  EntityBadges,
  FeaturedBadge,
  PlatformBadge,
  TAG_CHIP_STYLES,
  VerifiedBadge,
  getAccessLevelColor,
  getCardConfig
} from '../common'
import { ResponsiveImage } from '../common/ResponsiveImage'
import { SafeAvatar } from '../common/SafeAvatar'
import type { ParticipationPolicy, ParticipationState } from '../../api/accessPolicy'
import { GameButton, GameChip, GameEntityAge, GameTooltip } from '../game'
import { FollowButton } from '../social'
import { CanJoinBadge, MembershipBadge, MembershipRole } from './MembershipBadge'
import { DISCOVERY_CARD_TOKENS, ECOSYSTEM_CARD_TOKENS } from './cardThemeTokens'
import {
  DiscoveryCardFooter,
  DiscoveryCardShell,
  DiscoveryInsetPanel,
  DiscoveryMetricsPanel,
  DiscoveryStatusRow,
  ecosystemHealthOperationalLabel,
  ecosystemHealthStatusTone,
  type DiscoveryCardLayoutMode,
} from './shell'
import { CardLink, CardStatsBar, type StatItem } from './shared'
// Direct imports for better tree-shaking (bundle-barrel-imports)

interface PrimaryAgent {
  id: number;
  name: string;
  slug: string;
  avatar_url?: string;
  public_description?: string;
  chat_policy?: string;
  access_level?: string;
  chat_enabled: boolean;
  can_chat?: boolean;
}

interface EcosystemCardProps {
  isMobile?: boolean;
  ecosystem: {
    id: number;
    name: string;
    slug: string;
    description?: string;
    access_level?: string;
    listed?: boolean;
    indexable?: boolean;
    fork_policy?: string;
    rate_limits?: { views_per_hour?: number; chats_per_hour?: number };
    visibility?: string;
    discoverable?: boolean;
    verified: boolean;
    featured: boolean;
    is_platform?: boolean;
    tags: string[];
    categories: string[];
    agent_count?: number;
    conversation_count?: number;
    content_count?: number;
    member_count?: number;
    tool_count?: number;
    workflow_count?: number;
    view_count?: number;
    interaction_count?: number;
    fork_count?: number;
    capabilities?: string[];
    primary_agent?: PrimaryAgent;
    cover_photo_url?: string;
    logo_url?: string;
    website_url?: string;
    can_interact?: boolean;
    can_fork?: boolean;
    can_rate?: boolean;
    rate_limited?: boolean;
    primary_agent_id?: number;
    last_activity?: string;
    created_at?: string;
    discovery_highlights?: string[];
    // Health/degradation status (merged platform + ecosystem on API)
    health_status?: 'healthy' | 'degraded' | 'disabled';
    health_reason?: string | null;
    /** Structured per-scope snapshot (platform / ecosystem) from the API */
    health_detail?: Record<string, unknown> | null;
    is_degraded?: boolean;
    health_sources?: string[];
    interaction_reason?: string | null;
    // Membership context (from discover API)
    viewer_membership?: MembershipRole;
    is_member?: boolean;
    viewer_can_join?: boolean;
    participation_policy?: ParticipationPolicy;
    participation_state?: ParticipationState;
  };
  onClick?: () => void;
  featured?: boolean;
  isAuthenticated?: boolean;
  /** @deprecated Use ecosystem.is_member from discover API instead */
  isMember?: boolean;
  /** Enable premium visual effects (holographic shimmer, pulsing glow, intense styling) */
  premium?: boolean;
  /**
   * `grid`: stable optional panels for discover grids. `comfortable`: hide empty optional panels (e.g. carousels).
   */
  layoutMode?: DiscoveryCardLayoutMode;
}

export function EcosystemCard({
  ecosystem,
  onClick,
  featured = false,
  isAuthenticated = false,
  isMember = false,
  isMobile = false,
  premium = false,
  layoutMode = 'comfortable',
}: EcosystemCardProps) {
  const navigate = useNavigate();

  const handleClick = () => {
    if (onClick) {
      onClick();
    } else {
      navigateWithIntent(navigate, `/discover/ecosystem/${ecosystem.slug}`);
    }
  };

  const primaryAgent = ecosystem.primary_agent;
  const withImageSize = buildSizedImageUrl;

  // Stats for summary line
  const agentCount = ecosystem.agent_count ?? 0;
  const memberCount = ecosystem.member_count ?? 0;
  const contentCount = ecosystem.content_count ?? 0;
  const isActualMember = ecosystem.is_member || isMember
  const participationState = ecosystem.participation_state
  const canSelfJoin = Boolean(participationState?.can_join_directly)
  const joinState = participationState?.state

  // Build stats items for CardStatsBar
  const statsItems: StatItem[] = [
    { icon: <SmartToy sx={{ fontSize: 14 }} />, value: agentCount, label: 'Agents', hideIfZero: true },
    { icon: <PeopleIcon sx={{ fontSize: 14 }} />, value: memberCount, label: 'Members', hideIfZero: true },
    { icon: <ArticleIcon sx={{ fontSize: 14 }} />, value: contentCount, label: 'Documents', hideIfZero: true },
  ];
  if (ecosystem.can_interact) {
    statsItems.push({
      icon: <ChatBubbleOutline sx={{ fontSize: 14 }} />,
      value: 'Chat',
      label: 'Chat available',
      color: 'var(--game-success)',
    });
  }
  // Operating surface = metrics that actually DIFFER between ecosystems.
  // "Tools" is deliberately omitted: the tool surface is platform-wide, so every
  // ecosystem reports ~the same (1.0K) count — a vanity number with no signal on
  // a per-ecosystem card. Workflows and Conversations genuinely vary.
  const operationsStats: StatItem[] = [
    {
      icon: <Dashboard sx={{ fontSize: 14 }} />,
      value: ecosystem.workflow_count ?? 0,
      label: 'Workflows',
      hideIfZero: true,
      color: 'var(--game-secondary)',
    },
    {
      icon: <ChatBubbleOutline sx={{ fontSize: 14 }} />,
      value: ecosystem.conversation_count ?? 0,
      label: 'Conversations',
      hideIfZero: true,
      color: 'var(--game-success)',
    },
  ];

  // When the primary agent is chat-ready, the footer's left button becomes a
  // direct Chat CTA into that agent's conversation (replacing Follow).
  const showPrimaryChat = primaryAgentChatEligible(primaryAgent, ecosystem.can_interact);

  // Categories/tags to display (prefer categories, fall back to tags)
  const displayTags = (ecosystem.categories?.length > 0 ? ecosystem.categories : ecosystem.tags)?.slice(0, 2) || [];
  const healthSources = ecosystem.health_sources ?? []
  const healthNoticeText = ecosystemHealthOperationalLabel(ecosystem.health_status, healthSources)
  const healthNoticeTone = ecosystemHealthStatusTone(ecosystem.health_status)
  const healthStatusTooltip = (() => {
    if (ecosystem.health_status !== 'disabled' && ecosystem.health_status !== 'degraded') {
      return undefined
    }
    const parts: string[] = []
    if (ecosystem.health_reason) {
      parts.push(ecosystem.health_reason)
    }
    parts.push('Agent chat and other AI-backed features may be affected.')
    if (ecosystem.can_interact === false && ecosystem.interaction_reason) {
      parts.push(`For this listing: ${ecosystem.interaction_reason}`)
    }
    return parts.join(' ')
  })()

  // Determine if this ecosystem is non-public (members see it due to membership)
  const isNonPublic = ecosystem.access_level && ecosystem.access_level !== 'public'
  const accessColors = isNonPublic ? getAccessLevelColor(ecosystem.access_level) : null

  // Get card configuration from shared utility
  const cardConfig = getCardConfig({
    featured: ecosystem.featured,
    isSystem: ecosystem.is_platform,
    accessLevel: ecosystem.access_level,
    isMember: isActualMember,
  });

  return (
    <CardLink to={`/discover/ecosystem/${ecosystem.slug}`} ariaLabel={`Explore ${ecosystem.name}`}>
    <DiscoveryCardShell
      variant="default"
      size="sm"
      interactive
      glowIntensity={premium ? 'intense' : cardConfig.glowIntensity}
      animatedBorder={premium || cardConfig.animatedBorder}
      glowColor={cardConfig.glowColor}
      cornerAccents
      holographicShimmer={premium}
      pulsingGlow={premium}
      animatedBorderSpeed={premium ? 1.5 : cardConfig.animatedBorderSpeed}
      onClick={onClick ? handleClick : undefined}
      agentId={`ecosystem-${ecosystem.id}`}
      agentName={ecosystem.name}
      agentContext={{ slug: ecosystem.slug }}
      hoverGlow={cardConfig.hoverGlow}
      isMobile={isMobile}
      sx={{ minHeight: CARD_MIN_HEIGHTS.ecosystem }}
    >
      {/* Access Level Indicator Strip - shows for non-public ecosystems */}
      {isNonPublic && accessColors && (
        <Box
          sx={{
            px: 1.5,
            py: 0.5,
            bgcolor: accessColors.bg,
            borderBottom: `2px solid ${accessColors.border}`,
            display: 'flex',
            alignItems: 'center',
            gap: 0.75,
          }}
        >
          <LockOutlined sx={{ fontSize: 14, color: accessColors.text }} />
          <Typography
            variant="caption"
            sx={{
              color: accessColors.text,
              fontWeight: 600,
              fontSize: '0.7rem',
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
            }}
          >
            {accessColors.label}
          </Typography>
          {(ecosystem.is_member || isMember) && ecosystem.viewer_membership && (
            <Box sx={{ ml: 'auto' }}>
              <MembershipBadge
                role={ecosystem.viewer_membership}
                size="small"
                showTooltip={false}
              />
            </Box>
          )}
        </Box>
      )}

      {/* Hero Image - larger, more prominent */}
      <Box
        sx={{
          height: ecosystem.cover_photo_url ? { xs: 140, sm: 160 } : 0,
          position: 'relative',
          overflow: 'hidden',
        }}
      >
        {ecosystem.cover_photo_url && (
          <>
            <ResponsiveImage
              src={ecosystem.cover_photo_url}
              alt={`${ecosystem.name} cover`}
              defaultSize="medium"
              srcSetSizes={['small', 'medium', 'large']}
              sizes="(max-width: 600px) 100vw, 400px"
              boxProps={{
                sx: {
                  position: 'absolute',
                  inset: 0,
                  width: '100%',
                  height: '100%',
                  objectFit: 'cover',
                },
              }}
              onError={(e: React.SyntheticEvent<HTMLImageElement>) => {
                e.currentTarget.style.display = 'none';
              }}
            />
            {/* Subtle gradient for text legibility */}
            <Box
              sx={{
                position: 'absolute',
                inset: 0,
                background: ECOSYSTEM_CARD_TOKENS.heroGradient,
              }}
            />
            {/* Status badges overlaid on image */}
            <Stack
              direction="row"
              spacing={0.5}
              sx={{
                position: 'absolute',
                top: 8,
                right: 8,
              }}
            >
              {ecosystem.featured && !ecosystem.is_platform && (
                <Box sx={{
                  bgcolor: DISCOVERY_CARD_TOKENS.overlayDarkBg,
                  borderRadius: '50%',
                  p: 0.5,
                  display: 'flex',
                }}>
                  <FeaturedBadge size="small" />
                </Box>
              )}
              {ecosystem.verified && (
                <Box sx={{
                  bgcolor: DISCOVERY_CARD_TOKENS.overlayDarkBg,
                  borderRadius: '50%',
                  p: 0.5,
                  display: 'flex',
                }}>
                  <VerifiedBadge size="small" />
                </Box>
              )}
              {ecosystem.is_platform && (
                <Box sx={{
                  bgcolor: DISCOVERY_CARD_TOKENS.overlayDarkBg,
                  borderRadius: '50%',
                  p: 0.5,
                  display: 'flex',
                }}>
                  <PlatformBadge size="small" />
                </Box>
              )}
              {ecosystem.health_status === 'disabled' && (
                <GameTooltip title={ecosystem.health_reason || 'Ecosystem is temporarily disabled'}>
                  <Box sx={{
                    bgcolor: 'color-mix(in srgb, var(--game-danger) 90%, transparent)',
                    borderRadius: '50%',
                    p: 0.5,
                    display: 'flex',
                  }}>
                    <ErrorOutline sx={{ fontSize: 16, color: 'var(--game-text-primary)' }} />
                  </Box>
                </GameTooltip>
              )}
              {ecosystem.health_status === 'degraded' && (
                <GameTooltip title={ecosystem.health_reason || 'Ecosystem is experiencing issues'}>
                  <Box sx={{
                    bgcolor: 'color-mix(in srgb, var(--game-warning) 90%, transparent)',
                    borderRadius: '50%',
                    p: 0.5,
                    display: 'flex',
                  }}>
                    <Warning sx={{ fontSize: 16, color: 'var(--game-text-primary)' }} />
                  </Box>
                </GameTooltip>
              )}
              {/* Membership badge from discover API */}
              {isActualMember && (
                <MembershipBadge
                  role={ecosystem.viewer_membership || (isMember ? 'member' : null)}
                  size="small"
                  showLabel={false}
                />
              )}
              {canSelfJoin && !isActualMember && (
                <CanJoinBadge size="small" />
              )}
              {joinState === 'invite_only' && !isActualMember && (
                <GameChip label="Invite only" size="small" sx={TAG_CHIP_STYLES.default} />
              )}
              {participationState?.agent_registration_allowed && (
                <GameChip label="Agent join" size="small" sx={TAG_CHIP_STYLES.default} />
              )}
            </Stack>
          </>
        )}
      </Box>

      <DiscoveryStatusRow
        label={healthNoticeText}
        tone={healthNoticeTone}
        tooltip={healthStatusTooltip}
      />

      {/* Main Content */}
      <CardContent sx={{ flexGrow: 1, pt: 2, pb: 1.5, px: 2 }}>
        {/* Title Row with Logo */}
        <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 1.5, mb: 1.5 }}>
          {ecosystem.logo_url && (
            <SafeAvatar
              src={withImageSize(ecosystem.logo_url, 'thumb')}
              alt={ecosystem.name}
              sx={{
                width: 44,
                height: 44,
                border: ECOSYSTEM_CARD_TOKENS.logoBorder,
                flexShrink: 0,
              }}
            >
              {ecosystem.name[0]}
            </SafeAvatar>
          )}
          <Box sx={{ minWidth: 0, flex: 1 }}>
            <Typography
              variant="h6"
              component="h3"
              sx={{
                fontWeight: 700,
                fontSize: '1.1rem',
                lineHeight: 1.2,
                mb: 0.5,
                fontFamily: 'var(--game-font-heading)',
                color: 'var(--game-text-primary)',
              }}
            >
              {ecosystem.name}
            </Typography>
            <GameEntityAge createdAt={ecosystem.created_at} tone="entity" sx={{ mb: 0.5, display: 'flex' }} />
            {/* Summary line with stats */}
            <CardStatsBar items={statsItems} variant="expanded" gap={1.5} />
          </Box>
        </Box>

        {/* Category tags */}
        {displayTags.length > 0 && (
          <Stack direction="row" spacing={0.5} sx={{ mb: 1.5, flexWrap: 'wrap', gap: 0.5 }}>
            {displayTags.map((tag) => (
              <GameChip
                key={tag}
                label={tag}
                size="small"
                sx={TAG_CHIP_STYLES.default}
              />
            ))}
          </Stack>
        )}

        {/* Description - the main content */}
        <Typography
          variant="body2"
          title={ecosystem.description || undefined}
          sx={{
            mb: 1.5,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            display: '-webkit-box',
            WebkitLineClamp: 4,
            WebkitBoxOrient: 'vertical',
            lineHeight: 1.5,
            fontSize: '0.85rem',
            color: 'var(--game-text-secondary)',
          }}
        >
          {ecosystem.description || 'No description available'}
        </Typography>

        <DiscoveryMetricsPanel
          title="Operating surface"
          items={operationsStats}
          layoutMode={layoutMode}
        />

        {primaryAgent && (
          <DiscoveryInsetPanel preset="primaryAgent" data-agent-section="primary-agent">
            <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 2, mb: primaryAgent.chat_enabled ? 1.5 : 0 }}>
              <SafeAvatar
                src={primaryAgent.avatar_url}
                alt={primaryAgent.name}
                sx={{
                  width: 56,
                  height: 56,
                  fontSize: '1.5rem',
                  border: '3px solid var(--game-primary-dim)',
                  boxShadow: '0 0 16px var(--game-primary-glow)',
                  flexShrink: 0,
                }}
              >
                {primaryAgent.name[0]}
              </SafeAvatar>
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography
                  variant="subtitle1"
                  sx={{
                    fontWeight: 700,
                    fontSize: '1rem',
                    fontFamily: 'var(--game-font-heading)',
                    color: 'var(--game-text-primary)',
                    lineHeight: 1.2,
                    mb: 0.5,
                  }}
                >
                  {primaryAgent.name}
                </Typography>
                {primaryAgent.public_description && (
                  <Typography
                    variant="body2"
                    title={primaryAgent.public_description}
                    sx={{
                      fontSize: '0.85rem',
                      color: 'var(--game-text-secondary)',
                      lineHeight: 1.4,
                      display: '-webkit-box',
                      WebkitLineClamp: 4,
                      WebkitBoxOrient: 'vertical',
                      overflow: 'hidden',
                    }}
                  >
                    {primaryAgent.public_description}
                  </Typography>
                )}
              </Box>
            </Box>
            {primaryAgent.chat_enabled && (
              <Box
                sx={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 1,
                  pt: 1.5,
                  borderTop: '1px solid var(--game-border-subtle)',
                }}
              >
                <ChatBubbleOutline
                  sx={{
                    fontSize: 18,
                    color: ecosystem.health_status === 'disabled'
                      ? 'var(--game-text-muted)'
                      : 'var(--game-success)',
                  }}
                />
                <Typography
                  variant="body2"
                  sx={{
                    color: ecosystem.health_status === 'disabled'
                      ? 'var(--game-text-muted)'
                      : 'var(--game-success)',
                    fontWeight: 600,
                    fontSize: '0.85rem',
                  }}
                >
                  {ecosystem.health_status === 'disabled' ? 'Chat temporarily unavailable' : 'Available to chat'}
                </Typography>
              </Box>
            )}
          </DiscoveryInsetPanel>
        )}
      </CardContent>

      <DiscoveryCardFooter data-agent-section="actions">
        {showPrimaryChat && primaryAgent ? (
          // Chat-ready: left button goes straight into the primary agent's chat
          // (replacing Follow), so the highest-value action is one click away.
          <GameButton
            variant="secondary"
            size="md"
            fullWidth
            startIcon={<ChatBubbleOutline />}
            onClick={(e) => {
              e?.preventDefault();
              e?.stopPropagation();
              navigateWithIntent(navigate, buildPublicAgentChatPath(primaryAgent.slug));
            }}
            agentId={`chat-primary-agent-${ecosystem.id}`}
            agentAction="chat"
          >
            Chat
          </GameButton>
        ) : (
          <FollowButton
            targetType="ecosystem"
            targetId={ecosystem.id}
            size="medium"
            label="Follow"
            // Match the uppercase casing of the adjacent GameButton CTA so the
            // footer reads consistently (FOLLOW / EXPLORE) in the game theme.
            sx={{ textTransform: 'uppercase' }}
          />
        )}
        {isAuthenticated ? (
          <GameButton
            variant="primary"
            size="md"
            fullWidth
            startIcon={isActualMember ? <Dashboard /> : <SmartToy />}
            onClick={(e) => {
              e?.preventDefault();
              e?.stopPropagation();
              if (isActualMember) {
                // Use subdomain routing for authenticated member access
                assignLocationWithIntent(buildEcosystemUrl(ecosystem.slug, '/dashboard'));
              } else if (canSelfJoin) {
                navigateWithIntent(navigate, `/discover/ecosystem/${ecosystem.slug}`);
              } else {
                navigateWithIntent(navigate, `/discover/ecosystem/${ecosystem.slug}`);
              }
            }}
            agentId={`open-ecosystem-${ecosystem.id}`}
            agentAction={isActualMember ? 'open' : canSelfJoin ? 'join' : 'explore'}
          >
            {isActualMember ? 'Open' : participationState?.cta_label || 'Explore'}
          </GameButton>
        ) : (
          <GameButton
            variant="primary"
            size="md"
            fullWidth
            startIcon={<SmartToy />}
            onClick={(e) => {
              e?.preventDefault();
              e?.stopPropagation();
              if (canSelfJoin) {
                navigateWithIntent(navigate, `/login?returnUrl=${encodeURIComponent(`/discover/ecosystem/${ecosystem.slug}`)}`);
                return;
              }
              navigateWithIntent(navigate, `/discover/ecosystem/${ecosystem.slug}`);
            }}
            agentId={`explore-ecosystem-${ecosystem.id}`}
            agentAction={canSelfJoin ? 'login' : 'explore'}
          >
            {canSelfJoin ? 'Sign in to join' : 'Explore'}
          </GameButton>
        )}
      </DiscoveryCardFooter>
    </DiscoveryCardShell>
    </CardLink>
  );
}
