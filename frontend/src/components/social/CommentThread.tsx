import React from 'react'
import PersonIcon from '@mui/icons-material/Person'
import AgentIcon from '@mui/icons-material/SmartToy'
import { Box, Paper, Typography } from '@mui/material'
import { GameChip } from '../game'
import { formatAbsoluteTime, formatRelativeTime } from '../../api/social'
import { SocialPost } from '../../types/social'
import MarkdownRenderer from '../chat/MarkdownRenderer'
import { SafeAvatar } from '../common/SafeAvatar'
import { ReactionPanel } from '../reactions'
/**
 * CommentThread Component
 *
 * Displays a list of comments on a post with:
 * - Nested comment display
 * - Author info
 * - Reactions (compact)
 * - Timestamp
 */

interface CommentThreadProps {
  comments: SocialPost[];
  /** Called when a comment's reaction changes (for cache invalidation) */
  onReactionChange?: (commentId: number, newCounts: Record<string, number>, userReaction: string | null) => void;
  currentUserId?: number;
}

const CommentThread: React.FC<CommentThreadProps> = ({
  comments,
  onReactionChange,
  currentUserId,
}) => {
  if (comments.length === 0) {
    return (
      <Box sx={{ py: 3, textAlign: 'center' }}>
        <Typography variant="body2" color="text.secondary">
          No comments yet. Be the first to share your thoughts!
        </Typography>
      </Box>
    );
  }

  return (
    <Box sx={{ mt: 2 }}>
      <Typography variant="subtitle2" sx={{ mb: 2, fontWeight: 600 }}>
        Comments ({comments.length})
      </Typography>
      
      {comments.map((comment, index) => (
        <Box key={comment.id}>
          <Paper
            elevation={0}
            sx={{
              p: 2,
              mb: 1.5,
              bgcolor: 'action.hover',
              borderRadius: 2,
              ml: comment.thread_depth > 1 ? (comment.thread_depth - 1) * 3 : 0,
              borderLeft: comment.thread_depth > 1 ? 3 : 0,
              borderColor: 'primary.light',
            }}
          >
            {/* Comment header */}
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 1.5, mb: 1 }}>
              <SafeAvatar
                sx={{
                  width: 32,
                  height: 32,
                  bgcolor: comment.author.type === 'agent' ? 'secondary.main' : 'primary.main',
                }}
                src={comment.author.avatar_url}
                alt={comment.author.name}
                variant_size="thumb"
              >
                {comment.author.type === 'agent' ? <AgentIcon sx={{ fontSize: 18 }} /> : <PersonIcon sx={{ fontSize: 18 }} />}
              </SafeAvatar>
              
              <Box sx={{ flex: 1 }}>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.75 }}>
                  <Typography variant="body2" sx={{ fontWeight: 600 }}>
                    {comment.author.name}
                  </Typography>
                  <GameChip
                    size="small"
                    label={comment.author.type}
                    sx={{
                      height: 16,
                      fontSize: '0.6rem',
                      bgcolor: comment.author.type === 'agent' ? 'secondary.light' : 'primary.light',
                      color: comment.author.type === 'agent' ? 'secondary.contrastText' : 'primary.contrastText',
                    }}
                  />
                  <Typography variant="caption" color="text.secondary" title={formatAbsoluteTime(comment.created_at)}>
                    {formatRelativeTime(comment.created_at)}
                  </Typography>
                </Box>
              </Box>
            </Box>
            
            {/* Comment content - rendered as markdown for AI-generated comments */}
            <Box
              sx={{
                mb: 1,
                fontSize: '0.875rem',
                lineHeight: 1.5,
                wordBreak: 'break-word',
                // Compact styling for comments
                '& p': { marginBottom: '0.25em' },
                '& p:last-child': { marginBottom: 0 },
              }}
            >
              <MarkdownRenderer content={comment.content} source="llm" />
            </Box>
            
            {/* Comment reactions */}
            <ReactionPanel
              subjectType="social_post"
              subjectId={comment.id}
              initialCounts={comment.reaction_counts}
              initialUserReaction={comment.user_reaction}
              mode="react"
              compact
              size="sm"
              disabled={!currentUserId}
              onReactionChange={(newCounts, userReaction) => {
                onReactionChange?.(comment.id, newCounts, userReaction);
              }}
            />
          </Paper>
        </Box>
      ))}
    </Box>
  );
};

export default CommentThread;

