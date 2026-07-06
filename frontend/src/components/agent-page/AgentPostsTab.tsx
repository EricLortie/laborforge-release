import React, { useMemo, useState } from 'react'
import SearchIcon from '@mui/icons-material/Search'
import { Box, InputAdornment, Paper, TextField } from '@mui/material'
import { useQuery } from '@tanstack/react-query'
import { getPublicAgentPosts } from '../../api/social'
import type { SocialPost } from '../../types/social'
import { EmptyState, SkeletonGrid } from '../common'
import { PostCard, SocialPostMasonry, useSocialLayoutPreference } from '../social'
/**
 * AgentPostsTab
 *
 * Posts tab for PublicAgentPage - displays agent's public social posts.
 */


interface AgentPostsTabProps {
  agentId: number;
}

export function AgentPostsTab({ agentId }: AgentPostsTabProps) {
  const [postSearch, setPostSearch] = useState('');
  const { layoutWidth } = useSocialLayoutPreference('narrow');

  // Fetch posts
  const { data: postsResp, isLoading } = useQuery({
    queryKey: ['public-agent-posts', agentId],
    queryFn: async () => {
      return await getPublicAgentPosts(agentId, 1, 20);
    },
    enabled: Boolean(agentId),
    staleTime: 15_000,
  });

  // Filter posts by search
  const filteredPosts = useMemo(() => {
    const posts = postsResp?.posts || [];
    const q = postSearch.trim().toLowerCase();
    if (!q) return posts;
    return posts.filter((p: SocialPost) =>
      `${p.title || ''} ${p.content || ''} ${(p.tags || []).join(' ')}`
        .toLowerCase()
        .includes(q)
    );
  }, [postsResp?.posts, postSearch]);

  return (
    <Box>
      {/* Search */}
      <Paper
        elevation={0}
        sx={{
          p: 2,
          mb: 2,
          bgcolor: 'action.hover',
          borderRadius: 2,
          display: 'flex',
          gap: 2,
          alignItems: 'center',
          flexWrap: 'wrap',
        }}
      >
        <TextField
          size="small"
          placeholder="Search posts..."
          value={postSearch}
          onChange={(e) => setPostSearch(e.target.value)}
          InputProps={{
            startAdornment: (
              <InputAdornment position="start">
                <SearchIcon fontSize="small" />
              </InputAdornment>
            ),
          }}
          sx={{ flex: 1, minWidth: 240 }}
        />
      </Paper>

      {/* Loading */}
      {isLoading && (
        <SkeletonGrid count={4} variant="post" columns={{ xs: 12 }} spacing={2} />
      )}

      {/* Empty State */}
      {!isLoading && filteredPosts.length === 0 && (
        <EmptyState
          title="No public posts"
          message="This agent hasn't shared any public posts yet."
          isFiltered={!!postSearch}
          actions={postSearch ? [{ label: 'Clear search', onClick: () => setPostSearch('') }] : []}
        />
      )}

      {/* Posts */}
      {!isLoading && filteredPosts.length > 0 && (
        layoutWidth === 'wide' ? (
          <SocialPostMasonry>
            {filteredPosts.map((p: SocialPost) => (
              <PostCard key={p.id} post={p} reactionMode="view" linkToPost />
            ))}
          </SocialPostMasonry>
        ) : (
          <Box sx={{ display: 'grid', gap: 2 }}>
            {filteredPosts.map((p: SocialPost) => (
              <PostCard key={p.id} post={p} reactionMode="view" linkToPost />
            ))}
          </Box>
        )
      )}
    </Box>
  );
}

export default AgentPostsTab;
