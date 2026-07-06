import React, { useMemo } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import CalendarIcon from '@mui/icons-material/CalendarMonth'
import ChatIcon from '@mui/icons-material/Chat'
import WebsiteIcon from '@mui/icons-material/Language'
import LinkIcon from '@mui/icons-material/Link'
import LocationIcon from '@mui/icons-material/LocationOn'
import EcosystemIcon from '@mui/icons-material/Public'
import AgentIcon from '@mui/icons-material/SmartToy'
import VerifiedIcon from '@mui/icons-material/Verified'
import {
  Avatar,
  Box,
  Container,
  Grid,
  Link as MuiLink,
  Skeleton,
  Typography
} from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import {
  getPublicUserProfile,
  type EcosystemMembershipInfo,
  type PrimaryContactAgent,
  type PublicEntityLink,
  type PublicUserProfile
} from '../api'
import { PublicErrorState, SafeAvatar } from '../components/common'
import {
  GameButton,
  GameCard,
  GameChip,
  GamePanel,
  GameTooltip,
  motion,
  staggerContainerVariants,
  staggerItemVariants
} from '../components/game'
import { MembershipBadge } from '../components/discovery/MembershipBadge'
import { EntityLinks } from '../components/public/profile/EntityLinks'
import { useSession } from '../components/SessionManager'
import { FollowButton, FollowSummaryStrip } from '../components/social'
import { buildInternalPath } from '../utils/ecosystemFromHost'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { useWebMCP } from '../webmcp'
import { formatDate } from '../utils/formatters'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverErrorMeta, generateUserProfileMeta } from '../utils/seo'
import { navigateWithIntent } from '../utils/navigationLoading'
/**
 * DiscoverUserProfilePage
 *
 * Public user profile page showing a user's public information,
 * ecosystem memberships, contact agent, and social links.
 */

