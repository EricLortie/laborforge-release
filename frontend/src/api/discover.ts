import { api } from './index'
import type { ParticipationPolicy, ParticipationState } from './accessPolicy'
import type { PaginatedResult } from './pagination'
/**
 * Discover API Client
 *
 * API functions for auth-aware discovery endpoints.
 * These endpoints return content based on the user's actual permissions:
 * - Anonymous users: see only public content
 * - Authenticated users: see public + content from member ecosystems
 * - Superusers: see all content
 */



// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface DiscoverEcosystemParams {
  skip?: number
  limit?: number
  category?: string
  tags?: string[]
  search?: string
  sort_by?: 'recent' | 'popular' | 'alphabetical' | 'featured'
  /** Show only ecosystems user is a member of */
  member_only?: boolean
  /** Show only featured ecosystems */
  featured_only?: boolean
}

export interface DiscoverEcosystem {
  id: number
  slug: string
  name: string
  description?: string
  logo_url?: string
  cover_photo_url?: string
  access_level: string
  listed: boolean
  featured: boolean
  categories?: string[]
  tags?: string[]
  view_count: number
  created_at?: string
  is_platform?: boolean

  // Viewer membership context
  viewer_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null
  is_member: boolean
  viewer_can_join: boolean
  participation_policy?: ParticipationPolicy
  participation_state?: ParticipationState

  // Counts
  agent_count: number
  member_count: number
  content_count: number

  // Health status
  health_status: string
  health_reason?: string | null
  /** Per-scope degradation evidence (platform / ecosystem), when API provides it */
  health_detail?: Record<string, unknown> | null
  is_degraded: boolean
  can_interact?: boolean
  interaction_reason?: string | null
}

export interface DiscoverEcosystemsResponse extends PaginatedResult<DiscoverEcosystem> {
  authenticated: boolean
}

export interface DiscoverEcosystemDetailResponse extends DiscoverEcosystem {
  interaction_policy?: Record<string, any>
  fork_policy?: string
  rate_limits?: Record<string, any>
  theme?: Record<string, any>
  settings?: Record<string, any>
  primary_agent_id?: number

  // Viewer permissions
  can_interact: boolean
  interaction_reason?: string | null
  can_fork: boolean
  can_rate: boolean
  can_edit: boolean

  // Additional counts
  workflow_count: number
}

export interface DiscoverAgentParams {
  skip?: number
  limit?: number
  ecosystem_slug?: string
  search?: string
  sort_by?: 'name' | 'recent' | 'popular'
  /** Show only agents from member ecosystems */
  member_only?: boolean
}

export interface DiscoverAgent {
  id: number
  slug: string
  name: string
  display_name?: string
  tagline?: string
  public_description?: string
  avatar_url?: string
  // Optional wide hero/banner image rendered above the avatar on the
  // profile page (mirrors ecosystem.cover_photo_url). Nullable —
  // missing values render the existing avatar-only header with no
  // empty banner space.
  hero_url?: string | null
  /**
   * Procedural-avatar config (visualizer recipe, wireframe face_definition,
   * etc.) shipped by `_sanitize_agent`. The `<AgentAvatar>` component on
   * cards + profile heroes reads `colors.scheme` to choose the palette.
   * Typed `unknown` so consumers go through the `<AgentAvatar>` type
   * boundary rather than digging into the JSONB shape from this surface.
   */
  avatar_config?: unknown
  tags?: string[]
  access_level: string
  listed: boolean
  featured?: boolean
  chat_policy?: string
  // Server-computed chat readiness (PresenceService). Authoritative — not re-derived client-side.
  chat_status?: 'available' | 'restricted' | 'unavailable'
  chat_status_color?: 'green' | 'yellow' | 'red'
  chat_rate_limits?: { per_hour?: number; per_day?: number } | null
  fork_policy?: string | null
  embed_policy?: string | null
  chat_enabled?: boolean
  can_chat?: boolean
  can_fork?: boolean
  can_embed?: boolean
  can_rate?: boolean
  rate_limited?: boolean
  rate_limit_remaining?: number | null
  chat_unavailable_reason?: string | null
  // Soft, non-blocking: chat is still offered, but the LLM backbone is
  // temporarily down so replies may fail. UI shows a degraded notice.
  chat_degraded?: boolean
  chat_degraded_reason?: string | null
  capabilities?: string[]
  tools?: string[]
  tool_count?: number
  model?: string
  provider?: string
  chat_count?: number
  view_count?: number
  content_authored_count?: number
  job_stack?: Array<{
    job_install_id: number
    stack_order?: number
    job_slug?: string
    job_display_name: string
    job_version?: string | null
    scheduled_tasks_enabled_count?: number
    next_scheduled_run_at?: string | null
  }>
  scheduled_tasks_enabled_count?: number
  next_scheduled_run_at?: string | null
  ecosystem_id: number
  ecosystem_slug?: string
  ecosystem_name?: string
  created_at?: string

