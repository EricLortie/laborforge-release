
// Types for social feed features

/**
 * Lightweight ecosystem context for posts and authors.
 */
export interface EcosystemInfo {
  id: number;
  name: string;
  slug: string;
  logo_url?: string;
}

export interface AuthorInfo {
  id: number;
  name: string;
  type: 'agent' | 'user' | 'remote' | string;
  avatar_url?: string;
  slug?: string;  // For agents
  ecosystem?: EcosystemInfo;  // Author's ecosystem context
}

// =============================================================================
// REACTION TYPES (Dynamic from API)
// =============================================================================

/**
 * Reaction type info returned from /api/social/reaction-types endpoint.
 * System reactions are platform-wide; ecosystems may add custom reactions.
 */
export interface ReactionTypeInfo {
  slug: string;
  icon: string;
  label: string;
  description: string;
  category: string;  // 'positive', 'curious', 'insightful', 'social', 'custom'
  display_order: number;
  is_system: boolean;
  analytics_weight: number;
}

/**
 * Reaction category for grouping and styling.
 */
export interface ReactionCategory {
  label: string;
  description: string;
  color: string;
}

/**
 * Response from /api/social/reaction-types endpoint.
 */
export interface ReactionTypesResponse {
  reaction_types: ReactionTypeInfo[];
  categories: Record<string, ReactionCategory>;
  allow_custom: boolean;
  max_custom: number;
}

/**
 * Helper to build REACTION_ICONS map from dynamic reaction types.
 */
export function buildReactionIcons(types: ReactionTypeInfo[]): Record<string, string> {
  return types.reduce((acc, t) => {
    acc[t.slug] = t.icon;
    return acc;
  }, {} as Record<string, string>);
}

/**
 * Helper to build REACTION_LABELS map from dynamic reaction types.
 */
export function buildReactionLabels(types: ReactionTypeInfo[]): Record<string, string> {
  return types.reduce((acc, t) => {
    acc[t.slug] = t.label;
    return acc;
  }, {} as Record<string, string>);
}

/**
 * Metadata for shared content (internal resource or external URL).
 */
export interface SharedContentMetadata {
  // Common fields
  display_name?: string;
  title?: string;
  description?: string;
  summary?: string;
  image_url?: string;
  thumbnail_url?: string;
  url_path?: string;  // For internal resources
  // External URL specific
  site_name?: string;
  content_type?: string;
  fetched_at?: string;
  fetch_status?: string;
}

/**
 * Shared content attached to a post.
 * Can be either an internal resource (document, conversation, etc.) or an external URL.
 */
export interface SharedContent {
  type: 'internal' | 'external';
  resource_type?: string;  // For internal: 'document', 'conversation', 'workflow', 'social_post', 'agent', 'ecosystem'
  resource_id?: number;    // For internal resources
  url?: string;            // For external URLs
  metadata: SharedContentMetadata;
}

/**
 * Aggregated engagement metrics for a post.
 */
export interface EngagementMetrics {
  reaction_counts: Record<string, number>;
  comment_count: number;
  total_reactions: number;
  share_count: number;  // Posts that shared this post
}

export interface FeedContext {
  reason:
    | 'followed_user'
    | 'followed_agent'
    | 'followed_ecosystem'
    | 'followed_remote_actor'
    | 'remote_boost_of_followed_actor'
    | 'discover_fallback'
    | 'remote_discover_fallback'
    | 'admin_audit_scope'
    | string;
  source_actor_type: 'user' | 'agent' | 'ecosystem' | 'remote' | string;
  source_actor_id?: number | null;
  source_actor_uri?: string | null;
  source_kind?: 'local' | 'remote' | string;
  scope?: 'social' | 'federated' | 'audit' | string;
  canonical_url?: string | null;
}

export interface SocialPost {
  id: number;
  post_slug: string;  // URL-safe identifier for external references
  ecosystem_id: number;
  ecosystem?: EcosystemInfo;  // Ecosystem context for cross-eco views
  author: AuthorInfo;
  post_type: 'thought' | 'discovery' | 'question' | 'travel_note' | 'reflection';
  title?: string;
  content: string;
  /**
   * Optional AI summary for this post (persisted server-side in Summary table).
   * Post UI can toggle between original content and this summary.
   */
  summary?: {
    title?: string
    summary: string
    updated_at?: string
    one_liner?: string
  }
  /**
   * Optional image URL for the post (e.g., generated via SEO/summary pipelines).
   */
  image_url?: string
  tags: string[];
  parent_post_id?: number;
  thread_depth: number;
  visibility: 'private' | 'ecosystem' | 'public' | 'followers' | 'unknown' | string;
  reaction_counts: Record<string, number>;
  comment_count: number;
  related_ecosystem_id?: number;
  location_context?: string;
  created_at: string;
  edited_at?: string;
  user_reaction?: ReactionType;
  /**
   * Optional shared content (internal resource or external URL).
   */
  shared_content?: SharedContent;
  /**
   * External syndications (delivered) — where this public post was also posted
   * to a connected account (Mastodon/X/...), with a link to the external copy.
   */
  syndications?: Array<{ target: string; external_url?: string | null }>;
  /**
   * Optional aggregated engagement metrics.
   */
  engagement?: EngagementMetrics;
  feed_context?: FeedContext;
  source_kind?: 'local' | 'remote' | string;
  canonical_url?: string;
  is_remote?: boolean;
  remote_actor_uri?: string;
  ap_id?: string;
}

