import React, { useCallback, useEffect, useMemo, useState } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import LoginIcon from '@mui/icons-material/Login'
import LogoutIcon from '@mui/icons-material/Logout'
import {
  Box,
  Container,
  Divider,
  Skeleton,
  Typography
} from '@mui/material'
import { useNavigate, useParams } from 'react-router-dom'
import { getPublicPost } from '../api/social'
import { GameAlert, GameButton, GameCard, motion } from '../components/game'
import { useSession } from '../components/SessionManager'
import { CommentThread, PostCard } from '../components/social'
import { PostWithComments } from '../types/social'
import { usePublicPageSeo } from '../hooks/usePublicPageSeo'
import { generateDiscoverErrorMeta, generateSocialPostMeta } from '../utils/seo'
import { useMarkRouteReady } from '../stores/routeLoadingStore'
import { navigateWithIntent } from '../utils/navigationLoading'
import { useWebMCP } from '../webmcp'
/**
 * PublicSocialPostPage
 *
 * Public view of a single public post + public comments.
 * No authentication required.
 */



const PublicSocialPostPage: React.FC = () => {
  useWebMCP('social-post-detail')
  const { postSlug } = useParams<{ postSlug: string }>();
  const navigate = useNavigate();
  const { isAuthenticated, user, logout } = useSession();

  const [post, setPost] = useState<PostWithComments | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);


  const loadPost = useCallback(async () => {
    if (!postSlug) return;
    setIsLoading(true);
    setError(null);
    try {
      const data = await getPublicPost(postSlug);
      setPost(data);
    } catch (err: any) {
      setError(err?.response?.data?.detail || 'Failed to load post');
    } finally {
      setIsLoading(false);
    }
  }, [postSlug]);

  useEffect(() => {
    loadPost();
  }, [loadPost]);

  // Hold the navigation overlay until primary data is ready (routeLoadingStore).
  useMarkRouteReady(isLoading);

  const pageMeta = useMemo(() => {
    if (post) return generateSocialPostMeta(post)
    if (error) return generateDiscoverErrorMeta({ resourceLabel: 'page', error: { message: error } })
    return null
  }, [post, error])
  usePublicPageSeo(pageMeta)

  // Public view: reactions are disabled; route to login if attempted.
  const handleViewModeReactionClick = (_postId: number) => {
    if (isAuthenticated) {
      navigateWithIntent(navigate, '/my/ecosystems', { state: { returnTo: window.location.pathname } });
      return;
    }
    navigateWithIntent(navigate, '/login', { state: { returnTo: window.location.pathname } });
  };

  return (
    <Container maxWidth="md" sx={{ py: 3 }}>
      <Box
        component={motion.div}
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.3 }}
        sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}
      >
        <GameButton
          variant="ghost"
          startIcon={<BackIcon />}
          onClick={() => navigateWithIntent(navigate, -1)}
          agentId="back-button"
          agentAction="navigate"
        >
          Back
        </GameButton>
        {isAuthenticated ? (
          <Box sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            <GameButton
              variant="primary"
              onClick={() => navigateWithIntent(navigate, '/my/ecosystems', { state: { returnTo: window.location.pathname } })}
              agentId="my-ecosystems"
              agentAction="navigate"
            >
              My ecosystems
            </GameButton>
            <GameButton
              variant="secondary"
              startIcon={<LogoutIcon />}
              onClick={() => logout()}
              agentId="sign-out"
              agentAction="logout"
            >
              Sign out
            </GameButton>
          </Box>
        ) : (
          <GameButton
            variant="primary"
            startIcon={<LoginIcon />}
            onClick={() => navigateWithIntent(navigate, '/login', { state: { returnTo: window.location.pathname } })}
            agentId="sign-in"
            agentAction="login"
          >
            Sign in
          </GameButton>
        )}
      </Box>

      {error && (
        <GameAlert
          severity="error"
          sx={{ mb: 2 }}
          onClose={() => setError(null)}
        >
          {error}
        </GameAlert>
      )}

      {isLoading ? (
        <GameCard variant="default" size="lg" sx={{ p: 2 }} data-agent-section="loading">
          <Skeleton variant="text" height={36} sx={{ bgcolor: 'var(--game-surface-medium)' }} />
          <Skeleton variant="text" height={20} sx={{ bgcolor: 'var(--game-surface-medium)' }} />
          <Skeleton variant="rectangular" height={140} sx={{ mt: 1, borderRadius: 2, bgcolor: 'var(--game-surface-medium)' }} />
        </GameCard>
      ) : post ? (
        <Box component={motion.div} initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.4 }}>
          {/* Page-level h1. PostCard renders the post's own header inline,
              but the page itself still needs exactly one h1 for screen
              readers and document-outline tooling. Titled posts get a
              visible full-size heading; untitled posts get a smaller
              "Post by <author>" so the page lede doesn't feel padded. */}
          <Typography
            component="h1"
            variant={post.title ? 'h4' : 'h6'}
            sx={{
              fontFamily: 'var(--game-font-heading)',
              fontWeight: 700,
              color: 'var(--game-text-primary)',
              textShadow: post.title ? '0 0 12px var(--game-primary-glow)' : undefined,
              mb: 1.5,
            }}
          >
            {post.title?.trim() || `Post by ${post.author?.name || 'unknown'}`}
          </Typography>

          <PostCard
            post={post}
            reactionMode="view"
            onViewModeReactionClick={handleViewModeReactionClick}
            showFullContent
          />

          <Divider sx={{ my: 2, borderColor: 'var(--game-border-subtle)' }} />

          <GameCard variant="default" size="lg" sx={{ p: 2 }} data-agent-section="comments">
            <Typography
              component="h2"
              variant="subtitle2"
              sx={{
                mb: 1.5,
                fontWeight: 700,
                fontFamily: 'var(--game-font-heading)',
                color: 'var(--game-text-primary)',
              }}
            >
              Public comments
            </Typography>
            <CommentThread
              comments={post.comments || []}
            />
          </GameCard>
        </Box>
      ) : (
        <GameCard variant="default" size="lg" sx={{ p: 3 }} data-agent-section="not-found">
          <Typography variant="body1" sx={{ color: 'var(--game-text-muted)' }}>
            Post not found.
          </Typography>
        </GameCard>
      )}
    </Container>
  );
};

export default PublicSocialPostPage;