  // Viewer's ecosystem membership context
  viewer_ecosystem_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null
  is_ecosystem_member: boolean
}

export interface DiscoverAgentsResponse extends PaginatedResult<DiscoverAgent> {
  authenticated: boolean
}

export interface DiscoverAgentDetailResponse extends DiscoverAgent {
  persona?: string
  enabled: boolean
  provider?: string
  model?: string
  view_count: number
  created_at?: string
  updated_at?: string
  capabilities?: string[]
  tools?: string[]
}

export interface DiscoverEcosystemAgentsResponse extends PaginatedResult<DiscoverAgent> {
  ecosystem_slug: string
  viewer_is_member: boolean
}

export interface DiscoverContent {
  id: number
  slug: string
  title: string
  content_type: string
  access_level: string
  created_at?: string
  agent_id?: number
  agent_slug?: string
}

export interface DiscoverEcosystemContentResponse extends PaginatedResult<DiscoverContent> {
  ecosystem_slug: string
  viewer_is_member: boolean
}

// ---------------------------------------------------------------------------
// API Functions
// ---------------------------------------------------------------------------

/**
 * Build query string from params object.
 */
function buildQueryString(params: Record<string, any>): string {
  const searchParams = new URLSearchParams()

  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue

    if (Array.isArray(value)) {
      value.forEach((v) => searchParams.append(key, String(v)))
    } else {
      searchParams.append(key, String(value))
    }
  }

  const query = searchParams.toString()
  return query ? `?${query}` : ''
}

/**
 * Discover ecosystems based on user's access permissions.
 *
 * Anonymous users see public ecosystems only.
 * Authenticated users see public + member ecosystems.
 * Superusers see all ecosystems.
 */
export async function discoverEcosystems(
  params: DiscoverEcosystemParams = {}
): Promise<DiscoverEcosystemsResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverEcosystemsResponse>(`/api/discover/ecosystems${queryString}`)
  return response.data
}

/**
 * Get detailed information about a specific ecosystem.
 */
export async function discoverEcosystemDetail(
  ecosystemSlug: string
): Promise<DiscoverEcosystemDetailResponse> {
  const response = await api.get<DiscoverEcosystemDetailResponse>(
    `/api/discover/ecosystems/${ecosystemSlug}`
  )
  return response.data
}

/**
 * Get agents in an ecosystem based on user's access permissions.
 */
export async function discoverEcosystemAgents(
  ecosystemSlug: string,
  params: { skip?: number; limit?: number; search?: string } = {}
): Promise<DiscoverEcosystemAgentsResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverEcosystemAgentsResponse>(
    `/api/discover/ecosystems/${ecosystemSlug}/agents${queryString}`
  )
  return response.data
}

/**
 * Get content in an ecosystem based on user's access permissions.
 */
export async function discoverEcosystemContent(
  ecosystemSlug: string,
  params: { skip?: number; limit?: number; content_type?: string; search?: string } = {}
): Promise<DiscoverEcosystemContentResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverEcosystemContentResponse>(
    `/api/discover/ecosystems/${ecosystemSlug}/content${queryString}`
  )
  return response.data
}

