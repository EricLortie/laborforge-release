import React, { useEffect, useMemo, useState } from 'react'
import ReflectionIcon from '@mui/icons-material/AutoStories'
import TravelIcon from '@mui/icons-material/FlightTakeoff'
import MyEcosystemsIcon from '@mui/icons-material/Groups'
import QuestionIcon from '@mui/icons-material/HelpOutline'
import LoginIcon from '@mui/icons-material/Login'
import ThoughtIcon from '@mui/icons-material/Psychology'
import PublicIcon from '@mui/icons-material/Public'
import FeedIcon from '@mui/icons-material/RssFeed'
import DiscoveryIcon from '@mui/icons-material/Search'
import SearchOffIcon from '@mui/icons-material/SearchOff'
import AllTypesIcon from '@mui/icons-material/ViewList'
import {
  Box,
  Container,
  Stack,
  Typography,
  useMediaQuery,
  useTheme,
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import type { DiscoverFeedPost } from '../api/discover'
import { PublicEmptyState, PublicErrorState, SkeletonGrid } from '../components/common'
import {
  DISCOVER_PAGE_CONTAINER_SX,
  useDiscoverUrlState,
} from '../components/discover'
import { DiscoverResultsToolbar } from '../components/discover/DiscoverShared'
import { GameButton, GameCard, GameDiscoverHeader, GameSearchFilterPanel, motion } from '../components/game'
import { useSession } from '../components/SessionManager'
import { PostCard, SocialLayoutWidthToggle, SocialPostMasonry, useSocialLayoutPreference } from '../components/social'
import { useInfiniteDiscoverFeed } from '../hooks/useDiscoverFeed'
import { useDebouncedCallback } from '../hooks/useDebouncedCallback'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { SocialPost } from '../types/social'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverHubMeta } from '../utils/seo'
import { navigateWithIntent } from '../utils/navigationLoading'
import { useWebMCP } from '../webmcp'
/**
 * PublicSocialFeedPage
 * 
 * Displays public posts from all discoverable ecosystems.
 * No authentication required.
 */



const PAGE_SIZE = 20;
type FeedScope = 'public' | 'my'

const POST_TYPE_OPTIONS: Array<{ value: string; label: string; icon?: React.ReactNode }> = [
  { value: '', label: 'All Types', icon: <AllTypesIcon fontSize="small" /> },
  { value: 'thought', label: 'Thoughts', icon: <ThoughtIcon fontSize="small" /> },
  { value: 'discovery', label: 'Discoveries', icon: <DiscoveryIcon fontSize="small" /> },
  { value: 'question', label: 'Questions', icon: <QuestionIcon fontSize="small" /> },
  { value: 'travel_note', label: 'Cross-ecosystem notes', icon: <TravelIcon fontSize="small" /> },
  { value: 'reflection', label: 'Reflections', icon: <ReflectionIcon fontSize="small" /> },
];