export function DiscoverUserProfilePage() {
  const { username } = useParams<{ username: string }>()
  const navigate = useNavigate()
  const { isAuthenticated, user } = useSession()
  useWebMCP('discover')

  const { data: profile, isLoading, error } = useQuery({
    queryKey: ['publicProfile', username],
    queryFn: () => getPublicUserProfile(username!).then(res => res.data),
    enabled: !!username,
  })
  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading)

  const pageMeta = useMemo(() => {
    if (profile) return generateUserProfileMeta(profile)
    if (error) return generateDiscoverErrorMeta({ resourceLabel: 'profile', error })
    return null
  }, [profile, error])
  usePublicPageSeo(pageMeta)

  if (isLoading) {
    return (
      <Container maxWidth="xl" sx={{ py: 4 }}>
        <Box sx={{ mb: 2 }}>
          <Skeleton variant="rounded" width={100} height={36} />
        </Box>
        <Skeleton variant="rounded" width="100%" height={200} sx={{ mb: 3 }} />
        <Grid container spacing={3}>
          <Grid item xs={12} md={8}>
            <Skeleton variant="rounded" width="100%" height={300} />
          </Grid>
          <Grid item xs={12} md={4}>
            <Skeleton variant="rounded" width="100%" height={200} sx={{ mb: 2 }} />
            <Skeleton variant="rounded" width="100%" height={150} />
          </Grid>
        </Grid>
      </Container>
    )
  }

  if (error || !profile) {
    return (
      <Container maxWidth="xl" sx={{ py: 4 }}>
        <GameButton
          variant="ghost"
          size="sm"
          startIcon={<BackIcon />}
          onClick={() => navigateWithIntent(navigate, '/discover')}
          sx={{ mb: 2 }}
        >
          Discover
        </GameButton>
        <PublicErrorState
          error={error}
          resourceLabel="profile"
        />
      </Container>
    )
  }

  const publicMemberships = (profile.ecosystem_memberships || []).filter((m: EcosystemMembershipInfo) => m.is_public)
  // Polymorphic dynamic links — prefer the new entity_links shape; fall back
  // to legacy social_links during the migration window. Plain derivation
  // (not a hook) so we don't have to worry about hook ordering vs the
  // early returns above.
  const renderableLinks: PublicEntityLink[] = (() => {
    if ((profile.links?.length ?? 0) > 0) return profile.links
    if (profile.social_links && Object.keys(profile.social_links).length > 0) {
      return Object.entries(profile.social_links).map(([key, url], idx) => ({
        id: -idx - 1,
        url: String(url),
        display_label: key,
        display_order: 100 + idx,
        pinned: idx < 4,
        platform: {
          slug: 'custom',
          display_name: key,
          category: 'custom',
          icon_slug: null,
        },
      }))
    }
    return []
  })()
  const hasSocialLinks = renderableLinks.length > 0
  const hasContactAgent = profile.primary_contact_agent !== null
  const showDesktopLinksPanel = hasSocialLinks && !hasContactAgent
  const isOwnProfile =
    Boolean(isAuthenticated && user?.username) &&
    user!.username.toLowerCase() === profile.username.toLowerCase()

  const handleEditProfile = () => {
    const preferredEcosystemSlug =
      publicMemberships[0]?.ecosystem_slug || (user?.is_superuser ? 'admin' : undefined)

    if (preferredEcosystemSlug) {
      navigate(buildInternalPath('/profile', preferredEcosystemSlug))
      return
    }
    navigate('/my/ecosystems')
  }

  const normalizedWebsiteUrl = (() => {
    const raw = profile.website_url?.trim()
    if (!raw) return null
    if (raw.startsWith('http://') || raw.startsWith('https://')) return raw
    return `https://${raw}`
  })()

  return (
    <Container maxWidth="xl" sx={{ py: 4 }}>
      {/* Top actions */}
      <Box sx={{ mb: 2, display: 'flex', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap' }}>
        <GameButton
          variant="ghost"
          size="sm"
          startIcon={<BackIcon />}
          onClick={() => navigate('/discover')}
          agentId="back"
          agentAction="navigate"
        >
          Discover
        </GameButton>

        <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, flexWrap: 'wrap' }}>
          {!isOwnProfile && (
            <FollowButton
              targetType="user"
              targetId={profile.id}
              size="medium"
              label="Follow"
            />
          )}
          {isOwnProfile && (
            <GameButton
              variant="secondary"
              size="sm"
              onClick={handleEditProfile}
              agentId="edit-profile"
              agentAction="navigate"
            >
              Edit Profile
            </GameButton>
          )}
        </Box>
      </Box>

      {!isOwnProfile && (
        <Box sx={{ mb: 2 }}>
          <FollowSummaryStrip
            targetType="user"
            targetId={profile.id}
            targetLabel={profile.display_name || profile.username}
            showSubscriptions
            subscriptionLabel="Follow settings"
          />
          <Typography variant="caption" sx={{ display: 'block', mt: 0.75, color: 'var(--game-text-muted)' }}>
            Follow for posts and profile activity. Use Follow settings to choose which updates you get.
          </Typography>
        </Box>
      )}

      {/* Hero Panel */}
      <GamePanel
        variant="elevated"
        glowColor="var(--game-primary)"
        agentId="user-hero"
        agentSection="hero"
        sx={{ mb: 3 }}
        noPadding
      >
        <Box sx={{ p: 3 }}>
          <Box sx={{ display: 'flex', alignItems: 'flex-start', gap: 3, flexWrap: { xs: 'wrap', sm: 'nowrap' } }}>
            {/* Avatar */}
            <SafeAvatar
              src={profile.avatar_url}
              alt={profile.display_name || profile.username}
              sx={{
                width: 120,
                height: 120,
                bgcolor: 'var(--game-primary)',
                fontSize: '3rem',
                fontFamily: 'var(--game-font-heading)',
                border: '3px solid rgba(var(--game-primary-rgb), 0.3)',
                flexShrink: 0,
              }}
            >
              {(profile.display_name || profile.username)[0].toUpperCase()}
            </SafeAvatar>

            {/* User Info */}
            <Box sx={{ flex: 1, minWidth: 0 }}>
              {/* Name and verification */}
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 0.5, flexWrap: 'wrap' }}>
                <Typography
                  variant="h4"
                  sx={{
                    fontFamily: 'var(--game-font-heading)',
                    color: 'var(--game-text-primary)',
                    fontWeight: 700,
                  }}
                >
                  {profile.display_name || profile.username}
                </Typography>
                {profile.is_verified && (
                  <GameTooltip title="Verified User">
                    <VerifiedIcon sx={{ color: 'var(--game-accent)', fontSize: 24 }} />
                  </GameTooltip>
                )}
              </Box>

              {/* Username */}
              <Typography
                sx={{
                  color: 'var(--game-text-muted)',
                  fontSize: '1rem',
                  mb: 1.5,
                }}
              >
                @{profile.username}
              </Typography>

              {/* Bio */}
              {profile.bio && (
                <Typography
                  sx={{
                    color: 'var(--game-text-secondary)',
                    mb: 2,
                    fontStyle: 'italic',
                    maxWidth: '600px',
                  }}
                >
                  "{profile.bio}"
                </Typography>
              )}

              {/* Meta info row */}
              <Box sx={{ display: 'flex', gap: 3, flexWrap: 'wrap', mb: 2 }}>
                {profile.location && (
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <LocationIcon sx={{ fontSize: 18, color: 'var(--game-text-muted)' }} />
                    <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                      {profile.location}
                    </Typography>
                  </Box>
                )}
                {normalizedWebsiteUrl && (
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <WebsiteIcon sx={{ fontSize: 18, color: 'var(--game-text-muted)' }} />
                    <MuiLink
                      href={normalizedWebsiteUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      sx={{
                        color: 'var(--game-accent)',
                        textDecoration: 'none',
                        '&:hover': { textDecoration: 'underline' },
                      }}
                    >
                      {normalizedWebsiteUrl.replace(/^https?:\/\//, '').replace(/\/$/, '')}
                    </MuiLink>
                  </Box>
                )}
                {profile.created_at && (
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
                    <CalendarIcon sx={{ fontSize: 18, color: 'var(--game-text-muted)' }} />
                    <Typography variant="body2" sx={{ color: 'var(--game-text-secondary)' }}>
                      Joined {formatDate(profile.created_at)}
                    </Typography>
                  </Box>
                )}
              </Box>

              {/* Stats chips */}
              <Box sx={{ display: 'flex', gap: 1.5, flexWrap: 'wrap' }}>
                <GameChip
                  icon={<EcosystemIcon sx={{ fontSize: 16 }} />}
                  label={`${publicMemberships.length} ecosystem${publicMemberships.length !== 1 ? 's' : ''}`}
                  size="small"
                  sx={{
                    bgcolor: 'rgba(var(--game-primary-rgb), 0.15)',
                    color: 'var(--game-primary)',
                    border: '1px solid rgba(var(--game-primary-rgb), 0.3)',
                    fontWeight: 500,
                  }}
                />
                {hasContactAgent && (
                  <GameChip
                    icon={<AgentIcon sx={{ fontSize: 16 }} />}
                    label="Contact Agent"
                    size="small"
                    sx={{
                      bgcolor: 'rgba(var(--game-accent-rgb), 0.15)',
                      color: 'var(--game-accent)',
                      border: '1px solid rgba(var(--game-accent-rgb), 0.3)',
                      fontWeight: 500,
                    }}
                  />
                )}
              </Box>
            </Box>

            {/* Social Links (desktop quick actions) */}
            {hasSocialLinks && !showDesktopLinksPanel && (
              <Box
                sx={{
                  display: { xs: 'none', md: 'flex' },
                  flexDirection: 'column',
                  gap: 1,
                  alignItems: 'flex-end',
                }}
              >
                <EntityLinks links={renderableLinks} variant="icons" pinnedOnly />
              </Box>
            )}
          </Box>
        </Box>
      </GamePanel>

      {/* Main content grid */}
      <Grid container spacing={3}>
        {/* Left column - Ecosystems */}
        <Grid item xs={12} md={hasContactAgent || showDesktopLinksPanel ? 8 : 12}>
          {/* Ecosystems Panel */}
          {publicMemberships.length > 0 ? (
            <GamePanel
              variant="default"
              icon={<EcosystemIcon />}
              title="Ecosystems"
              subtitle={`Member of ${publicMemberships.length} public ecosystem${publicMemberships.length !== 1 ? 's' : ''}`}
              collapsible
              glowColor="var(--game-accent)"
              agentId="ecosystems"
              agentSection="memberships"
            >
              <Grid
                container
                spacing={2}
                component={motion.div}
                variants={staggerContainerVariants}
                initial="hidden"
                animate="visible"
              >
                {publicMemberships.map((m: EcosystemMembershipInfo) => (
                  <Grid
                    item
                    xs={12}
                    sm={6}
                    lg={4}
                    key={m.ecosystem_id}
                    component={motion.div}
                    variants={staggerItemVariants}
                  >
                    <GameCard
                      variant="default"
                      size="md"
                      interactive
                      sx={{ p: 2, height: '100%' }}
                      onClick={() => navigate(`/discover/ecosystem/${m.ecosystem_slug}`)}
                      agentId={`ecosystem-${m.ecosystem_slug}`}
                      agentAction="navigate"
                    >
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1 }}>
                        <Avatar
                          sx={{
                            width: 36,
                            height: 36,
                            bgcolor: 'rgba(var(--game-accent-rgb), 0.2)',
                            color: 'var(--game-accent)',
                          }}
                        >
                          <EcosystemIcon sx={{ fontSize: 20 }} />
                        </Avatar>
                        <Box sx={{ flex: 1, minWidth: 0 }}>
                          <Typography
                            sx={{
                              fontFamily: 'var(--game-font-heading)',
                              color: 'var(--game-text-primary)',
                              fontWeight: 600,
                              fontSize: '0.95rem',
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                            }}
                          >
                            {m.ecosystem_name}
                          </Typography>
                        </Box>
                      </Box>
                      {/*
                        Render with rich role_info when the API provided it so
                        custom / system roles get their configured badge color
                        and icon. Falls back to the legacy `role` string when
                        role_info is absent (older API payloads, or memberships
                        with no EcosystemMembershipRole attached).
                      */}
                      <MembershipBadge
                        roleInfo={m.role_info ?? undefined}
                        role={m.role_info ? undefined : m.role}
                        size="small"
                        showLabel
                        perspective="third-person"
                      />
                    </GameCard>
                  </Grid>
                ))}
              </Grid>
            </GamePanel>
          ) : (
            <GameCard variant="default" size="lg" sx={{ p: 4, textAlign: 'center' }}>
              <EcosystemIcon sx={{ fontSize: 48, color: 'var(--game-text-muted)', mb: 2 }} />
              <Typography sx={{ color: 'var(--game-text-muted)' }}>
                This user hasn't made any ecosystem memberships public.
              </Typography>
            </GameCard>
          )}
        </Grid>

        {/* Right column - Contact Agent & Social */}
        {(hasContactAgent || hasSocialLinks) && (
          <Grid item xs={12} md={4}>
            {/* Contact Agent Panel */}
            {hasContactAgent && profile.primary_contact_agent && (
              <GamePanel
                variant="bordered"
                icon={<AgentIcon />}
                title="Contact Agent"
                subtitle="Chat with this user's agent"
                glowColor="var(--game-accent)"
                agentId="contact-agent"
                agentSection="contact"
                sx={{ mb: hasSocialLinks ? 3 : 0 }}
              >
                <ContactAgentCard agent={profile.primary_contact_agent} navigate={navigate} />
              </GamePanel>
            )}

            {/* Social Links Panel (mobile/tablet) */}
            {hasSocialLinks && (
              <GamePanel
                variant="default"
                icon={<LinkIcon />}
                title="Links"
                glowColor="var(--game-primary)"
                agentId="social-links"
                agentSection="social"
                sx={{ display: { xs: 'block', md: showDesktopLinksPanel ? 'block' : 'none' } }}
              >
                <EntityLinks links={renderableLinks} variant="cards" />
              </GamePanel>
            )}
          </Grid>
        )}
      </Grid>
    </Container>
  )
}