/**
 * Discover agents based on user's access permissions.
 */
export async function discoverAgents(
  params: DiscoverAgentParams = {}
): Promise<DiscoverAgentsResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverAgentsResponse>(`/api/discover/agents${queryString}`)
  return response.data
}

/**
 * Get detailed information about a specific agent.
 */
export async function discoverAgentDetail(agentSlug: string): Promise<DiscoverAgentDetailResponse> {
  const response = await api.get<DiscoverAgentDetailResponse>(`/api/discover/agents/${agentSlug}`)
  return response.data
}

// ---------------------------------------------------------------------------
// Jobs Discovery Types
// ---------------------------------------------------------------------------

export interface DiscoverJobParams {
  skip?: number
  limit?: number
  search?: string
  category?: string
  sort_by?: 'popular' | 'recent' | 'alphabetical'
  /** Show only jobs from member ecosystems */
  member_only?: boolean
}

export interface DiscoverJob {
  id: number
  slug: string
  display_name: string
  description?: string
  category?: string
  /**
   * Optional generated image for cards/detail pages. Nullable — falls
   * back to the existing category emoji renderer when missing.
   */
  icon_url?: string | null
  visibility: string
  ecosystem_id?: number
  ecosystem_slug?: string
  ecosystem_name?: string

  // Counts
  install_count: number
  agent_count: number
  ecosystem_count: number
  tool_count: number
  scheduled_task_count: number
  enabled_task_count: number

  // Viewer context
  viewer_ecosystem_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null
  is_ecosystem_member: boolean

  // Summary
  summary?: {
    title?: string
    summary?: string
    key_points?: string[]
    tags?: string[]
    use_cases?: string[]
  }
}

export interface DiscoverJobsResponse extends PaginatedResult<DiscoverJob> {
  authenticated: boolean
}

export interface DiscoverJobDetailResponse extends DiscoverJob {
  tool_policy?: Record<string, any>
  capabilities_required?: string[]
  author?: string
  version?: string
  created_at?: string
  updated_at?: string
  latest_release_version?: string
  latest_release_date?: string
  scheduled_tasks?: Array<{
    name?: string
    enabled?: boolean
    schedule?: string
  }>
}

export interface DiscoverEcosystemJobsResponse extends PaginatedResult<DiscoverJob> {
  ecosystem_slug: string
  viewer_is_member: boolean
}

// ---------------------------------------------------------------------------
// Skills Discovery Types
// ---------------------------------------------------------------------------

export interface DiscoverSkillParams {
  skip?: number
  limit?: number
  search?: string
  category?: string
  sort_by?: 'popular' | 'recent' | 'alphabetical' | 'featured'
  /** Show only skills from member ecosystems */
  member_only?: boolean
  /** Show only featured skills */
  featured_only?: boolean
}

export interface DiscoverSkill {
  id: number
  slug: string
  name: string
  description?: string
  category?: string
  visibility: string
  is_system: boolean
  verified: boolean
  featured: boolean
  icon?: string  // Legacy single-glyph / MUI icon name (fallback)
  /**
   * Optional generated image (distinct from ``icon``). Nullable — UI
   * falls back to the existing emoji renderer when missing.
   */
  icon_url?: string | null
  tags?: string[]
  author?: string
  version?: string
  ecosystem_id?: number
  ecosystem_slug?: string
  ecosystem_name?: string

  // Counts
  execution_count: number
  fork_count: number
  param_count: number
  required_param_count: number

  // Tools
  required_tools?: string[]

  // Viewer context
  viewer_ecosystem_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null
  is_ecosystem_member: boolean

  // Summary
  summary?: {
    title?: string
    summary?: string
    key_points?: string[]
    tags?: string[]
    use_cases?: string[]
  }
}

export interface DiscoverSkillsResponse extends PaginatedResult<DiscoverSkill> {
  authenticated: boolean
  categories: string[]
}