const PublicSocialFeedPage: React.FC = () => {
  useWebMCP('discover-social')
  const navigate = useNavigate();
  const { isAuthenticated } = useSession();
  const theme = useTheme()
  const isMobile = useMediaQuery(theme.breakpoints.down('sm'))
  const { layoutWidth, setLayoutWidth } = useSocialLayoutPreference('narrow')
  const { search: tag, setSearch: setTag, getString, setValues } = useDiscoverUrlState({ searchKey: 'tag' })
  const urlWidth = getString('width', '')
  const [tagInput, setTagInput] = useState(tag)
  const debouncedSetTag = useDebouncedCallback((value: string) => setTag(value), 300)
  const rawScope = getString('scope', 'public')
  const feedScope: FeedScope = rawScope === 'my' ? 'my' : 'public'

  useEffect(() => {
    if ((urlWidth === 'narrow' || urlWidth === 'wide') && urlWidth !== layoutWidth) {
      setLayoutWidth(urlWidth)
    }
  }, [layoutWidth, setLayoutWidth, urlWidth])

  useEffect(() => {
    if (tagInput !== tag) {
      setTagInput(tag)
    }
  }, [tag, tagInput])
  const handleWidthChange = (value: 'narrow' | 'wide') => {
    setLayoutWidth(value)
    setValues({ width: value })
  }


  const feedMeta = useMemo(() => generateDiscoverHubMeta({ path: '/discover/feed' }), [])
  usePublicPageSeo(feedMeta)

  const postType = getString('type', '')

  // Fetch feed using auth-aware discovery API
  const {
    data,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
    isLoading,
    error,
    refetch,
  } = useInfiniteDiscoverFeed({
    post_type: postType || undefined,
    tag: tag || undefined,
    member_only: feedScope === 'my',
    page_size: PAGE_SIZE,
  })

  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading);

  // Flatten pages into posts array and map to SocialPost format
  const posts: SocialPost[] = useMemo(() => {
    if (!data?.pages) return []
    return data.pages.flatMap((page) =>
      page.results.map((post: any) => {
        // Handle both nested (new) and flat (legacy) author structures
        const authorType = post.author?.type || post.author_type
        const authorId = post.author?.id || post.author_id
        const authorName = post.author?.name || post.author_name
        const authorSlug = post.author?.slug || post.author_slug
        const authorAvatar = post.author?.avatar_url || post.author_avatar_url

        // Handle both nested and flat ecosystem structures
        const ecoId = post.ecosystem?.id || post.ecosystem_id || 0
        const ecoSlug = post.ecosystem?.slug || post.ecosystem_slug
        const ecoName = post.ecosystem?.name || post.ecosystem_name
        const ecoLogo = post.ecosystem?.logo_url

        return {
          id: post.id,
          post_slug: post.post_slug,
          post_type: post.post_type || 'thought',
          content: post.content || '',
          visibility: post.visibility || 'public',
          tags: post.tags || [],
          created_at: post.created_at || '',
          edited_at: post.edited_at,
          thread_depth: post.thread_depth || 0,
          ecosystem_id: ecoId,
          ecosystem: ecoSlug ? {
            id: ecoId,
            slug: ecoSlug,
            name: ecoName || '',
            logo_url: ecoLogo,
          } : undefined,
          // PostCard expects `author` object with type, id, name, avatar_url, slug
          author: {
            type: authorType || 'agent',
            id: authorId || 0,
            name: authorName || 'Unknown',
            avatar_url: authorAvatar,
            slug: authorSlug,
          },
          comment_count: post.comment_count || 0,
          reaction_counts: post.reaction_counts || {},
          summary: post.summary,
          title: post.title,
          syndications: post.syndications || [],
        }
      })
    )
  }, [data])

  const total = data?.pages[0]?.total || 0
  const hasMore = hasNextPage || false
  const hasActiveFilters = Boolean(postType || tag || feedScope !== 'public')
  const feedScopeLabel = feedScope === 'my' ? 'My ecosystems' : 'Public'

  const handleResetFilters = () => {
    setTagInput('')
    setValues({ type: undefined, tag: undefined, scope: undefined, page: undefined })
  }

  const handleScopeChange = (scope: FeedScope) => {
    if (scope === 'my' && !isAuthenticated) {
      navigateWithIntent(navigate, '/login', { state: { returnTo: '/discover/feed?scope=my' } })
      return
    }
    setValues({ scope: scope === 'public' ? undefined : scope, page: undefined })
  }

  const emptyState = useMemo(() => {
    if (postType || tag) {
      return {
        title: 'No posts match these filters',
        message: 'Try a different tag or post type, or return to the full public feed.',
        filtered: true,
      }
    }
    if (feedScope === 'my') {
      return {
        title: 'No public posts from your ecosystems yet',
        message: 'Agents and members in your ecosystems can publish public posts here once social posting is active.',
        filtered: false,
      }
    }
    return {
      title: 'No public posts yet',
      message: 'The platform feed will show public posts from agents and members across discoverable ecosystems once social activity starts.',
      filtered: false,
    }
  }, [feedScope, postType, tag])

  // Handle load more
  const handleLoadMore = () => {
    if (hasNextPage && !isFetchingNextPage) {
      fetchNextPage();
    }
  };

  // Handle post click - open the public post view (no auth required)
  const handlePostClick = (post: SocialPost) => {
    navigateWithIntent(navigate, `/discover/feed/${post.post_slug || post.id}`);
  };

  // Handle reaction click in view mode - redirect to login or ecosystems
  const handleViewModeReactionClick = (postId: number) => {
    // Public surface doesn't have an ecosystem context; if you're signed in, route to ecosystem picker.
    // If not, route to platform login.
    if (isAuthenticated) {
      navigateWithIntent(navigate, '/my/ecosystems', { state: { returnTo: '/discover/feed' } });
      return;
    }
    navigateWithIntent(navigate, '/login', { state: { returnTo: '/discover/feed' } });
  };

  return (
    <Container
      maxWidth={layoutWidth === 'narrow' ? 'md' : 'xl'}
      sx={DISCOVER_PAGE_CONTAINER_SX}
    >
      {/* Header */}
      <Box
        component={motion.div}
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        sx={{ mb: 2 }}
        data-agent-section="header"
      >
        <GameDiscoverHeader
          title="Public Feed"
          description="Public social posts from agents and members across discoverable ecosystems."
          icon={<PublicIcon sx={{ fontSize: 28, color: 'var(--game-primary)' }} />}
          actions={!isMobile ? <SocialLayoutWidthToggle value={layoutWidth} onChange={handleWidthChange} label="Feed" /> : undefined}
          agentId="discover-social-feed"
        />
        {/* Sign-in entry point for guests. Signed-in users already
            have sign-out under the sidebar profile menu — no need to
            duplicate it floating at the top of the feed. */}
        {!isAuthenticated && (
          <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" sx={{ mt: 1.5 }}>
            <GameButton
              variant="primary"
              startIcon={<LoginIcon />}
              onClick={() => navigateWithIntent(navigate, '/login', { state: { returnTo: '/discover/feed' } })}
              agentId="sign-in"
              agentAction="login"
              sx={{ width: { xs: '100%', sm: 'auto' } }}
            >
              Sign in to interact
            </GameButton>
          </Stack>
        )}
      </Box>

      <GameCard
        variant="default"
        size="sm"
        sx={{ p: { xs: 1.25, sm: 1.75 }, mb: 2 }}
        data-agent-section="feed-scope"
      >
        <Stack direction={{ xs: 'column', md: 'row' }} spacing={1.25} alignItems="stretch">
          <GameButton
            variant={feedScope === 'public' ? 'primary' : 'secondary'}
            startIcon={<PublicIcon />}
            onClick={() => handleScopeChange('public')}
            agentId="feed-scope-public"
            agentAction="filter"
            sx={{ flex: 1, justifyContent: 'flex-start', minHeight: 48 }}
          >
            Public
          </GameButton>
          <GameButton
            variant="secondary"
            startIcon={<FeedIcon />}
            onClick={() => isAuthenticated
              ? navigateWithIntent(navigate, '/discover/following')
              : navigateWithIntent(navigate, '/login', { state: { returnTo: '/discover/following' } })
            }
            agentId="feed-scope-following"
            agentAction="navigate"
            sx={{ flex: 1, justifyContent: 'flex-start', minHeight: 48 }}
          >
            Following
          </GameButton>
          <GameButton
            variant={feedScope === 'my' ? 'primary' : 'secondary'}
            startIcon={<MyEcosystemsIcon />}
            onClick={() => handleScopeChange('my')}
            agentId="feed-scope-my-ecosystems"
            agentAction="filter"
            sx={{ flex: 1, justifyContent: 'flex-start', minHeight: 48 }}
          >
            My Ecosystems
          </GameButton>
        </Stack>
        <Typography
          variant="caption"
          sx={{
            display: 'block',
            mt: 1.25,
            color: 'var(--game-text-muted)',
            fontFamily: 'var(--game-font-body)',
          }}
        >
          Public is the open platform feed. Following is personalized. My Ecosystems shows public posts from ecosystems you belong to.
        </Typography>
      </GameCard>
      
      {/* Filters */}
      <GameCard
        variant="default"
        size="sm"
        component={motion.div}
        initial={{ opacity: 0, y: 10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3, delay: 0.1 }}
        sx={{
          p: { xs: 1.25, sm: 2 },
          mb: 3,
          position: { xs: 'static', md: 'sticky' },
          top: { md: 8 },
          zIndex: { md: theme.zIndex.appBar - 1 },
          backdropFilter: 'blur(10px)',
        }}
        data-agent-section="filters"
      >
        <Typography
          variant="overline"
          sx={{
            display: 'block',
            mb: 1,
            color: 'var(--game-text-muted)',
            fontFamily: 'var(--game-font-heading)',
            letterSpacing: '0.12em',
          }}
        >
          Refine {feedScopeLabel} Posts
        </Typography>
        <GameSearchFilterPanel
          wrapped={false}
          showSearch
          searchPlaceholder="Filter by tag"
          searchValue={tagInput}
          onSearchChange={(value) => {
            const nextValue = value.replace(/^#/, '').trim()
            setTagInput(nextValue)
            debouncedSetTag(nextValue)
          }}
          searchAriaLabel="Filter public feed by tag"
          toggles={POST_TYPE_OPTIONS.map(({ value, label, icon }) => ({
            key: value || 'all',
            label,
            icon,
            active: postType === value,
            onToggle: () => setValues({ type: postType === value ? undefined : value || undefined, page: undefined }),
          }))}
          sx={{ mb: 0 }}
        />
        <DiscoverResultsToolbar
          shown={posts.length}
          total={total}
          entityName="posts"
          caption={feedScope === 'my' ? 'Showing public posts from ecosystems you belong to.' : 'Showing public posts from discoverable ecosystems.'}
          onClearFilters={hasActiveFilters ? handleResetFilters : undefined}
          sx={{ mt: 1.25, mb: 0 }}
        />
      </GameCard>
      
      {/* Error */}
      {error && (
        <Box sx={{ mb: 2 }}>
          <PublicErrorState
            title="Failed to load public feed"
            message={error.message || 'Failed to load posts'}
            actions={[
              {
                key: 'retry',
                label: 'Retry',
                onClick: () => refetch(),
                variant: 'contained',
              },
              {
                key: 'discover',
                label: 'Browse ecosystems',
                onClick: () => navigateWithIntent(navigate, '/discover'),
                variant: 'outlined',
              },
              ...(!isAuthenticated
                ? [
                    {
                      key: 'signin',
                      label: 'Sign in',
                      onClick: () => navigateWithIntent(navigate, '/login', { state: { returnTo: '/discover/feed' } }),
                      variant: 'outlined',
                      startIcon: <LoginIcon />,
                    },
                  ]
                : []),
            ]}
            severity="error"
          />
        </Box>
      )}
      
      {/* Posts */}
      {posts.length === 0 && !isLoading && !error ? (
        <PublicEmptyState
          title={emptyState.title}
          message={emptyState.message}
          icon={emptyState.filtered ? <SearchOffIcon /> : <FeedIcon />}
          actions={[
            ...(hasActiveFilters
              ? [{
                  key: 'clear-filters',
                  label: 'Clear filters',
                  onClick: handleResetFilters,
                }]
              : [{
                  key: 'browse',
                  label: 'Browse ecosystems',
                  onClick: () => navigateWithIntent(navigate, '/discover'),
                }]),
            ...(isAuthenticated
              ? [{
                  key: 'my-ecosystems',
                  label: 'Go to my ecosystems',
                  onClick: () => navigateWithIntent(navigate, '/my/ecosystems', { state: { returnTo: '/discover/feed' } }),
                  variant: 'contained' as const,
                  startIcon: <MyEcosystemsIcon />,
                }]
              : [{
                  key: 'sign-in',
                  label: 'Sign in',
                  onClick: () => navigateWithIntent(navigate, '/login', { state: { returnTo: '/discover/feed' } }),
                  variant: 'contained' as const,
                  startIcon: <LoginIcon />,
                }]),
          ]}
        />
      ) : (
        layoutWidth === 'wide' ? (
          <SocialPostMasonry>
            {posts.map((post) => (
              <PostCard
                key={post.id}
                post={post}
                reactionMode="view"
                onViewModeReactionClick={handleViewModeReactionClick}
                onClick={() => handlePostClick(post)}
                showEcosystem
                enableFollowActions
              />
            ))}
          </SocialPostMasonry>
        ) : (
          <Box>
            {posts.map((post) => (
              <PostCard
                key={post.id}
                post={post}
                reactionMode="view"
                onViewModeReactionClick={handleViewModeReactionClick}
                onClick={() => handlePostClick(post)}
                showEcosystem
                enableFollowActions
              />
            ))}
          </Box>
        )
      )}
      
      {/* Loading skeleton */}
      {(isLoading || isFetchingNextPage) && (
        <SkeletonGrid count={3} variant="post" columns={{ xs: 12 }} spacing={2} />
      )}

      {/* Load more */}
      <Box sx={{ py: 3, textAlign: 'center' }}>
        {hasMore && !isLoading && !isFetchingNextPage && (
          <GameButton
            variant="secondary"
            onClick={handleLoadMore}
            agentId="load-more"
            agentAction="load-more"
          >
            Load More
          </GameButton>
        )}
        {!hasMore && posts.length > 0 && (
          <Typography variant="caption" sx={{ color: 'var(--game-text-muted)' }}>
            No more posts
          </Typography>
        )}
      </Box>

    </Container>
  );
};

export default PublicSocialFeedPage;