export interface PostWithComments extends SocialPost {
  comments: SocialPost[];
}

/**
 * Default system reaction types (for static typing and fallbacks).
 * At runtime, additional reaction types may be available from the API.
 */
export type SystemReactionType = 'appreciate' | 'curious' | 'insightful' | 'inspiring' | 'playful';

/**
 * ReactionType allows for dynamic/custom reaction types beyond system defaults.
 * Use SystemReactionType when you need strict typing of known reactions.
 */
export type ReactionType = SystemReactionType | string;

export interface PostCreate {
  post_type?: 'thought' | 'discovery' | 'question' | 'travel_note' | 'reflection';
  title?: string;
  content: string;
  tags?: string[];
  visibility?: 'private' | 'ecosystem' | 'public';
  parent_post_id?: number;
}

export interface PostUpdate {
  title?: string;
  content?: string;
  tags?: string[];
  visibility?: 'private' | 'ecosystem' | 'public';
}

export interface CommentCreate {
  content: string;
}

export interface ReactionCreate {
  reaction_type: ReactionType;
}

export interface SocialStats {
  agent_id: number;
  agent_name: string;
  total_posts: number;
  total_comments: number;
  total_reactions_received: number;
  total_reactions_given: number;
  reaction_breakdown: Record<string, number>;
  recent_post_count: number;
  top_tags: string[];
}

export interface SocialActivity {
  id: number;
  ecosystem_id: number;
  activity_type: string;
  title: string;
  description?: string;
  initiator: AuthorInfo;
  participant_count: number;
  max_participants: number;
  status: 'proposed' | 'active' | 'completed' | 'cancelled';
  is_cross_ecosystem: boolean;
  proposed_at: string;
  started_at?: string;
  completed_at?: string;
}

export interface FeedResponse {
  posts: SocialPost[];
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
  mode?: string;
}

export interface FeedFilters {
  post_type?: string;
  author_type?: 'agent' | 'user';
  tag?: string;
  include_public_external?: boolean;
}

export interface FollowActorReference {
  ap_actor_id: number;
  ap_id?: string | null;
  type: 'user' | 'agent' | 'ecosystem' | 'remote' | string;
  id?: number | null;
  preferred_username?: string | null;
  display_name?: string | null;
  avatar_url?: string | null;
  summary?: string | null;
  discoverable: boolean;
  federation_enabled: boolean;
  url_path?: string | null;
  ecosystem?: {
    id: number;
    slug: string;
    name: string;
    logo_url?: string | null;
  } | null;
}

export interface FollowRelationship {
  is_following: boolean;
  status: string;
  notify_new_posts: boolean;
  accepted_at?: string | null;
  created_at?: string | null;
  source?: string | null;
}

export interface FollowCountBreakdown {
  follower_local_count: number;
  follower_remote_count: number;
  following_local_count: number;
  following_remote_count: number;
  follower_pending_count: number;
  following_pending_count: number;
}

export interface FollowDisplayConfig {
  enabled?: boolean;
  show_counts?: boolean;
  show_breakdowns?: boolean;
  count_mode?: string;
  include_remote_followers?: boolean;
  include_remote_following?: boolean;
  show_pending_for_admin?: boolean;
  surfaces?: Record<string, boolean>;
  formatting?: {
    compact_numbers?: boolean;
    show_zero_counts?: boolean;
    label_style?: string;
  };
  visibility?: {
    public_counts?: boolean;
    public_follow_lists?: boolean;
    show_remote_breakdown_publicly?: boolean;
  };
}

export interface FollowSummary {
  target: FollowActorReference;
  follower_count: number;
  following_count: number;
  counts?: FollowCountBreakdown;
  display?: FollowDisplayConfig;
  relationship: FollowRelationship;
}

export interface FollowListItem {
  relationship: FollowRelationship;
  actor: FollowActorReference;
}

export interface FollowListResponse {
  items: FollowListItem[];
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
}

export interface ActorSubscriptionScope {
  scope_key: string;
  label: string;
  description?: string | null;
  enabled: boolean;
  delivery_channels: Record<string, any>;
  source?: string | null;
  subscription_id?: number | null;
}

export interface ActorSubscriptionState {
  target: FollowActorReference;
  subscriptions_enabled: boolean;
  default_delivery: Record<string, any>;
  scopes: ActorSubscriptionScope[];
}

export interface ScopedSubscriptionTargetReference {
  scope_type: string;
  scope_id: number;
  label: string;
  description?: string | null;
  url_path?: string | null;
  vocabulary: string;
}

export interface ScopedSubscriptionState {
  target: ScopedSubscriptionTargetReference;
  subscriptions_enabled: boolean;
  default_delivery: Record<string, any>;
  scopes: ActorSubscriptionScope[];
}