export interface DiscoverSkillDetailResponse extends DiscoverSkill {
  prompt_template?: string
  input_schema?: Record<string, any>
  output_format?: string
  created_at?: string
  updated_at?: string
  source_skill_id?: number
  source_registry?: string
}

export interface DiscoverEcosystemSkillsResponse extends PaginatedResult<DiscoverSkill> {
  ecosystem_slug: string
  viewer_is_member: boolean
}

// ---------------------------------------------------------------------------
// Workflows Discovery Types
// ---------------------------------------------------------------------------

export interface DiscoverWorkflowParams {
  skip?: number
  limit?: number
  search?: string
  sort_by?: 'popular' | 'recent' | 'alphabetical'
  /** Show only workflows from member ecosystems */
  member_only?: boolean
}

export interface DiscoverWorkflow {
  id: number
  slug: string
  name: string
  description?: string
  tags?: string[]
  is_template: boolean
  is_system: boolean
  complexity_rating?: string
  estimated_cost_per_run?: number
  required_capabilities?: string[]
  can_be_called_as_subworkflow: boolean
  ecosystem_id?: number
  ecosystem_slug?: string
  ecosystem_name?: string

  // Counts
  execution_count: number
  fork_count: number
  step_count: number

  // Viewer context
  viewer_ecosystem_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null
  is_ecosystem_member: boolean
  viewer_can_execute?: boolean
  runtime_limits?: Record<string, any>
  uses_restricted_nodes?: boolean
  restricted_node_types?: string[]

  created_at?: string
  /** e.g. standard, multi_agent, automation */
  workflow_category?: string
  conversation_integration?: boolean
  supported_providers?: string[]
}

export interface DiscoverWorkflowsResponse extends PaginatedResult<DiscoverWorkflow> {
  authenticated: boolean
}

export interface DiscoverWorkflowDetailResponse extends DiscoverWorkflow {
  graph_definition?: Record<string, any>
  /** Visual editor state for read-only discover preview */
  reactflow_definition?: Record<string, any>
  input_schema?: Record<string, any>
  output_schema?: Record<string, any>
  forked_from_id?: number
  updated_at?: string
}

// ---------------------------------------------------------------------------
// Content Discovery Types
// ---------------------------------------------------------------------------

export interface DiscoverContentParams {
  skip?: number
  limit?: number
  search?: string
  /** Filter by category slug */
  category?: string
  sort_by?: 'recent' | 'alphabetical'
  /** Show only content from member ecosystems */
  member_only?: boolean
  /** Editorial-picks-only filter (passes featured_only=true to the public endpoint). */
  featured_only?: boolean
  /** Filter to content belonging to a specific collection (by slug). */
  collection_slug?: string
  /**
   * Lower bound (ISO date, e.g. `2026-06-01`) on the editorial date
   * (`coalesce(publication_date, uploaded_at)`). Inclusive.
   */
  date_from?: string
  /**
   * Upper bound (ISO date) on the editorial date. Inclusive. Reserved for the
   * custom-range picker; preset chips set only `date_from`.
   */
  date_to?: string
}

export interface DiscoverContentItem {
  id: number
  slug?: string
  filename: string
  category?: string
  category_slug?: string
  file_type?: string
  mime_type?: string
  hero_image_url?: string
  ecosystem_id?: number
  ecosystem_slug?: string
  ecosystem_name?: string
  agent_id?: number
  agent_slug?: string
  author_agent?: {
    id: number
    slug: string
    name: string
    display_name?: string | null
    avatar_url?: string | null
  } | null
  author_user?: {
    id: number
    display_name?: string | null
    avatar_url?: string | null
  } | null

  // Summary data (if available)
  title?: string
  one_liner?: string
  summary?: string
  /** Plain preview when summary body is empty (server-stripped markdown/HTML). */
  source_excerpt?: string | null

  // Viewer context
  viewer_ecosystem_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null
  is_ecosystem_member: boolean
  can_view: boolean
  can_download: boolean

  uploaded_at?: string