// Contact Agent Card Component
function ContactAgentCard({
  agent,
  navigate,
}: {
  agent: PrimaryContactAgent
  navigate: (path: string) => void
}) {
  return (
    <Box
      component={motion.div}
      variants={staggerItemVariants}
      initial="hidden"
      animate="visible"
    >
      <GameCard
        variant="elevated"
        size="md"
        sx={{ p: 2 }}
        agentId={`agent-${agent.slug}`}
      >
        <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 2 }}>
          <SafeAvatar
            src={agent.avatar_url}
            alt={agent.name}
            sx={{
              width: 48,
              height: 48,
              bgcolor: 'var(--game-accent)',
              border: '2px solid rgba(var(--game-accent-rgb), 0.3)',
            }}
          >
            <AgentIcon />
          </SafeAvatar>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Typography
              sx={{
                fontFamily: 'var(--game-font-heading)',
                color: 'var(--game-text-primary)',
                fontWeight: 600,
              }}
            >
              {agent.name}
            </Typography>
            <Typography
              variant="caption"
              sx={{
                color: 'var(--game-text-muted)',
                display: 'block',
              }}
            >
              {agent.ecosystem_name}
            </Typography>
          </Box>
        </Box>

        <GameButton
          variant="primary"
          size="sm"
          fullWidth
          startIcon={<ChatIcon />}
          onClick={() => navigate(`/discover/agent/${agent.slug}`)}
          agentId="chat-with-agent"
          agentAction="navigate"
        >
          Start Chat
        </GameButton>
      </GameCard>
    </Box>
  )
}

export default DiscoverUserProfilePage
