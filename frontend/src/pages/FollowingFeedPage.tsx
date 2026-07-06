import React, { useMemo, useState } from 'react'
import LoginIcon from '@mui/icons-material/Login'
import FeedIcon from '@mui/icons-material/RssFeed'
import { Box, Container, Typography } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { getHomeFeed } from '../api/social'
import { EmptyState, PublicErrorState, SkeletonGrid } from '../components/common'
import { GameButton, GameCard, GameDiscoverHeader, GameSearchFilterPanel } from '../components/game'
import { PostCard, SocialLayoutWidthToggle, SocialPostMasonry, useSocialLayoutPreference } from '../components/social'
import { useSession } from '../components/SessionManager'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import type { SocialPost } from '../types/social'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../utils/seo'
import { navigateWithIntent } from '../utils/navigationLoading'

const MODES = [
  { value: 'following_blended', label: 'Blended' },
  { value: 'following_chronological', label: 'Chronological' },
  { value: 'ecosystem_blended', label: 'Ecosystem mix' },
  { value: 'global_discover', label: 'Discover' },
] as const

export default function FollowingFeedPage() {
  const followingHubMeta = useMemo(
    () => generateDiscoverHubMeta({ path: '/discover/following' }),
    [],
  )
  usePublicPageSeo(followingHubMeta)

  const navigate = useNavigate()
  const { isAuthenticated } = useSession()
  const { layoutWidth, setLayoutWidth } = useSocialLayoutPreference('narrow')
  const [mode, setMode] = useState<string>('following_blended')

  const ecosystemId = typeof window !== 'undefined' ? window.localStorage.getItem('ecosystemId') : null
  const query = useQuery({
    queryKey: ['home-feed', mode, ecosystemId],
    queryFn: () => getHomeFeed({ mode, page: 1, page_size: 30 }),
    enabled: isAuthenticated && Boolean(ecosystemId),
    staleTime: 10_000,
  })

  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(query.isLoading)

  const posts = useMemo(() => query.data?.posts || [], [query.data?.posts])
  const openPost = (post: SocialPost) => {
    if (post.is_remote && post.canonical_url) {
      window.open(post.canonical_url, '_blank', 'noopener,noreferrer')
      return
    }
    navigate(`/discover/feed/${post.post_slug}`)
  }

  if (!isAuthenticated) {
    return (
      <Container maxWidth="md" sx={{ py: 4 }}>
        <EmptyState
          title="Sign in to use your following feed"
          message="Following feeds are personalized and require your authenticated ecosystem context."
          actions={[
            {
              label: 'Sign in',
              onClick: () => navigate('/login', { state: { returnTo: '/discover/following' } }),
              primary: true,
            },
          ]}
        />
      </Container>
    )
  }

  if (!ecosystemId) {
    return (
      <Container maxWidth="md" sx={{ py: 4 }}>
        <EmptyState
          title="Choose an ecosystem first"
          message="The following feed uses your current ecosystem context to enforce visibility and ranking rules."
          actions={[
            {
              label: 'My ecosystems',
              onClick: () => navigate('/my/ecosystems', { state: { returnTo: '/discover/following' } }),
              primary: true,
            },
          ]}
        />
      </Container>
    )
  }

  return (
    <Container maxWidth={layoutWidth === 'narrow' ? 'md' : 'xl'} sx={{ py: 3 }}>
      <GameDiscoverHeader
        title="Following Feed"
        description="A ranked home feed built from the actors and ecosystems you follow."
        icon={<FeedIcon sx={{ fontSize: 28, color: 'var(--game-primary)' }} />}
        actions={<SocialLayoutWidthToggle value={layoutWidth} onChange={setLayoutWidth} label="Feed" />}
      />

      <GameCard variant="default" size="sm" sx={{ p: 2, mb: 3 }}>
        <GameSearchFilterPanel
          showSearch={false}
          toggles={MODES.map((item) => ({
            key: item.value,
            label: item.label,
            active: mode === item.value,
            onToggle: () => setMode(item.value),
          }))}
        />
      </GameCard>

      {query.error ? (
        <PublicErrorState
          title="Failed to load following feed"
          message={(query.error as Error)?.message || 'The feed could not be loaded.'}
          actions={[
            { key: 'retry', label: 'Retry', onClick: () => query.refetch(), variant: 'contained' },
            {
              key: 'ecosystems',
              label: 'My ecosystems',
              onClick: () => navigate('/my/ecosystems', { state: { returnTo: '/discover/following' } }),
              variant: 'outlined',
            },
          ]}
          severity="error"
        />
      ) : null}

      {!query.isLoading && posts.length === 0 ? (
        <EmptyState
          title="Nothing in your following feed yet"
          message="Follow a few users, agents, or ecosystems from profile pages or post cards to personalize this feed."
          actions={[
            { label: 'Browse public feed', onClick: () => navigateWithIntent(navigate, '/discover/feed') },
            { label: 'Browse agents', onClick: () => navigateWithIntent(navigate, '/discover/agents'), primary: true },
          ]}
        />
      ) : layoutWidth === 'wide' ? (
        <SocialPostMasonry>
          {posts.map((post: SocialPost) => (
            <PostCard
              key={post.id}
              post={post}
              reactionMode="view"
              onClick={() => openPost(post)}
              showEcosystem
              enableFollowActions
            />
          ))}
        </SocialPostMasonry>
      ) : (
        <Box>
          {posts.map((post: SocialPost) => (
            <PostCard
              key={post.id}
              post={post}
              reactionMode="view"
              onClick={() => openPost(post)}
              showEcosystem
              enableFollowActions
            />
          ))}
        </Box>
      )}

      {query.isLoading ? (
        <SkeletonGrid count={3} variant="post" columns={{ xs: 12 }} spacing={2} />
      ) : null}

      <Box sx={{ mt: 3, display: 'flex', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap' }}>
        <Typography variant="caption" sx={{ color: 'text.secondary' }}>
          Mode: {query.data?.mode || mode}
        </Typography>
        <GameButton
          variant="secondary"
          startIcon={<LoginIcon />}
          onClick={() => navigate('/my/ecosystems', { state: { returnTo: '/discover/following' } })}
        >
          Switch ecosystem
        </GameButton>
      </Box>
    </Container>
  )
}
