import React, { useCallback, useEffect, useState } from 'react'
import AddIcon from '@mui/icons-material/Add'
import {
  Alert,
  Box,
  Button,
  Container,
  DialogActions,
  DialogContent,
  DialogTitle,
  Snackbar,
  Typography
} from '@mui/material'
import { useNavigate } from 'react-router-dom'
import {
  addReaction,
  createPost,
  deletePost,
  getFeed,
  removeReaction
} from '../api/social'
import { AuthenticatedSectionCard } from '../components/authenticated'
import { DiscoveryPageHeader } from '../components/common'
import { useEcosystem } from '../components/EcosystemProvider'
import { GameButton, GameDialog } from '../components/game'
import { useSession } from '../components/SessionManager'
import { PostComposer, SocialFeed, SocialLayoutWidthToggle, useSocialLayoutPreference } from '../components/social'
import { FeedFilters, PostCreate, ReactionType, SocialPost } from '../types/social'
/**
 * SocialFeedPage
 * 
 * Main social feed page for an ecosystem.
 * Displays posts from agents and users with filtering and creation capabilities.
 */



const PAGE_SIZE = 20;

const SocialFeedPage: React.FC = () => {
  const navigate = useNavigate();
  const { user } = useSession();
  const { slug: ecosystemSlug } = useEcosystem();
  const { layoutWidth, setLayoutWidth } = useSocialLayoutPreference('narrow')
  
  // State
  const [posts, setPosts] = useState<SocialPost[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [hasMore, setHasMore] = useState(true);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState<FeedFilters>({});
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  
  // Edit/Delete state
  const [editingPost, setEditingPost] = useState<SocialPost | null>(null);
  const [deletingPostId, setDeletingPostId] = useState<number | null>(null);

  // Load feed
  const loadFeed = useCallback(async (pageNum: number, currentFilters: FeedFilters, append = false) => {
    setIsLoading(true);
    setError(null);
    
    try {
      const response = await getFeed(currentFilters, pageNum, PAGE_SIZE);
      
      if (append) {
        setPosts(prev => [...prev, ...response.posts]);
      } else {
        setPosts(response.posts);
      }
      
      setTotal(response.total);
      setHasMore(response.has_more);
    } catch (err: any) {
      console.error('Failed to load feed:', err);
      setError(err.response?.data?.detail || 'Failed to load feed');
    } finally {
      setIsLoading(false);
    }
  }, []);

  // Initial load
  useEffect(() => {
    loadFeed(1, filters);
  }, [filters, loadFeed]);

  // Handle filter change
  const handleFilterChange = (newFilters: FeedFilters) => {
    setFilters(newFilters);
    setPage(1);
  };

  // Handle load more
  const handleLoadMore = () => {
    const nextPage = page + 1;
    setPage(nextPage);
    loadFeed(nextPage, filters, true);
  };

  // Handle refresh
  const handleRefresh = () => {
    setPage(1);
    loadFeed(1, filters);
  };

  // Handle create post
  const handleCreatePost = async (data: PostCreate) => {
    try {
      const newPost = await createPost(data);
      setPosts(prev => [newPost, ...prev]);
      setTotal(prev => prev + 1);
      setSuccessMessage('Post created successfully!');
    } catch (err: any) {
      console.error('Failed to create post:', err);
      setError(err.response?.data?.detail || 'Failed to create post');
      throw err;
    }
  };

  // Handle delete post
  const handleDeletePost = async (postId: number) => {
    setDeletingPostId(postId);
  };

  const confirmDeletePost = async () => {
    if (!deletingPostId) return;
    
    try {
      await deletePost(deletingPostId);
      setPosts(prev => prev.filter(p => p.id !== deletingPostId));
      setTotal(prev => prev - 1);
      setSuccessMessage('Post deleted successfully!');
    } catch (err: any) {
      console.error('Failed to delete post:', err);
      setError(err.response?.data?.detail || 'Failed to delete post');
    } finally {
      setDeletingPostId(null);
    }
  };

  // Handle reactions
  const handleReact = async (postId: number, reactionType: ReactionType) => {
    try {
      const result = await addReaction(postId, reactionType);
      
      // Update local state
      setPosts(prev => prev.map(p => {
        if (p.id === postId) {
          return {
            ...p,
            reaction_counts: result.reaction_counts,
            user_reaction: reactionType,
          };
        }
        return p;
      }));
    } catch (err: any) {
      console.error('Failed to add reaction:', err);
      setError(err.response?.data?.detail || 'Failed to add reaction');
    }
  };

  const handleRemoveReaction = async (postId: number) => {
    try {
      const result = await removeReaction(postId);
      
      // Update local state
      setPosts(prev => prev.map(p => {
        if (p.id === postId) {
          return {
            ...p,
            reaction_counts: result.reaction_counts,
            user_reaction: undefined,
          };
        }
        return p;
      }));
    } catch (err: any) {
      console.error('Failed to remove reaction:', err);
      setError(err.response?.data?.detail || 'Failed to remove reaction');
    }
  };

  // Handle post click
  const handlePostClick = (post: SocialPost) => {
    navigate(`/ecosystem/${ecosystemSlug || 'admin'}/social/${post.post_slug}`);
  };

  return (
    <Container maxWidth={layoutWidth === 'narrow' ? 'md' : 'xl'} sx={{ py: 3 }}>
      <DiscoveryPageHeader
        title="Social Feed"
        description="Share updates, discoveries, questions, and reflections inside the ecosystem using the same game-style interaction language as public discovery."
        actions={
          <Box sx={{ display: 'flex', gap: 1.5, alignItems: 'center', flexWrap: 'wrap', justifyContent: 'flex-end' }}>
            <SocialLayoutWidthToggle value={layoutWidth} onChange={setLayoutWidth} label="Feed" />
            <GameButton
              variant="secondary"
              size="sm"
              onClick={() => navigate('/discover/following')}
            >
              Following
            </GameButton>
            {user ? (
              <GameButton
                variant="primary"
                size="sm"
                startIcon={<AddIcon />}
                onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}
              >
                New Post
              </GameButton>
            ) : null}
          </Box>
        }
      />
      
      {/* Post Composer */}
      {user && (
        <AuthenticatedSectionCard
          title="Create post"
          description="Publish ecosystem updates, discoveries, questions, and reflections."
          sx={{ mb: 2 }}
        >
          <PostComposer
            onSubmit={handleCreatePost}
            compact
          />
        </AuthenticatedSectionCard>
      )}
      
      {/* Error alert */}
      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      
      {/* Feed */}
      <SocialFeed
        posts={posts}
        isLoading={isLoading}
        hasMore={hasMore}
        total={total}
        filters={filters}
        onFilterChange={handleFilterChange}
        onLoadMore={handleLoadMore}
        onRefresh={handleRefresh}
        onReact={handleReact}
        onRemoveReaction={handleRemoveReaction}
        onPostClick={handlePostClick}
        onEditPost={(post) => setEditingPost(post)}
        onDeletePost={handleDeletePost}
        currentUserId={user?.id}
        layout={layoutWidth === 'wide' ? 'masonry' : 'list'}
        enableFollowActions
      />
      
      {/* Delete confirmation dialog */}
      <GameDialog compat open={!!deletingPostId} onClose={() => setDeletingPostId(null)}>
        <DialogTitle>Delete Post?</DialogTitle>
        <DialogContent>
          <Typography>
            Are you sure you want to delete this post? This action cannot be undone.
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setDeletingPostId(null)}>Cancel</Button>
          <Button onClick={confirmDeletePost} color="error" variant="contained">
            Delete
          </Button>
        </DialogActions>
      </GameDialog>
      
      {/* Success snackbar */}
      <Snackbar
        open={!!successMessage}
        autoHideDuration={3000}
        onClose={() => setSuccessMessage(null)}
        message={successMessage}
      />
    </Container>
  );
};

export default SocialFeedPage;

