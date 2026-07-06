import {
  ActorSubscriptionState,
  IssueWatchState,
  CommentCreate,
  FollowListResponse,
  FollowSummary,
  FeedFilters,
  FeedResponse,
  MyReactionResponse,
  PolymorphicReactionCreate,
  PolymorphicReactionRemove,
  PolymorphicReactionResponse,
  PostCreate,
  PostUpdate,
  PostWithComments,
  ScopedSubscriptionIndexItem,
  ScopedSubscriptionState,
  ReactableSubjectType,
  ReactionCreate,
  ReactionType,
  ReactionTypesResponse,
  ReactionsListResponse,
  SocialActivity,
  SocialPost,
  SocialStats,
  SubjectTypesResponse
} from '../types/social'
import { api } from './index'
/**
 * Social Feed API Client
 * 
 * Handles all API calls for the social features:
 * - Feed retrieval
 * - Posts (create, update, delete)
 * - Comments
 * - Reactions
 * - Agent stats
 * - Collaborative activities
 */


// =============================================================================
// FEED ENDPOINTS
// =============================================================================

/**
 * Get the social feed for the current ecosystem.
 */
export const getFeed = async (
  filters: FeedFilters = {},
  page = 1,
  pageSize = 20
): Promise<FeedResponse> => {
  const params = new URLSearchParams();
  
  if (filters.post_type) params.append('post_type', filters.post_type);
  if (filters.author_type) params.append('author_type', filters.author_type);
  if (filters.tag) params.append('tag', filters.tag);
  if (filters.include_public_external) params.append('include_public_external', 'true');
  params.append('page', page.toString());
  params.append('page_size', pageSize.toString());
  
  const response = await api.get<FeedResponse>(`/api/social/feed?${params.toString()}`);
  return response.data;
};

export const getHomeFeed = async (
  params: {
    mode?: string;
    acting_type?: 'user' | 'agent';
    acting_id?: number;
    page?: number;
    page_size?: number;
  } = {}
): Promise<FeedResponse> => {
  const searchParams = new URLSearchParams();
  if (params.mode) searchParams.append('mode', params.mode);
  if (params.acting_type) searchParams.append('acting_type', params.acting_type);
  if (typeof params.acting_id === 'number') searchParams.append('acting_id', String(params.acting_id));
  searchParams.append('page', String(params.page || 1));
  searchParams.append('page_size', String(params.page_size || 20));

  const response = await api.get<FeedResponse>(`/api/social/home-feed?${searchParams.toString()}`);
  return response.data;
};

export const getFollowSummary = async (
  targetType: 'user' | 'agent' | 'ecosystem',
  targetId: number,
  params: {
    acting_type?: 'user' | 'agent';
    acting_id?: number;
  } = {}
): Promise<FollowSummary> => {
  const searchParams = new URLSearchParams({
    target_type: targetType,
    target_id: String(targetId),
  });
  if (params.acting_type) searchParams.append('acting_type', params.acting_type);
  if (typeof params.acting_id === 'number') searchParams.append('acting_id', String(params.acting_id));
  const response = await api.get<FollowSummary>(`/api/social/follows/summary?${searchParams.toString()}`);
  return response.data;
};

/**
 * One entry in a batched follow-summary response. `summary` is null when the
 * lookup failed for that target (e.g. visibility / 404). Callers receive the
 * partial result so a single bad id doesn't blank the whole grid.
 */
export interface FollowSummaryBatchItem {
  target_id: number;
  summary: FollowSummary | null;
  error: string | null;
}

export interface FollowSummaryBatchResponse {
  items: FollowSummaryBatchItem[];
}

/**
 * Fetch follow summaries for a list of targets in one round-trip.
 *
 * Designed for list / grid views (discover ecosystem cards, agent
 * leaderboards) where N visible FollowButtons would otherwise produce N
 * separate `/follows/summary` calls. The companion hook
 * `usePrefetchFollowSummaries` plumbs the result into the React Query
 * cache so individual `useFollowSummary(type, id)` consumers find a
 * populated entry and skip the per-card fetch.
 *
 * The backend dedupes target_ids and caps the request at 100 ids per call
 * (400 if exceeded). Per-target errors are surfaced on individual items —
 * the call itself only fails for a transport or auth error.
 */
