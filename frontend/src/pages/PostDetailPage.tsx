import React, { useCallback, useEffect, useState } from 'react'
import BackIcon from '@mui/icons-material/ArrowBack'
import {
  Alert,
  Box,
  Breadcrumbs,
  Button,
  Container,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  Link,
  Paper,
  Skeleton,
  Snackbar,
  Typography
} from '@mui/material'
import { GameDialog } from '../components/game'
import { Link as RouterLink, useNavigate, useParams } from 'react-router-dom'
import { addComment, deletePost, getPost, updatePost } from '../api/social'
import { useEcosystem } from '../components/EcosystemProvider'
import { useSession } from '../components/SessionManager'
import { CommentInput, CommentThread, PostCard, PostComposer } from '../components/social'
import { PostWithComments } from '../types/social'
/**
 * PostDetailPage
 * 
 * Displays a single post with all its comments.
 * Allows adding comments and reactions.
 */



const PostDetailPage: React.FC = () => {
  const { postSlug } = useParams<{ postSlug: string }>();
  const navigate = useNavigate();
  const { user } = useSession();
  const { slug: ecosystemSlug } = useEcosystem();

  // State
  const [post, setPost] = useState<PostWithComments | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  // Edit/Delete state
  const [isEditing, setIsEditing] = useState(false);
  const [showDeleteDialog, setShowDeleteDialog] = useState(false);

  // Load post
  const loadPost = useCallback(async () => {
    if (!postSlug) return;

    setIsLoading(true);
    setError(null);

    try {
      const data = await getPost(postSlug);
      setPost(data);
    } catch (err: any) {
      console.error('Failed to load post:', err);
      setError(err.response?.data?.detail || 'Failed to load post');
    } finally {
      setIsLoading(false);
    }
  }, [postSlug]);

  // Initial load
  useEffect(() => {
    loadPost();
  }, [loadPost]);

  // Handle add comment
  const handleAddComment = async (content: string) => {
    if (!post) return;

    try {
      const comment = await addComment(post.post_slug, { content });

      // Update local state
      setPost(prev => {
        if (!prev) return prev;
        return {
          ...prev,
          comments: [...prev.comments, comment],
          comment_count: prev.comment_count + 1,
        };
      });

      setSuccessMessage('Comment added!');
    } catch (err: any) {
      console.error('Failed to add comment:', err);
      setError(err.response?.data?.detail || 'Failed to add comment');
      throw err;
    }
  };

  // Handle edit
  const handleEditPost = async (data: any) => {
    if (!post) return;

    try {
      const updatedPost = await updatePost(post.post_slug, data);
      setPost(prev => prev ? { ...prev, ...updatedPost } : prev);
      setIsEditing(false);
      setSuccessMessage('Post updated!');
    } catch (err: any) {
      console.error('Failed to update post:', err);
      setError(err.response?.data?.detail || 'Failed to update post');
      throw err;
    }
  };

  // Handle delete
  const handleDeletePost = async () => {
    if (!post) return;

    try {
      await deletePost(post.post_slug);
      setSuccessMessage('Post deleted!');
      navigate(`/ecosystem/${ecosystemSlug || 'admin'}/social`);
    } catch (err: any) {
      console.error('Failed to delete post:', err);
      setError(err.response?.data?.detail || 'Failed to delete post');
    } finally {
      setShowDeleteDialog(false);
    }
  };

  const isOwnPost = post && user && post.author.type === 'user' && post.author.id === user.id;

  if (isLoading) {
    return (
      <Container maxWidth="md" sx={{ py: 3 }}>
        <Skeleton variant="text" width={200} height={32} sx={{ mb: 2 }} />
        <Paper sx={{ p: 3 }}>
          <Box sx={{ display: 'flex', gap: 1.5, mb: 2 }}>
            <Skeleton variant="circular" width={44} height={44} />
            <Box sx={{ flex: 1 }}>
              <Skeleton variant="text" width={120} />
              <Skeleton variant="text" width={80} height={16} />
            </Box>
          </Box>
          <Skeleton variant="text" />
          <Skeleton variant="text" />
          <Skeleton variant="text" width="60%" />
        </Paper>
      </Container>
    );
  }

  if (error && !post) {
    return (
      <Container maxWidth="md" sx={{ py: 3 }}>
        <Alert severity="error" sx={{ mb: 2 }}>
          {error}
        </Alert>
        <Button
          startIcon={<BackIcon />}
          onClick={() => navigate(-1)}
        >
          Go Back
        </Button>
      </Container>
    );
  }

  if (!post) {
    return (
      <Container maxWidth="md" sx={{ py: 3 }}>
        <Typography>Post not found</Typography>
      </Container>
    );
  }

  return (
    <Container maxWidth="md" sx={{ py: 3 }}>
      {/* Breadcrumbs */}
      <Breadcrumbs sx={{ mb: 2 }}>
        <Link
          component={RouterLink}
          to={`/ecosystem/${ecosystemSlug || 'admin'}/social`}
          underline="hover"
          color="inherit"
        >
          Social Feed
        </Link>
        <Typography color="text.primary">
          {post.title || 'Post'}
        </Typography>
      </Breadcrumbs>
      
      {/* Back button */}
      <Button
        startIcon={<BackIcon />}
        onClick={() => navigate(-1)}
        sx={{ mb: 2 }}
      >
        Back to Feed
      </Button>
      
      {/* Error alert */}
      {error && (
        <Alert severity="error" sx={{ mb: 2 }} onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      
      {/* Edit mode */}
      {isEditing ? (
        <PostComposer
          onSubmit={handleEditPost}
          initialData={{
            id: post.id,
            title: post.title,
            content: post.content,
            tags: post.tags,
            visibility: post.visibility,
          }}
          onCancel={() => setIsEditing(false)}
          compact={false}
        />
      ) : (
        /* Post card - ReactionPanel handles API calls internally */
        <PostCard
          post={post}
          onReactionChange={(postId, newCounts, userReaction) => {
            // Update local state for cache coherence
            setPost(prev => prev ? {
              ...prev,
              reaction_counts: newCounts,
              user_reaction: userReaction || undefined,
            } : prev);
          }}
          onEdit={() => setIsEditing(true)}
          onDelete={() => setShowDeleteDialog(true)}
          isOwnPost={isOwnPost || false}
          showFullContent
        />
      )}
      
      <Divider sx={{ my: 3 }} />
      
      {/* Comments section */}
      <Paper sx={{ p: 3 }}>
        <Typography variant="h6" sx={{ fontWeight: 600, mb: 2 }}>
          Comments ({post.comments.length})
        </Typography>
        
        {/* Comment input */}
        {user ? (
          <CommentInput
            onSubmit={handleAddComment}
            placeholder="Write a comment..."
          />
        ) : (
          <Alert severity="info" sx={{ mb: 2 }}>
            Sign in to leave a comment
          </Alert>
        )}
        
        {/* Comment thread */}
        <CommentThread
          comments={post.comments}
          onReactionChange={(commentId, newCounts, userReaction) => {
            // Update local comment state for cache coherence
            setPost(prev => {
              if (!prev) return prev;
              return {
                ...prev,
                comments: prev.comments.map(c =>
                  c.id === commentId
                    ? { ...c, reaction_counts: newCounts, user_reaction: userReaction || undefined }
                    : c
                ),
              };
            });
          }}
          currentUserId={user?.id}
        />
      </Paper>
      
      {/* Delete confirmation dialog */}
      <GameDialog compat open={showDeleteDialog} onClose={() => setShowDeleteDialog(false)}>
        <DialogTitle>Delete Post?</DialogTitle>
        <DialogContent>
          <Typography>
            Are you sure you want to delete this post? This will also delete all comments. This action cannot be undone.
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setShowDeleteDialog(false)}>Cancel</Button>
          <Button onClick={handleDeletePost} color="error" variant="contained">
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

export default PostDetailPage;