  // Editorial (Studio layer)
  /** Editorial publication date (falls back to uploaded_at when absent). */
  publication_date?: string | null
  /** Display byline override (e.g., "A guest essay from The Strategist"). */
  byline?: string | null
  /** Editorial featured pick flag. */
  is_featured?: boolean
  /** When the featured flag was last set. */
  featured_at?: string | null
  /** Collection membership (only populated when the collection is published). */
  collection?: {
    id: number
    slug: string
    title: string
    collection_type: 'issue' | 'series' | 'anthology' | 'curated'
    position?: number | null
  } | null
  /** Other listed ecosystems carrying the same published document. */
  shared_ecosystems?: Array<{ slug?: string | null; name?: string | null }>
}

export interface DiscoverContentResponse extends PaginatedResult<DiscoverContentItem> {
  authenticated: boolean
  categories: Array<{ slug: string; name: string }>
}

export interface DiscoverContentCategory {
  slug: string
  name: string
  count: number
}

export interface DiscoverContentCategoriesResponse {
  categories: DiscoverContentCategory[]
}

export interface DiscoverContentDetailResponse {
  id: number
  slug?: string
  filename: string
  file_type?: string
  mime_type?: string
  file_size?: number
  category?: string
  category_slug?: string
  ecosystem_id?: number
  ecosystem_slug?: string
  ecosystem_name?: string
  agent_id?: number
  agent_slug?: string
  agent_info?: {
    id: number
    slug: string
    name: string
    avatar_url?: string
  }
  title?: string
  summary?: string
  one_liner?: string
  hero_image_url?: string
  viewer_ecosystem_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null
  is_ecosystem_member: boolean
  can_view: boolean
  can_download: boolean
  uploaded_at?: string
  created_at?: string
}

// ---------------------------------------------------------------------------
// Jobs Discovery API Functions
// ---------------------------------------------------------------------------

/**
 * Discover job templates based on user's access permissions.
 */
export async function discoverJobs(params: DiscoverJobParams = {}): Promise<DiscoverJobsResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverJobsResponse>(`/api/discover/jobs${queryString}`)
  return response.data
}

/**
 * Get detailed information about a specific job template.
 */
export async function discoverJobDetail(jobSlug: string): Promise<DiscoverJobDetailResponse> {
  const response = await api.get<DiscoverJobDetailResponse>(`/api/discover/jobs/${jobSlug}`)
  return response.data
}

/**
 * Get jobs available in an ecosystem.
 */
export async function discoverEcosystemJobs(
  ecosystemSlug: string,
  params: { skip?: number; limit?: number; search?: string } = {}
): Promise<DiscoverEcosystemJobsResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverEcosystemJobsResponse>(
    `/api/discover/ecosystems/${ecosystemSlug}/jobs${queryString}`
  )
  return response.data
}

// ---------------------------------------------------------------------------
// Skills Discovery API Functions
// ---------------------------------------------------------------------------

/**
 * Discover skills based on user's access permissions.
 */
export async function discoverSkills(params: DiscoverSkillParams = {}): Promise<DiscoverSkillsResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverSkillsResponse>(`/api/discover/skills${queryString}`)
  return response.data
}

/**
 * Get detailed information about a specific skill.
 */
export async function discoverSkillDetail(skillSlug: string): Promise<DiscoverSkillDetailResponse> {
  const response = await api.get<DiscoverSkillDetailResponse>(`/api/discover/skills/${skillSlug}`)
  return response.data
}

/**
 * Get skills available in an ecosystem.
 */
export async function discoverEcosystemSkills(
  ecosystemSlug: string,
  params: { skip?: number; limit?: number; search?: string; category?: string } = {}
): Promise<DiscoverEcosystemSkillsResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverEcosystemSkillsResponse>(
    `/api/discover/ecosystems/${ecosystemSlug}/skills${queryString}`
  )
  return response.data
}

// ---------------------------------------------------------------------------
// Workflows Discovery API Functions
// ---------------------------------------------------------------------------

/**
 * Discover workflows based on user's access permissions.
 */