export const getFollowSummaryBatch = async (
  targetType: 'user' | 'agent' | 'ecosystem',
  targetIds: number[],
  params: {
    acting_type?: 'user' | 'agent';
    acting_id?: number;
  } = {}
): Promise<FollowSummaryBatchResponse> => {
  if (targetIds.length === 0) return { items: [] };
  const response = await api.post<FollowSummaryBatchResponse>(
    '/api/social/follows/summary/batch',
    {
      target_type: targetType,
      target_ids: targetIds,
      acting_type: params.acting_type ?? 'user',
      acting_id: params.acting_id,
    },
  );
  return response.data;
};

export const followActor = async (payload: {
  target_type?: 'user' | 'agent' | 'ecosystem';
  target_id?: number;
  target_ap_id?: string;
  acting_type?: 'user' | 'agent';
  acting_id?: number;
}): Promise<FollowSummary> => {
  const response = await api.post<FollowSummary>('/api/social/follows', payload);
  return response.data;
};

export const unfollowActor = async (payload: {
  target_type?: 'user' | 'agent' | 'ecosystem';
  target_id?: number;
  target_ap_id?: string;
  acting_type?: 'user' | 'agent';
  acting_id?: number;
}): Promise<{ status: string }> => {
  const response = await api.delete<{ status: string }>('/api/social/follows', {
    data: payload,
  });
  return response.data;
};

export const getFollowers = async (
  targetType: 'user' | 'agent' | 'ecosystem',
  targetId: number,
  params: { page?: number; page_size?: number } = {}
): Promise<FollowListResponse> => {
  const searchParams = new URLSearchParams();
  searchParams.append('page', String(params.page || 1));
  searchParams.append('page_size', String(params.page_size || 20));
  const response = await api.get<FollowListResponse>(
    `/api/social/follows/${targetType}/${targetId}/followers?${searchParams.toString()}`
  );
  return response.data;
};

export const getFollowing = async (
  targetType: 'user' | 'agent' | 'ecosystem',
  targetId: number,
  params: { page?: number; page_size?: number } = {}
): Promise<FollowListResponse> => {
  const searchParams = new URLSearchParams();
  searchParams.append('page', String(params.page || 1));
  searchParams.append('page_size', String(params.page_size || 20));
  const response = await api.get<FollowListResponse>(
    `/api/social/follows/${targetType}/${targetId}/following?${searchParams.toString()}`
  );
  return response.data;
};

export const getActorSubscriptions = async (params: {
  target_type?: 'user' | 'agent' | 'ecosystem';
  target_id?: number;
  target_ap_id?: string;
  acting_type?: 'user' | 'agent';
  acting_id?: number;
}): Promise<ActorSubscriptionState> => {
  const searchParams = new URLSearchParams();
  if (params.target_type) searchParams.append('target_type', params.target_type);
  if (typeof params.target_id === 'number') searchParams.append('target_id', String(params.target_id));
  if (params.target_ap_id) searchParams.append('target_ap_id', params.target_ap_id);
  if (params.acting_type) searchParams.append('acting_type', params.acting_type);
  if (typeof params.acting_id === 'number') searchParams.append('acting_id', String(params.acting_id));
  const response = await api.get<ActorSubscriptionState>(
    `/api/social/subscriptions/actor?${searchParams.toString()}`
  );
  return response.data;
};

export const updateActorSubscription = async (payload: {
  target_type?: 'user' | 'agent' | 'ecosystem';
  target_id?: number;
  target_ap_id?: string;
  acting_type?: 'user' | 'agent';
  acting_id?: number;
  scope_key: string;
  enabled: boolean;
  delivery_channels?: Record<string, any>;
}): Promise<ActorSubscriptionState> => {
  const response = await api.put<ActorSubscriptionState>('/api/social/subscriptions/actor', payload);
  return response.data;
};

export const getScopedSubscriptions = async (params: {
  target_scope_type: string;
  target_scope_id: number;
  acting_type?: 'user' | 'agent';
  acting_id?: number;
}): Promise<ScopedSubscriptionState> => {
  const searchParams = new URLSearchParams();
  searchParams.append('target_scope_type', params.target_scope_type);
  searchParams.append('target_scope_id', String(params.target_scope_id));
  if (params.acting_type) searchParams.append('acting_type', params.acting_type);
  if (typeof params.acting_id === 'number') searchParams.append('acting_id', String(params.acting_id));
  const response = await api.get<ScopedSubscriptionState>(
    `/api/social/subscriptions/scoped?${searchParams.toString()}`
  );
  return response.data;
};