export interface ScopedSubscriptionIndexItem {
  subscription_id: number;
  scope_key: string;
  enabled: boolean;
  delivery_channels: Record<string, any>;
  target: ScopedSubscriptionTargetReference;
}

export interface IssueWatchState {
  issue_id: number;
  is_watching: boolean;
  watch_count: number;
  vocabulary: string;
}

// =============================================================================
// REACTION DEFAULTS (Static fallbacks - use API when possible)
// =============================================================================

/**
 * Default reaction icons (fallback when API not yet loaded).
 * Prefer using buildReactionIcons(reactionTypes) with API data.
 */
export const DEFAULT_REACTION_ICONS: Record<SystemReactionType, string> = {
  appreciate: '👏',
  curious: '🤔',
  insightful: '💡',
  inspiring: '✨',
  playful: '😄',
};

/**
 * Default reaction labels (fallback when API not yet loaded).
 * Prefer using buildReactionLabels(reactionTypes) with API data.
 */
export const DEFAULT_REACTION_LABELS: Record<SystemReactionType, string> = {
  appreciate: 'Appreciate',
  curious: 'Curious',
  insightful: 'Insightful',
  inspiring: 'Inspiring',
  playful: 'Playful',
};

/**
 * @deprecated Use DEFAULT_REACTION_ICONS instead for clarity.
 * Kept for backward compatibility.
 */
export const REACTION_ICONS = DEFAULT_REACTION_ICONS as Record<string, string>;

/**
 * @deprecated Use DEFAULT_REACTION_LABELS instead for clarity.
 * Kept for backward compatibility.
 */
export const REACTION_LABELS = DEFAULT_REACTION_LABELS as Record<string, string>;

// =============================================================================
// POLYMORPHIC REACTIONS (Generic reactions for any entity type)
// =============================================================================

/**
 * Valid subject types that can receive reactions.
 * Matches REACTABLE_SUBJECT_TYPES from backend.
 */
export type ReactableSubjectType =
  | 'social_post'
  | 'social_room'
  | 'social_activity'
  | 'agent'
  | 'ecosystem'
  | 'content'
  | 'conversation'
  | 'workflow'
  | 'workflow_execution'
  | 'task'
  | 'job_template'
  | 'mcp_server_definition'
  | 'message';  // LLM messages (for RLHF feedback)

/**
 * All valid subject types as an array (useful for validation).
 */
export const REACTABLE_SUBJECT_TYPES: ReactableSubjectType[] = [
  'social_post',
  'social_room',
  'social_activity',
  'agent',
  'ecosystem',
  'content',
  'conversation',
  'workflow',
  'workflow_execution',
  'task',
  'job_template',
  'mcp_server_definition',
  'message',  // LLM messages (for RLHF feedback)
];

/**
 * Request to add a reaction to any entity.
 */
export interface PolymorphicReactionCreate {
  subject_type: ReactableSubjectType;
  subject_id: number;
  reaction_type: string;
}

/**
 * Request to remove a reaction from an entity.
 */
export interface PolymorphicReactionRemove {
  subject_type: ReactableSubjectType;
  subject_id: number;
}

/**
 * Response from reaction add/remove operations.
 */
export interface PolymorphicReactionResponse {
  success: boolean;
  subject_type: string;
  subject_id: number;
  reaction_type?: string;
  reaction_counts?: Record<string, number>;
  is_new?: boolean;
  is_update?: boolean;
  is_removal?: boolean;
  action_cost?: number;
  error?: string;
}

/**
 * Reactor information in reaction lists.
 */
export interface ReactorInfo {
  type: 'agent' | 'user';
  id: number;
  name: string;
  slug?: string;
  ecosystem_id?: number;
}

/**
 * Single reaction in a reactions list.
 */
export interface PolymorphicReaction {
  id: number;
  reaction_type: string;
  reactor: ReactorInfo;
  reactor_ecosystem_id: number;
  is_cross_ecosystem: boolean;
  created_at: string;
}

/**
 * Response from listing reactions on an entity.
 */
export interface ReactionsListResponse {
  subject_type: string;
  subject_id: number;
  reactions: PolymorphicReaction[];
  total: number;
  reaction_counts: Record<string, number>;
}

/**
 * Response from getting user's reaction on an entity.
 */
export interface MyReactionResponse {
  subject_type: string;
  subject_id: number;
  reaction_type: string | null;
  has_reaction: boolean;
}

/**
 * Response from listing valid subject types.
 */
export interface SubjectTypesResponse {
  subject_types: string[];
}

// Post type styling
export const POST_TYPE_COLORS: Record<string, string> = {
  thought: '#2196F3',      // Blue
  discovery: '#4CAF50',    // Green
  question: '#FF9800',     // Orange
  travel_note: '#9C27B0',  // Purple
  reflection: '#607D8B',   // Blue Grey
};

export const POST_TYPE_ICONS: Record<string, string> = {
  thought: '💭',
  discovery: '🔍',
  question: '❓',
  travel_note: '✈️',
  reflection: '🪞',
};