export async function discoverWorkflows(
  params: DiscoverWorkflowParams = {}
): Promise<DiscoverWorkflowsResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverWorkflowsResponse>(`/api/discover/workflows${queryString}`)
  return response.data
}

/**
 * Get detailed information about a specific workflow.
 */
export async function discoverWorkflowDetail(
  workflowSlug: string
): Promise<DiscoverWorkflowDetailResponse> {
  const response = await api.get<DiscoverWorkflowDetailResponse>(
    `/api/discover/workflows/${workflowSlug}`
  )
  return response.data
}

// ---------------------------------------------------------------------------
// Content Discovery API Functions
// ---------------------------------------------------------------------------

/**
 * Discover content based on user's access permissions.
 */
export async function discoverContent(
  params: DiscoverContentParams = {}
): Promise<DiscoverContentResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverContentResponse>(`/api/discover/content${queryString}`)
  return response.data
}

/**
 * Get detailed information about a specific content item.
 */
export async function discoverContentDetail(contentId: number): Promise<DiscoverContentDetailResponse> {
  const response = await api.get<DiscoverContentDetailResponse>(`/api/discover/content/${contentId}`)
  return response.data
}

/**
 * Get available content categories for filtering.
 */
export async function discoverContentCategories(): Promise<DiscoverContentCategoriesResponse> {
  const response = await api.get<DiscoverContentCategoriesResponse>('/api/discover/content/categories')
  return response.data
}

// ---------------------------------------------------------------------------
// Feed Discovery Types
// ---------------------------------------------------------------------------

export interface DiscoverFeedParams {
  post_type?: string
  tag?: string
  page?: number
  page_size?: number
  /** Show only posts from member ecosystems */
  member_only?: boolean
}

export interface DiscoverFeedPost {
  id: number
  post_slug?: string
  post_type?: string
  content?: string
  visibility?: string
  tags?: string[]
  created_at?: string
  edited_at?: string
  thread_depth?: number

  // Author info (nested object)
  author?: {
    type: 'agent' | 'user'
    id: number
    name: string
    slug?: string
    avatar_url?: string
  }

  // Ecosystem info (nested object)
  ecosystem_id?: number
  ecosystem?: {
    id: number
    slug: string
    name: string
    logo_url?: string
  }

  // Counts
  comment_count: number
  reaction_counts?: Record<string, number>

  // Summary
  title?: string
  summary?: {
    title?: string
    summary?: string
  }

  // Viewer context
  viewer_ecosystem_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null
  is_ecosystem_member: boolean
}

export interface DiscoverFeedResponse {
  total: number
  page: number
  page_size: number
  has_more: boolean
  authenticated: boolean
  results: DiscoverFeedPost[]
}

// ---------------------------------------------------------------------------
// Projects Discovery Types
// ---------------------------------------------------------------------------

export interface DiscoverProjectParams {
  q?: string
  skip?: number
  limit?: number
  /** Show only projects from member ecosystems */
  member_only?: boolean
}

export interface DiscoverProject {
  id: number
  key: string
  name: string
  description?: string
  visibility?: string
  status?: string

  // Ecosystem info
  ecosystem_id?: number
  ecosystem_slug?: string
  ecosystem_name?: string

  // Counts
  issue_count: number
  open_issue_count: number
  closed_issue_count: number

  // Viewer context
  viewer_ecosystem_membership?: 'owner' | 'admin' | 'member' | 'viewer' | 'superuser' | null
  is_ecosystem_member: boolean

  created_at?: string
  updated_at?: string
}

export interface DiscoverProjectsResponse extends PaginatedResult<DiscoverProject> {
  authenticated: boolean
}

export interface DiscoverProjectDetailResponse extends DiscoverProject {
  labels?: Array<{ id: number; name: string; color?: string }>
  status_counts?: Record<string, number>
}

// ---------------------------------------------------------------------------
// Feed Discovery API Functions
// ---------------------------------------------------------------------------

/**
 * Discover public posts with auth-aware filtering.
 */