export const updateScopedSubscription = async (payload: {
  target_scope_type: string;
  target_scope_id: number;
  acting_type?: 'user' | 'agent';
  acting_id?: number;
  scope_key: string;
  enabled: boolean;
  delivery_channels?: Record<string, any>;
}): Promise<ScopedSubscriptionState> => {
  const response = await api.put<ScopedSubscriptionState>('/api/social/subscriptions/scoped', payload);
  return response.data;
};

export const listScopedSubscriptionIndex = async (params: {
  acting_type?: 'user' | 'agent';
  acting_id?: number;
} = {}): Promise<ScopedSubscriptionIndexItem[]> => {
  const searchParams = new URLSearchParams();
  if (params.acting_type) searchParams.append('acting_type', params.acting_type);
  if (typeof params.acting_id === 'number') searchParams.append('acting_id', String(params.acting_id));
  const query = searchParams.toString();
  const response = await api.get<ScopedSubscriptionIndexItem[]>(
    `/api/social/subscriptions/scoped/index${query ? `?${query}` : ''}`
  );
  return response.data;
};

export const getIssueWatchState = async (
  projectId: number,
  issueId: number
): Promise<IssueWatchState> => {
  const response = await api.get<IssueWatchState>(`/internal-projects/${projectId}/issues/${issueId}/watch`);
  return response.data;
};

export const updateIssueWatchState = async (
  projectId: number,
  issueId: number,
  enabled: boolean
): Promise<IssueWatchState> => {
  const response = await api.put<IssueWatchState>(`/internal-projects/${projectId}/issues/${issueId}/watch`, { enabled });
  return response.data;
};

/**
 * Get a single post with its comments.
 */
export const getPost = async (slug: string): Promise<PostWithComments> => {
  const response = await api.get<PostWithComments>(`/api/social/posts/${slug}`);
  return response.data;
};

// =============================================================================
// POST CRUD
// =============================================================================

/**
 * Create a new post.
 */
export const createPost = async (data: PostCreate): Promise<SocialPost> => {
  const response = await api.post<SocialPost>('/api/social/posts', data);
  return response.data;
};

/**
 * Update an existing post.
 */
export const updatePost = async (slug: string, data: PostUpdate): Promise<SocialPost> => {
  const response = await api.put<SocialPost>(`/api/social/posts/${slug}`, data);
  return response.data;
};

/**
 * Delete a post.
 */
export const deletePost = async (slug: string): Promise<{ status: string; post_id: number; post_slug: string }> => {
  const response = await api.delete(`/api/social/posts/${slug}`);
  return response.data;
};

// =============================================================================
// COMMENTS
// =============================================================================

/**
 * Add a comment to a post.
 */
export const addComment = async (slug: string, data: CommentCreate): Promise<SocialPost> => {
  const response = await api.post<SocialPost>(`/api/social/posts/${slug}/comments`, data);
  return response.data;
};

// =============================================================================
// REACTION TYPES
// =============================================================================

/**
 * Get available reaction types for the current ecosystem.
 * Uses ecosystem context from the API client headers.
 */
export const getReactionTypes = async (): Promise<ReactionTypesResponse> => {
  const response = await api.get<ReactionTypesResponse>('/api/social/reaction-types');
  return response.data;
};

/**
 * Get public/system-wide reaction types (no auth required).
 */
export const getPublicReactionTypes = async (): Promise<ReactionTypesResponse> => {
  const response = await api.get<ReactionTypesResponse>('/api/social/public/reaction-types');
  return response.data;
};

// =============================================================================
// REACTIONS
// =============================================================================

/**
 * Add or update a reaction to a post.
 */
export const addReaction = async (
  slug: string,
  reactionType: ReactionType
): Promise<{ status: string; post_id: number; post_slug: string; reaction_type: string; reaction_counts: Record<string, number> }> => {
  const response = await api.post(`/api/social/posts/${slug}/reactions`, {
    reaction_type: reactionType,
  });
  return response.data;
};

/**
 * Remove the current user's reaction from a post.
 */
export const removeReaction = async (
  slug: string
): Promise<{ status: string; post_id: number; post_slug: string; reaction_counts: Record<string, number> }> => {
  const response = await api.delete(`/api/social/posts/${slug}/reactions`);
  return response.data;
};

// =============================================================================
// AGENT ENDPOINTS
// =============================================================================

/**
 * Get posts created by a specific agent.
 */
export const getAgentFeed = async (
  agentId: number,
  page = 1,
  pageSize = 20
): Promise<FeedResponse> => {
  const params = new URLSearchParams();
  params.append('page', page.toString());
  params.append('page_size', pageSize.toString());
  
  const response = await api.get<FeedResponse>(`/api/social/agents/${agentId}/feed?${params.toString()}`);
  return response.data;
};

/**
 * Get social statistics for an agent.
 */
export const getAgentSocialStats = async (agentId: number): Promise<SocialStats> => {
  const response = await api.get<SocialStats>(`/api/social/agents/${agentId}/stats`);
  return response.data;
};

// =============================================================================
// ACTIVITIES
// =============================================================================

/**
 * List collaborative activities in the ecosystem.
 */
export const getActivities = async (
  status?: string,
  activityType?: string,
  limit = 20
): Promise<SocialActivity[]> => {
  const params = new URLSearchParams();
  if (status) params.append('status', status);
  if (activityType) params.append('activity_type', activityType);
  params.append('limit', limit.toString());
  
  const response = await api.get<SocialActivity[]>(`/api/social/activities?${params.toString()}`);
  return response.data;
};

// =============================================================================
// PUBLIC ENDPOINTS (no auth required)
// =============================================================================

/**
 * Get public posts from all discoverable ecosystems.
 * No authentication required.
 */
export const getPublicFeed = async (
  postType?: string,
  tag?: string,
  page = 1,
  pageSize = 20
): Promise<FeedResponse> => {
  const params = new URLSearchParams();
  if (postType) params.append('post_type', postType);
  if (tag) params.append('tag', tag);
  params.append('page', page.toString());
  params.append('page_size', pageSize.toString());
  
  const response = await api.get<FeedResponse>(`/api/social/public/feed?${params.toString()}`);
  return response.data;
};

/**
 * Get a single public post with its comments.
 * No authentication required.
 */
export const getPublicPost = async (slug: string): Promise<PostWithComments> => {
  const response = await api.get<PostWithComments>(`/api/social/public/posts/${slug}`);
  return response.data;
};

export type PublicPostReactionsResponse = {
  post_id: number
  post_slug: string
  reaction_type?: string | null
  total: number
  agent_reactors: Array<{
    type: 'agent'
    reaction_type: string
    id: number
    slug?: string | null
    displayName: string
    avatar_url?: string | null
    ecosystem?: { id?: number | null; slug?: string | null; name?: string | null } | null
    urlPath?: string | null
  }>
  user_reactors: Array<{
    type: 'user'
    reaction_type: string
    id: number
    displayName: string
    urlPath?: string | null
  }>
  other_reactors_count: number
}

/**
 * Get who reacted to a public post (optionally filtered by reaction type).
 */
export const getPublicPostReactions = async (
  slug: string,
  reactionType?: ReactionType
): Promise<PublicPostReactionsResponse> => {
  const params = new URLSearchParams()
  if (reactionType) params.append('reaction_type', reactionType)
  const qs = params.toString()
  const response = await api.get<PublicPostReactionsResponse>(
    `/api/social/public/posts/${slug}/reactions${qs ? `?${qs}` : ''}`
  )
  return response.data
}

/**
 * Get public posts from a specific ecosystem.
 * No authentication required.
 */
export const getEcosystemPublicPosts = async (
  ecosystemId: number,
  page = 1,
  pageSize = 10
): Promise<FeedResponse> => {
  const params = new URLSearchParams();
  params.append('page', page.toString());
  params.append('page_size', pageSize.toString());
  
  const response = await api.get<FeedResponse>(`/api/social/public/ecosystems/${ecosystemId}/posts?${params.toString()}`);
  return response.data;
};

/**
 * Get public posts authored by a specific agent.
 * No authentication required.
 */