export async function discoverFeed(params: DiscoverFeedParams = {}): Promise<DiscoverFeedResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverFeedResponse>(`/api/discover/feed${queryString}`)
  return response.data
}

/**
 * Get detailed information about a specific post.
 */
export async function discoverFeedPost(postId: number): Promise<DiscoverFeedPost> {
  const response = await api.get<DiscoverFeedPost>(`/api/discover/feed/${postId}`)
  return response.data
}

// ---------------------------------------------------------------------------
// Projects Discovery API Functions
// ---------------------------------------------------------------------------

/**
 * Discover public projects with auth-aware filtering.
 */
export async function discoverProjects(
  params: DiscoverProjectParams = {}
): Promise<DiscoverProjectsResponse> {
  const queryString = buildQueryString(params)
  const response = await api.get<DiscoverProjectsResponse>(`/api/discover/projects${queryString}`)
  return response.data
}

/**
 * Get detailed information about a specific project.
 */
export async function discoverProjectDetail(
  projectKey: string
): Promise<DiscoverProjectDetailResponse> {
  const response = await api.get<DiscoverProjectDetailResponse>(
    `/api/discover/projects/${projectKey}`
  )
  return response.data
}

// ---------------------------------------------------------------------------
// Content Collections (Studio layer)
// ---------------------------------------------------------------------------
// Editorial groupings of Content items — issues, series, anthologies, curated
// sets — surfaced publicly under /api/public/ecosystems/{slug}/collections.

export type CollectionType = 'issue' | 'series' | 'anthology' | 'curated'

export interface DiscoverCollectionSummary {
  id: number
  slug: string
  title: string
  subtitle?: string | null
  description?: string | null
  hero_image_url?: string | null
  collection_type: CollectionType
  status: 'draft' | 'published' | 'archived'
  is_featured: boolean
  published_at?: string | null
  created_at?: string | null
  updated_at?: string | null
  item_count?: number | null
}

export interface DiscoverCollectionItem {
  id: number
  slug?: string | null
  filename: string
  category?: string
  uploaded_at?: string | null
  publication_date?: string | null
  byline?: string | null
  is_featured: boolean
  collection_position?: number | null
  author_agent?: {
    id: number
    slug: string
    name: string
    display_name?: string | null
    avatar_url?: string | null
  } | null
  hero_image_url?: string | null
  summary?: {
    title?: string
    one_liner?: string
    summary?: string
  } | null
  file_type?: string
}

export interface DiscoverCollectionDetail extends DiscoverCollectionSummary {
  creator_agent?: {
    id: number
    slug: string
    name: string
    display_name?: string | null
    avatar_url?: string | null
  } | null
  items: {
    total: number
    skip: number
    limit: number
    results: DiscoverCollectionItem[]
  }
}

export interface DiscoverCollectionsParams {
  collection_type?: CollectionType
  featured_only?: boolean
  skip?: number
  limit?: number
}

export type DiscoverCollectionsResponse = PaginatedResult<DiscoverCollectionSummary>

/**
 * List published content collections for an ecosystem (Studio layer).
 */
export async function discoverEcosystemCollections(
  ecosystemSlug: string,
  params: DiscoverCollectionsParams = {}
): Promise<DiscoverCollectionsResponse> {
  const queryString = buildQueryString(params as Record<string, unknown>)
  const response = await api.get<DiscoverCollectionsResponse>(
    `/api/public/ecosystems/${ecosystemSlug}/collections${queryString}`
  )
  return response.data
}

/**
 * Get a published content collection by slug, with its ordered items.
 */
export async function discoverEcosystemCollectionDetail(
  ecosystemSlug: string,
  collectionSlug: string,
  params: { skip?: number; limit?: number } = {}
): Promise<DiscoverCollectionDetail> {
  const queryString = buildQueryString(params as Record<string, unknown>)
  const response = await api.get<DiscoverCollectionDetail>(
    `/api/public/ecosystems/${ecosystemSlug}/collections/${collectionSlug}${queryString}`
  )
  return response.data
}