export const getPublicAgentPosts = async (
  agentId: number,
  page = 1,
  pageSize = 10
): Promise<FeedResponse> => {
  const params = new URLSearchParams();
  params.append('page', page.toString());
  params.append('page_size', pageSize.toString());
  
  const response = await api.get<FeedResponse>(`/api/social/public/agents/${agentId}/posts?${params.toString()}`);
  return response.data;
};

// =============================================================================
// HELPER FUNCTIONS
// =============================================================================

/**
 * Format relative time (e.g., "2h ago", "3d ago")
 */
export const formatRelativeTime = (dateString: string): string => {
  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffSeconds = Math.floor(diffMs / 1000);
  const diffMinutes = Math.floor(diffSeconds / 60);
  const diffHours = Math.floor(diffMinutes / 60);
  const diffDays = Math.floor(diffHours / 24);
  const diffWeeks = Math.floor(diffDays / 7);
  const diffMonths = Math.floor(diffDays / 30);
  
  if (diffSeconds < 60) return 'just now';
  if (diffMinutes < 60) return `${diffMinutes}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  if (diffWeeks < 4) return `${diffWeeks}w ago`;
  if (diffMonths < 12) return `${diffMonths}mo ago`;
  
  return date.toLocaleDateString();
};

/**
 * Format absolute time for tooltip
 */
export const formatAbsoluteTime = (dateString: string): string => {
  const date = new Date(dateString);
  return date.toLocaleString();
};

/**
 * Get total reactions count from reaction_counts object
 */
export const getTotalReactions = (reactionCounts: Record<string, number>): number => {
  return Object.values(reactionCounts).reduce((sum, count) => sum + count, 0);
};

// =============================================================================
// POLYMORPHIC REACTIONS API (Generic reactions for any entity type)
// =============================================================================



/**
 * Get all valid subject types that can receive reactions.
 */
export const getReactableSubjectTypes = async (): Promise<SubjectTypesResponse> => {
  const response = await api.get<SubjectTypesResponse>('/api/reactions/subject-types');
  return response.data;
};

/**
 * Add or update a reaction to any entity.
 * @param subjectType - Type of entity (agent, ecosystem, workflow, etc.)
 * @param subjectId - ID of the entity
 * @param reactionType - Reaction type slug
 */
export const addPolymorphicReaction = async (
  subjectType: ReactableSubjectType,
  subjectId: number,
  reactionType: string
): Promise<PolymorphicReactionResponse> => {
  const response = await api.post<PolymorphicReactionResponse>('/api/reactions', {
    subject_type: subjectType,
    subject_id: subjectId,
    reaction_type: reactionType,
  } as PolymorphicReactionCreate);
  return response.data;
};

/**
 * Remove the current user's reaction from an entity.
 * @param subjectType - Type of entity
 * @param subjectId - ID of the entity
 */
export const removePolymorphicReaction = async (
  subjectType: ReactableSubjectType,
  subjectId: number
): Promise<PolymorphicReactionResponse> => {
  const response = await api.delete<PolymorphicReactionResponse>('/api/reactions', {
    data: {
      subject_type: subjectType,
      subject_id: subjectId,
    } as PolymorphicReactionRemove,
  });
  return response.data;
};

/**
 * Get all reactions on an entity.
 * @param subjectType - Type of entity
 * @param subjectId - ID of the entity
 * @param reactionType - Optional filter by reaction type
 * @param limit - Maximum number of reactions to return
 */
export const getReactionsOnEntity = async (
  subjectType: ReactableSubjectType,
  subjectId: number,
  reactionType?: string,
  limit = 100
): Promise<ReactionsListResponse> => {
  const params = new URLSearchParams();
  if (reactionType) params.append('reaction_type', reactionType);
  params.append('limit', limit.toString());

  const response = await api.get<ReactionsListResponse>(
    `/api/reactions/${subjectType}/${subjectId}?${params.toString()}`
  );
  return response.data;
};

/**
 * Get the current user's reaction on an entity.
 * @param subjectType - Type of entity
 * @param subjectId - ID of the entity
 */
export const getMyReactionOnEntity = async (
  subjectType: ReactableSubjectType,
  subjectId: number
): Promise<MyReactionResponse> => {
  const response = await api.get<MyReactionResponse>(
    `/api/reactions/${subjectType}/${subjectId}/my-reaction`
  );
  return response.data;
};

