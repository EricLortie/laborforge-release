import axios, { type AxiosRequestConfig } from 'axios'
import { ingestLiveViewEvent } from '../stores/viewportStore'
import type {
  OAuth2Client,
  OAuth2ClientCreate,
  OAuth2ClientResponse,
  OAuth2ClientUpdate,
  OAuth2HealthCheck,
  OAuth2TokenResponse,
  OAuth2UserInfo,
  SummaryRead,
} from '../types'
import type { DiagnosticReport } from '../types/conversationDiagnostics'
import type { EcosystemDashboardData, PlatformDashboardData } from '../features/dashboard/hooks/useDashboardData'
import type { AgentJobAssignmentRead, AgentJobAssignmentUpsert, JobInstallRead, JobTemplateRead } from '../types/jobs'
import type { ContextualArtifactsResponse } from '../types/artifacts'
import type { ElicitationRequest, MCPInitializeRequest, MCPInitializeResponse, MCPRoot, MCPSession, MCPTask, MCPTaskState, MCPToolCallRequest, MCPToolCallResponse, MCPToolDefinition, SamplingRequest, SamplingResult } from '../types/mcp'
import { logError } from '../utils/errorHandling'

// ============================================================================
// API CONFIGURATION
// ============================================================================

const getBaseURL = () => {
  // Use environment variable if available (for dev/prod consistency)
  const envApiUrl = import.meta.env.VITE_API_URL
  if (envApiUrl) {
    // Remove /api suffix if present, as it's added in individual calls
    const baseURL = envApiUrl.replace(/\/api\/?$/, '')
    return baseURL
  }
  
  // Fallback to dynamic detection
  const protocol = window.location.protocol
  const hostname = window.location.hostname
  const port = window.location.port
  
  // Use the same domain as the frontend (nginx proxy)
  // This ensures HTTPS is used when the frontend is accessed via HTTPS
  const baseURL = `${protocol}//${hostname}${port ? `:${port}` : ''}`
  return baseURL
}

const api = axios.create({
  baseURL: getBaseURL(),
  timeout: 30000,
  // Cookie-based browser sessions (HttpOnly) require credentials so cookies persist and are sent.
  withCredentials: true,
})

export { api }

// Optional debug logging (off by default)
const DEBUG_API = import.meta.env.VITE_DEBUG_API === 'true'
const debugLog = (...args: any[]) => {
  if (DEBUG_API) console.log(...args)
}
const debugWarn = (...args: any[]) => {
  if (DEBUG_API) console.warn(...args)
}

// Request interceptor to inject ecosystem ID
const injectEcosystemId = (config: any) => {
  // Try to get ecosystem ID from the global context first, then fallback to localStorage
  let ecosystemId: string | null = null
  
  // Check if we're in a browser environment and can access the global function
  if (typeof window !== 'undefined') {
    const getter = (window as any).getCurrentEcosystemId
    if (typeof getter === 'function') {
      try {
        const currentId = getter()
        if (currentId) {
          ecosystemId = currentId.toString()
        }
      } catch {
        // Ignore - ecosystem header is optional in many contexts (e.g., public /discover routes)
      }
    }
  }
  
  // Fallback to localStorage if global function is not available
  if (!ecosystemId && typeof localStorage !== 'undefined') {
    ecosystemId = localStorage.getItem('ecosystemId')
  }
  
  // Axios may not always pre-create headers; ensure we can safely set ours
  config.headers = config.headers || {}
  if (ecosystemId) {
    config.headers['X-Ecosystem-ID'] = ecosystemId
  }
  return config
}

// Note: Auth tokens are now handled via httpOnly cookies (set by backend).
// The axios instance has `withCredentials: true` which automatically includes cookies.
// No localStorage token injection needed - this improves security by preventing XSS token theft.

api.interceptors.request.use(injectEcosystemId)

// Request interceptor to echo the CSRF double-submit token.
// Prod enforces CSRF on cookie-authenticated mutations: the backend sets a
// JS-readable `csrf_token` cookie on safe requests and requires the same value
// back in an `X-CSRF-Token` header on POST/PUT/PATCH/DELETE (see
// modules/security/csrf_protection.py). Dev leaves CSRF off, so without this
// every authenticated mutation 403s on prod only.
const CSRF_COOKIE_NAME = 'csrf_token'
const CSRF_HEADER_NAME = 'X-CSRF-Token'
const CSRF_UNSAFE_METHODS = new Set(['post', 'put', 'patch', 'delete'])

const readCsrfCookie = (): string | null => {
  if (typeof document === 'undefined') return null
  const match = document.cookie.match(
    new RegExp('(?:^|; )' + CSRF_COOKIE_NAME + '=([^;]*)')
  )
  return match ? decodeURIComponent(match[1]) : null
}

const injectCsrfToken = (config: any) => {
  const method = (config.method || 'get').toLowerCase()
  if (CSRF_UNSAFE_METHODS.has(method)) {
    const token = readCsrfCookie()
    if (token) {
      config.headers = config.headers || {}
      config.headers[CSRF_HEADER_NAME] = token
    }
  }
  return config
}

api.interceptors.request.use(injectCsrfToken)

// ============================================================================
// BASIC API FUNCTIONS
// ============================================================================

export const getMetrics = () =>
  api.get<Metrics>('/api/metrics')

export const getRLHFSignals = () =>
  api.get<RLHFSignal[]>('/api/rlhf-signals')

// ============================================================================
// AGENTS API FUNCTIONS
// ============================================================================

export const getAgents = (opts?: { include_archived?: boolean }) =>
  api.get<AgentRead[]>('/api/agents', {
    params: {
      include_archived: opts?.include_archived ? true : false,
    },
  })

// Invoke a reflex Instinct with a typed input (one-off, no conversation).
// See docs/architecture/INSTINCTS.md.
export interface InstinctInvokeResult {
  ok: boolean
  kind: string | null
  slug: string
  output?: Record<string, any> | null
  error?: string | null
  latency_ms?: number | null
  tier?: string | null
  model?: string | null
  provider?: string | null
}

export const invokeInstinct = (
  slug: string,
  body: { input: Record<string, any>; labels?: string[]; tier?: string },
) =>
  // A reflex is one LLM call, but on a local background model (e.g. a small
  // reasoning model that "thinks" before emitting JSON) it can take well over
  // the api client's 30s default. Give it generous headroom so the one-off
  // panel doesn't surface a spurious timeout while the server is still working.
  api.post<InstinctInvokeResult>(`/api/agents/${slug}/instinct/invoke`, body, {
    timeout: 120000,
  })

export const getAgent = (id: number) =>
  api.get<AgentRead>(`/api/agents/${id}`, {
    headers: {
      'Cache-Control': 'no-cache, no-store, must-revalidate',
      'Pragma': 'no-cache',
      'Expires': '0'
    },
    params: {
      _t: Date.now() // Force fresh request with timestamp
    }
  })

export const getAgentBySlug = (slug: string) =>
  api.get<AgentRead>(`/api/agents/slug/${slug}`, {
    headers: {
      'Cache-Control': 'no-cache, no-store, must-revalidate',
      'Pragma': 'no-cache',
      'Expires': '0'
    },
    params: {
      _t: Date.now() // Force fresh request with timestamp
    }
  })

// ============================================================================
// OPERATING MODES API FUNCTIONS (Capability A / A9 read surface)
// ============================================================================

export interface OperatingModeRead {
  id: number
  slug: string
  display_name: string
  description?: string | null
  category?: string | null
  enforcement: 'strict' | 'advisory' | string
  visibility?: string | null
  assignability?: string | null
  owner_ecosystem_id: number | null
  is_system: boolean
  is_published: boolean
  icon_url?: string | null
  prompt_addition?: string | null
  tool_policy: { allowed_tools?: string[] } & Record<string, unknown>
  capability_policy?: Record<string, unknown>
  job_policy?: Record<string, unknown>
  workflow_policy?: Record<string, unknown>
  skill_slugs?: string[]
  model_tier?: string | null
  allowed_tool_count: number
  created_at?: string | null
  updated_at?: string | null
}

export interface OperatingModesListResponse {
  operating_modes: OperatingModeRead[]
  total: number
}

export const getOperatingModes = () =>
  api.get<OperatingModesListResponse>('/api/operating-modes')

export const getOperatingModeBySlug = (slug: string) =>
  api.get<OperatingModeRead>(`/api/operating-modes/${slug}`)

export interface OperatingModeSetResult {
  success: boolean
  mode_slug?: string | null
  message: string
}

// Set (or, with null, clear) the active operating mode on a conversation.
// Applies from the agent's next turn (PUT /api/conversations/{slug}/operating-mode).
export const setConversationOperatingMode = (slug: string, modeSlug: string | null) =>
  api.put<OperatingModeSetResult>(`/api/conversations/${slug}/operating-mode`, {
    mode_slug: modeSlug,
  })

// ============================================================================
// AGENT MODALITIES / START EXPERIENCE (chat UX Phase 3/4)
// ============================================================================

export type StartExperience = 'text' | 'launchpad'

export interface AgentModality {
  key: string
  label: string
  icon: string
  description: string
  enabled: boolean
  reason?: string | null
  operating_mode?: string | null
  presentation_mode?: string | null
  surface_verified: boolean
  /** True when this is a conversation start mode a person picks (chat / voice /
   *  image / video), vs a capability the agent exercises within a chat. The
   *  launchpad surfaces only start modes. */
  start_mode?: boolean
  /** Viewer gating from the public endpoint: true = locked for this viewer
   *  (outside the agent's public-modality policy). Absent/false on authed. */
  requires_auth?: boolean
}

export interface AgentModalitiesResponse {
  agent_id: number
  start_experience: StartExperience | string
  modalities: AgentModality[]
}

// Effective user-facing modalities for an agent (capability ∩ runnable tool
// surface ∩ optional active mode). Pass a conversation slug to narrow by its mode.
export const getAgentModalities = (agentId: number, conversationSlug?: string) =>
  api.get<AgentModalitiesResponse>(`/api/agents/${agentId}/modalities`, {
    params: conversationSlug ? { conversation_slug: conversationSlug } : undefined,
  })

// Public, viewer-gated modalities (anonymous-safe) — drives the launchpad on the
// logged-out discover chat. Modes outside the agent's public policy come back
// with requires_auth=true so the UI can show them locked rather than hidden.
export const getPublicAgentModalities = (agentSlug: string) =>
  api.get<AgentModalitiesResponse>(`/api/discover/agents/${agentSlug}/modalities`)

export interface AgentAvailableModesResponse {
  agent_id: number
  default_mode: string | null
  modes: OperatingModeRead[]
  total: number
}

// Operating modes the agent is permitted to enter (filtered by its mode_policy).
export const getAgentAvailableModes = (agentId: number, includeSystem = true) =>
  api.get<AgentAvailableModesResponse>(`/api/agents/${agentId}/available-modes`, {
    params: { include_system: includeSystem },
  })

export interface AgentContextInfo {
  agent_id: number
  provider: string
  model: string
  model_context_limit: number
  max_output?: number
  source: string
}

export const getAgentContextInfo = (agentId: number) =>
  api.get<AgentContextInfo>(`/api/agents/${agentId}/context-info`)

export const createAgent = (data: AgentCreate) =>
  api.post<AgentRead>('/api/agents', data)

export const updateAgent = (id: number, data: AgentUpdate) =>
  api.put<AgentRead>(`/api/agents/${id}`, data)

export const updateAgentBySlug = (slug: string, data: AgentUpdate) => {
  debugLog('updateAgentBySlug:', { slug, data })
  return api.put<AgentRead>(`/api/agents/slug/${slug}`, data)
}

export const deleteAgent = (id: number) =>
  api.delete<void>(`/api/agents/${id}`)

export const toggleAgent = (id: number) =>
  api.post<void>(`/api/agents/${id}/toggle`)

export const flagAgentForArchiving = (
  agentId: number,
  body: { days_until_expiration: number; restrictions?: Record<string, any> }
) =>
  api.post<AgentRead>(`/api/agents/${agentId}/lifecycle/flag-archiving`, body)

export const extendAgentLifespan = (agentId: number, body: { additional_days: number }) =>
  api.post<AgentRead>(`/api/agents/${agentId}/lifecycle/extend`, body)

export const cancelAgentArchiving = (agentId: number) =>
  api.post<AgentRead>(`/api/agents/${agentId}/lifecycle/cancel-archiving`)

export const archiveAgentNow = (agentId: number) =>
  api.post<AgentRead>(`/api/agents/${agentId}/lifecycle/archive`)

export const forkAgent = (agentId: number, body: Record<string, any>) =>
  api.post<AgentRead>(`/api/agents/${agentId}/fork`, body)

export const downloadAgentTemplate = async () => {
  const response = await api.get('/api/agents/template', {
    responseType: 'blob',
  })
  const blob = new Blob([response.data], { type: 'application/x-yaml' })
  const url = window.URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = 'agent_template.yaml'
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  window.URL.revokeObjectURL(url)
}

// ============================================================================
// TASKS API FUNCTIONS
// ============================================================================

export const getTasks = () =>
  api.get<Task[]>('/api/tasks')

export const getTaskStatus = (taskId: string) =>
  api.get<Task>(`/api/tasks/${taskId}`)

export const getPendingApprovals = () =>
  api.get<Task[]>('/api/tasks/pending-approvals')

export const approveTask = (taskId: number) =>
  api.post<void>(`/api/tasks/${taskId}/approve`)

export const rejectTask = (taskId: number) =>
  api.post<void>(`/api/tasks/${taskId}/reject`)

export const createTask = (data: TaskCreate) =>
  api.post<Task>('/api/tasks', data)

export const deleteTaskById = (taskId: string) =>
  api.delete<void>(`/api/tasks/${taskId}`)

// ============================================================================
// MEMORY API FUNCTIONS
// ============================================================================



// ============================================================================
// AGENT MEMORIES API FUNCTIONS (NEW - AgentMemory with semantic search)
// ============================================================================

export interface AgentMemory {
  id: number
  memory_id: string
  ecosystem_id: number
  entity_type: string
  entity_id: number
  entity_name?: string
  category: string
  content: string
  structured_data?: Record<string, any>
  importance_score: number
  accessed_count: number
  last_accessed_at?: string
  created_at: string
  updated_at?: string
  source_conversation_id?: number
  source_message_id?: number
  resource_refs?: Record<string, any>
  display_name: string
}

export interface MemoryStats {
  total_memories: number
  by_category: Record<string, number>
  average_importance: number
  total_accesses: number
  old_memories_180d: number
  low_importance_count: number
  ecosystem_id?: number
}

export interface MemoryCreateRequest {
  entity_type: string
  entity_id: number
  category: string
  content: string
  importance?: number
  source_conversation_id?: number
}

export interface MemoryUpdateRequest {
  content?: string
  importance?: number
  category?: string
}

export interface MemorySearchRequest {
  query: string
  entity_type?: string
  entity_id?: number
  category?: string
  limit?: number
}

export interface MemorySearchResult {
  id: string
  text: string
  data?: Record<string, any>
  score: number
  importance: number
  created_at: string
  accessed_count: number
}

export const getMemories = (params?: {
  entity_type?: string
  entity_id?: number
  category?: string
  min_importance?: number
  limit?: number
  offset?: number
  sort?: string
  order?: string
}) => api.get<AgentMemory[]>('/api/memories', { params })

export const getMemory = (memoryId: number) =>
  api.get<AgentMemory>(`/api/memories/${memoryId}`)

export const getMemoryStats = () =>
  api.get<MemoryStats>('/api/memories/stats')

export const getMemoryCategories = () =>
  api.get<{ categories: Array<{ value: string; label: string; description: string }> }>('/api/memories/categories')

export const getMemoryEntityTypes = () =>
  api.get<{ entity_types: Array<{ value: string; label: string; description: string }> }>('/api/memories/entity-types')

export const createMemory = (data: MemoryCreateRequest) =>
  api.post<AgentMemory>('/api/memories', data)

export const updateMemory = (memoryId: number, data: MemoryUpdateRequest) =>
  api.put<AgentMemory>(`/api/memories/${memoryId}`, data)

export const deleteMemory = (memoryId: number) =>
  api.delete<void>(`/api/memories/${memoryId}`)

export const searchMemories = (searchRequest: MemorySearchRequest) =>
  api.post<MemorySearchResult[]>('/api/memories/search', searchRequest)

export const extractMemories = (conversationId: number) =>
  api.post<{ status: string; conversation_id: number; memories_extracted: number; memory_ids: string[] }>(
    `/api/memories/extract/${conversationId}`
  )

export const pruneMemories = (params?: {
  age_days?: number
  importance_threshold?: number
  accessed_threshold?: number
}) => api.post<{ status: string; pruned: number; criteria: any }>('/api/memories/prune', null, { params })

export const getAgentMemoryCount = (agentId: number) =>
  api.get<{ agent_id: number; total: number; by_category: Record<string, number> }>(
    `/api/memories/agent/${agentId}/count`
  )

/**
 * Batched total-memory-count lookup. Returns `{ counts: { [agentId]: total } }`.
 *
 * The roster of agent ids is sent as a comma-separated query string (max 100
 * ids per request enforced server-side). Use this on list views that would
 * otherwise fire one /agent/{id}/count call per card — see
 * `docs/reports/FRONTEND_AUDIT_2026_06_04.md` finding #14.
 *
 * Agents the caller asked about that have no memories still appear in the
 * response with value 0, so consumers can render badges deterministically.
 */
export const getAgentMemoryCountsBatch = (agentIds: number[]) => {
  if (agentIds.length === 0) {
    return Promise.resolve({ data: { counts: {} as Record<number, number> } } as { data: { counts: Record<number, number> } })
  }
  return api.get<{ counts: Record<number, number> }>(`/api/memories/agents/counts`, {
    params: { agent_ids: agentIds.join(',') },
  })
}

export const getAgentRecentMemories = (agentId: number, limit?: number) =>
  api.get<AgentMemory[]>(`/api/memories/agent/${agentId}/recent`, { params: { limit } })


// ============================================================================
// RESOURCE MANAGEMENT / QUOTA API FUNCTIONS
// ============================================================================

export interface AgentQuotaResponse {
  agent_id: number
  agent_name: string
  ecosystem_id: number
  action_points_enabled: boolean
  current_action_points: number
  max_action_points: number
  regeneration_rate: number
  last_regeneration: string | null
  rate_limit_enabled: boolean
  actions_per_minute: number
  actions_per_hour: number
  actions_per_day: number
  actions_last_minute: number
  actions_last_hour: number
  actions_today: number
  quota_exhausted: boolean
  quota_exhausted_reason: string | null
  suspended: boolean
  suspension_reason: string | null
  actions_in_progress: number
  max_concurrent_actions: number
  autonomous_actions_remaining: number
}

export const getAgentQuota = (agentId: number) =>
  api.get<AgentQuotaResponse>(`/api/resource-management/quotas/${agentId}`)

export const getEcosystemQuotas = () =>
  api.get<AgentQuotaResponse[]>('/api/resource-management/quotas')

export const refillAgentQuota = (agentId: number, amount?: number, reason?: string) =>
  api.post<AgentQuotaResponse>(`/api/resource-management/quotas/${agentId}/refill`, { amount, reason })

export const suspendAgent = (agentId: number, reason?: string) =>
  api.post<{ status: string; agent_id: number; reason: string }>(
    `/api/resource-management/quotas/${agentId}/suspend`,
    null,
    { params: { reason: reason || 'Manual suspension' } }
  )

export const resumeAgent = (agentId: number) =>
  api.post<{ status: string; agent_id: number }>(
    `/api/resource-management/quotas/${agentId}/resume`
  )


// ============================================================================
// CONVERSATIONS API FUNCTIONS
// ============================================================================

export const createConversation = async (data: ConversationCreateRequest): Promise<Conversation> => {
  const response = await createTenantConversation(data)
  return response.data
}

export const createTenantConversation = async (
  data: ConversationCreateRequest,
  config?: AxiosRequestConfig
) => {
  const normalizedData: ConversationCreateRequest = {
    ...data,
    context: {
      ...(data.context || {}),
      audience: data.context?.audience || 'authenticated',
      transport: data.context?.transport || 'http+sse',
    },
  }
  return api.post('/api/conversations', normalizedData, config)
}

export const createPublicConversation = async (
  agentId: number,
  data: PublicConversationCreateRequest = {}
) => {
  const normalizedData: PublicConversationCreateRequest = {
    ...data,
    audience: data.audience || 'public',
    transport: data.transport || 'http+sse',
  }
  return api.post<PublicConversationCreateResponse>(`/api/public/agents/${agentId}/chat`, normalizedData)
}

// Pagination types
export interface PaginationMeta {
  page: number
  page_size: number
  total_items: number
  total_pages: number
  has_next: boolean
  has_previous: boolean
}

export interface PaginatedConversationsResponse {
  items: Conversation[]
  meta: PaginationMeta
}

export interface PaginatedConversationsParams {
  page?: number
  page_size?: number
  agent_id?: number
  status?: string
  conversation_type?: string
  search?: string
}

export const getConversationsListPaginated = async (
  params?: PaginatedConversationsParams
): Promise<PaginatedConversationsResponse> => {
  const response = await api.get<PaginatedConversationsResponse>(
    '/api/conversations/list/paginated',
    { params }
  )
  return response.data
}

export interface RecentConversationItem {
  id: number
  slug?: string | null
  title?: string | null
  agent_id?: number | null
  agent_name?: string | null
  ecosystem_id: number
  ecosystem_name?: string | null
  ecosystem_slug?: string | null
  last_activity_at?: string | null
  last_message_at?: string | null
  message_count: number
  conversation_type?: string | null
  status: string
  /** Earliest user message preview (server-truncated). */
  first_message?: string | null
  conversation_source?: string | null
  conversation_audience?: string | null
}

export interface RecentConversationsAcrossEcosystemsResponse {
  items: RecentConversationItem[]
  scope: 'member' | 'superuser'
  total_ecosystems: number
}

export const getRecentConversationsAcrossEcosystems = async (
  params?: { limit?: number }
): Promise<RecentConversationsAcrossEcosystemsResponse> => {
  const response = await api.get<RecentConversationsAcrossEcosystemsResponse>(
    '/api/conversations/recent-all',
    { params }
  )
  return response.data
}

export interface SocialRoomSummary {
  room_id?: number
  conversation_id: number
  ecosystem_id: number
  owner_ecosystem_id?: number | null
  title: string
  conversation_type: string
  orchestration_mode?: string | null
  supervisor_agent_id?: number | null
  message_count: number
  scope?: string | null
  featured?: boolean | null
  is_system_room?: boolean | null
  can_join?: boolean | null
  room: {
    slug: string
    kind?: string
    tags?: string[]
    display_name?: string | null
    description?: string | null
    is_social?: boolean
    is_public?: boolean
  }
  resource_refs?: any[]
  display_name?: string
}

export const getSocialRooms = async (params?: { q?: string; limit?: number }): Promise<SocialRoomSummary[]> => {
  try {
    const response = await api.get<SocialRoomSummary[]>('/api/conversations/rooms', { params })
    return response.data || []
  } catch (error) {
    console.error('Error fetching social rooms:', error)
    return []
  }
}

export const getConversationDetails = (slug: string, options?: { ecosystemId?: number }) =>
  api
    .get<ConversationDetailResponse>(`/api/conversations/${slug}/details`, {
      headers: options?.ecosystemId ? { 'X-Ecosystem-ID': options.ecosystemId.toString() } : undefined,
    })
    .then((r) => r.data)

export interface PublicConversationDetailsResponse {
  conversation_id: number
  slug?: string
  access_level: string
  agent_id?: number
  ecosystem_id?: number
  ended_at?: string | null
  session_status?: string | null
  ended_reason?: string | null
  end_summary?: string | null
  conversation_metadata?: Record<string, any>
  opening_pending: boolean
  messages: Array<{
    id: number
    role: string
    content: string
    sender?: string
    sender_type?: string
    created_at?: string | null
    message_metadata?: Record<string, any>
  }>
}

export const getPublicConversationDetails = (conversationId: number) =>
  api
    .get<PublicConversationDetailsResponse>(`/api/public/conversations/${conversationId}/details`)
    .then((r) => r.data)

export interface PublicBugIntakeAgentResponse {
  enabled: boolean
  chat_available?: boolean
  agent_id?: number
  agent_name?: string
  agent_slug?: string
  ecosystem_id?: number
  ecosystem_slug?: string | null
  agent_avatar_url?: string | null
  rate_limit_per_hour?: number
}

export const getPublicBugIntakeAgent = () =>
  api.get<PublicBugIntakeAgentResponse>('/api/public/bug-intake/agent').then((r) => r.data)

export const setConversationExecutionPause = (
  slug: string,
  body: { paused: boolean; reason?: string }
) =>
  api
    .put<{ conversation_id: number; execution_paused: boolean; execution_paused_reason?: string | null; status?: string }>(
      `/api/conversations/${slug}/execution-pause`,
      body
    )
    .then((r) => r.data)

export interface ConversationMessagesWindowResponse {
  items: Message[]
  total_count: number
  has_older: boolean
  has_newer: boolean
  oldest_message_id?: number | null
  newest_message_id?: number | null
}

export const getConversationMessagesWindow = (
  slug: string,
  params?: {
    limit?: number
    anchor_message_id?: number
    before_message_id?: number
    after_message_id?: number
  }
) =>
  api
    .get<ConversationMessagesWindowResponse>(`/api/conversations/${slug}/messages/window`, { params })
    .then((r) => r.data)

export const getConversationsByAgent = (agentId: number, params?: {
  limit?: number
  offset?: number
  status?: string
  /** Restrict to the caller's own conversations (used by chat resume). */
  mine?: boolean
}) =>
  api.get<Conversation[]>(`/api/conversations/by-agent/${agentId}`, { params }).then(r => r.data)

// ============================================================================
// MULTI-AGENT CONVERSATION API FUNCTIONS
// ============================================================================

export interface ConversationParticipant {
  id: number
  type: 'user' | 'agent'
  role: string
  name?: string
  persona?: string
  capabilities?: string[]
  provider?: string
  model?: string
  email?: string
}

export interface ConversationParticipantsResponse {
  conversation_id: number
  conversation_type: string
  orchestration_mode?: string
  participants: ConversationParticipant[]
  supervisor_agent_id?: number
  active_participant_id?: number
  active_participant_type?: string
}

export const getConversationParticipants = (slug: string) =>
  api.get<ConversationParticipantsResponse>(`/api/conversations/${slug}/participants`).then(r => r.data)

export interface ConversationShareRequest {
  visibility: 'unlisted' | 'authenticated' | 'public'
  expires_in_hours?: number
  password?: string
}

export interface ConversationShareResponse {
  visibility: string
  share_token?: string | null
  share_url?: string | null
  expires_at?: string | null
  requires_password: boolean
}

export const createConversationShare = (slug: string, payload: ConversationShareRequest) =>
  api.post<ConversationShareResponse>(`/api/conversations/${slug}/share`, payload).then(r => r.data)

export const revokeConversationShare = (slug: string) =>
  api.delete<void>(`/api/conversations/${slug}/share`)

export interface SharedConversationToolDetail {
  tool_name: string
  status?: string
  tool_input?: string
  tool_output?: string
}

export interface SharedConversationMessage {
  id: number
  sender: string
  role: string
  content: string
  /** Mirrors workspace message content_type (text, voice, image, …). Safe to expose; no URLs in this field. */
  content_type?: string
  created_at: string
  has_tool_usage?: boolean
  tools_used?: string[]
  has_reasoning?: boolean
  response_type?: string
  tool_usage_details?: SharedConversationToolDetail[]
  metadata?: Record<string, unknown>
  artifacts?: Array<{ type: string; data?: unknown }>
}

export interface SharedConversationResponse {
  conversation: Record<string, any>
  messages: SharedConversationMessage[]
  // Backward/forward compatibility:
  // - older API/clients used "visibility"
  // - newer API uses "access_level"
  visibility?: string
  access_level?: string
  requires_password: boolean
  agent?: {
    id: number | null
    slug: string | null
    name: string | null
  } | null
}

export const getSharedConversation = (token: string, password?: string) =>
  api.get<SharedConversationResponse>(`/api/public/conversations/${token}` , {
    params: password ? { password } : undefined
  }).then(r => r.data)

export const addConversationParticipant = (
  slug: string,
  participantId: number,
  participantType: 'user' | 'agent',
  role: string = 'participant'
) =>
  api.post<{success: boolean, conversation_id: number, participant_id: number, participant_type: string}>(
    `/api/conversations/${slug}/participants/add`,
    null,
    { params: { participant_id: participantId, participant_type: participantType, role } }
  ).then(r => r.data)

export const getLogEntries = (params?: {
  ecosystem_id?: number
  level?: string
  category?: string
  logger?: string
  error_category?: string
  severity?: string
  search_term?: string
  min_level?: number
  limit?: number
  offset?: number
  start_date?: string
  end_date?: string
}) => {
  // If ecosystem_id is provided, use tenant-specific endpoint
  if (params?.ecosystem_id) {
    const { ecosystem_id, ...queryParams } = params
    return api.get<{
      logs: Array<{
        log_id?: string
        id?: string
        timestamp: string
        level: number | string
        message: string
        category?: string
        error_type?: string
        severity?: string
        context?: Record<string, any>
      }>
      summary: {
        total_errors: number
        errors_by_category: Record<string, number>
        errors_by_severity: Record<string, number>
        errors_by_hour: Record<string, number>
        most_common_errors: Array<any>
        retryable_errors: number
        critical_errors: number
      }
      ecosystem_name: string
      total_count: number
    }>(`/api/logging/tenant/${ecosystem_id}/errors`, { params: queryParams })
  }
  
  // Fallback to legacy endpoint (returns stub)
  return api.get<{
    entries: Array<{
      id: string
      timestamp: string
      level: string
      message: string
      category?: string
      context?: Record<string, any>
    }>
    total: number
    has_more: boolean
  }>('/api/logs/entries', { params })
}

// ============================================================================
// LOGGING - DISTRIBUTED TRACING & RELATIONSHIPS
// ============================================================================

export const getSimilarIssues = (logId: string, params?: {
  limit?: number
  time_window_hours?: number
}) => {
  return api.get(`/api/logging/logs/${logId}/similar`, { params })
}

export const getRelatedLogs = (query: {
  user_id?: number
  agent_id?: number
  conversation_id?: number
  trace_id?: string
  error_type?: string
  operation_name?: string
  logger?: string
  category?: string
  time_window_hours?: number
  limit?: number
}) => {
  return api.post('/api/logging/logs/related', query)
}

export type LogExportFormat = 'markdown' | 'json'

/**
 * Export tenant logs as markdown or JSON for AI assistant analysis.
 * Downloads the file directly to the browser.
 */
export const exportTenantLogs = async (
  ecosystemId: number,
  format: LogExportFormat = 'markdown',
  params?: {
    start_date?: string
    end_date?: string
    error_category?: string
    category?: string
    logger?: string
    severity?: string
    min_level?: number
    limit?: number
  }
): Promise<void> => {
  try {
    const response = await api.get(`/api/logging/tenant/${ecosystemId}/export`, {
      params: { format, ...params },
      responseType: 'blob'
    })

    // Get filename from Content-Disposition header or generate one
    const contentDisposition = response.headers['content-disposition']
    let filename = `logs_ecosystem_${ecosystemId}.${format === 'json' ? 'json' : 'md'}`
    if (contentDisposition) {
      const match = contentDisposition.match(/filename="?([^";\n]+)"?/)
      if (match && match[1]) {
        filename = match[1]
      }
    }

    // Create blob and trigger download
    const blob = new Blob([response.data], {
      type: format === 'json' ? 'application/json' : 'text/markdown'
    })
    const url = window.URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
  } catch (error) {
    logError(error, { context: 'exportTenantLogs', ecosystemId, format })
    throw error
  }
}

export const getTrace = (traceId: string) => {
  return api.get(`/api/logging/traces/${traceId}`)
}

export const getMessages = async (
  slug: string,
  params?: { limit?: number; offset?: number }
): Promise<Message[]> => {
  const response = await api.get(`/api/conversations/${slug}/messages`, { params })
  return response.data
}

export const checkCanContinueConversation = async (slug: string): Promise<{
  can_continue: boolean
  conversation_id: number
  user_id: number
  is_superuser: boolean
  created_by_user_id: number
  can_continue_user_ids: number[]
}> => {
  const response = await api.get(`/api/conversations/${slug}/can-continue`)
  debugLog('checkCanContinueConversation response:', response.data)
  return response.data
}

export const cloneConversation = async (slug: string): Promise<{
  message: string
  new_conversation_slug: string
  original_conversation_slug: string
  message_count: number
  total_tokens: number
}> => {
  const response = await api.post(`/api/conversations/${slug}/clone`)
  return response.data
}

export const renameConversation = async (
  slug: string,
  title: string
): Promise<{ success: boolean; slug: string; title: string }> => {
  const response = await api.patch(`/api/conversations/${slug}`, { title })
  return response.data
}

/**
 * Delete a message and everything after it in a conversation — the server-side
 * half of edit-and-resend / regenerate, so the superseded tail doesn't survive
 * in the DB and reappear on reload. `includeTarget=false` keeps the target and
 * drops only later turns (regenerate the reply). `idOrSlug` accepts a slug or a
 * numeric conversation id (the route resolves either).
 */
export const truncateConversationFromMessage = async (
  idOrSlug: string,
  messageId: number,
  includeTarget = true
): Promise<{ success: boolean; deleted_count: number; conversation_slug: string }> => {
  const response = await api.post(
    `/api/conversations/${idOrSlug}/messages/${messageId}/truncate`,
    null,
    { params: { include_target: includeTarget } }
  )
  return response.data
}

export const sendMessage = async (
  slug: string,
  data: MessageCreateRequest
): Promise<Message> => {
  const response = await api.post<Message>(`/api/conversations/${slug}/messages`, data)
  return response.data
}

/** Best-effort error text from a failed fetch ``Response`` (JSON ``detail`` or body snippet). */
async function readFetchErrorDetail(response: Response): Promise<string> {
  const statusPart = `HTTP ${response.status}`
  try {
    const ct = response.headers.get('content-type') || ''
    if (ct.includes('application/json')) {
      const j: any = await response.json()
      if (typeof j?.detail === 'string') {
        return `${statusPart}: ${j.detail}`
      }
      if (Array.isArray(j?.detail)) {
        const msg = j.detail
          .map((x: any) => (typeof x === 'object' && x && typeof x.msg === 'string' ? x.msg : String(x)))
          .join('; ')
        if (msg) return `${statusPart}: ${msg}`
      }
      if (typeof j?.message === 'string') {
        return `${statusPart}: ${j.message}`
      }
    } else {
      const t = await response.text()
      if (t?.trim()) {
        return `${statusPart}: ${t.trim().slice(0, 800)}`
      }
    }
  } catch {
    // ignore body parse errors
  }
  return statusPart
}

/**
 * Shared SSE streaming core for conversation messages.
 *
 * One implementation of the abort/timeout wiring, fetch, reader loop, and
 * event switch that the authenticated and public streams previously
 * copy-pasted (and let drift). Request-level differences between the two
 * surfaces are explicit parameters, not divergent copies:
 * - authenticated: X-Ecosystem-ID header + credentials:'include' (cookie auth)
 * - public: anonymous by design -- no cookies, no ecosystem header
 */
const streamConversationSSE = async (
  url: string,
  data: MessageCreateRequest,
  cfg: {
    audience: 'authenticated' | 'public'
    headers?: Record<string, string>
    credentials?: RequestCredentials
    signal?: AbortSignal
  },
  onChunk: (chunk: any) => void,
  onError: (error: string) => void,
  onComplete: () => void,
  onToolUsage?: (toolUsage: any) => void,
  onMetadata?: (metadata: any) => void,
) => {
  // Declared outside the try block so the catch can read them to decide
  // whether an AbortError is a timeout vs a user-initiated cancel.
  let didTimeout = false
  let completed = false
  try {
    const payload: MessageCreateRequest = {
      ...data,
      metadata: {
        ...(data.metadata || {}),
        telemetry: {
          modality: (data.metadata as any)?.telemetry?.modality || 'text',
          surface: (data.metadata as any)?.telemetry?.surface || 'chat',
          audience: (data.metadata as any)?.telemetry?.audience || cfg.audience,
          transport: (data.metadata as any)?.telemetry?.transport || 'sse',
        },
      },
    }
    const controller = new AbortController()
    const externalSignal = cfg.signal
    if (externalSignal) {
      if (externalSignal.aborted) {
        controller.abort()
      } else {
        externalSignal.addEventListener('abort', () => controller.abort(), { once: true })
      }
    }
    const timeoutId = setTimeout(() => {
      didTimeout = true
      controller.abort()
    }, 600000) // 10 minutes timeout

    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(cfg.headers || {}),
      },
      body: JSON.stringify(payload),
      signal: controller.signal,
      ...(cfg.credentials ? { credentials: cfg.credentials } : {}),
    })

    clearTimeout(timeoutId)

    if (!response.ok) {
      const detail = await readFetchErrorDetail(response)
      throw new Error(detail)
    }

    const reader = response.body?.getReader()
    if (!reader) {
      throw new Error('No response body')
    }

    const decoder = new TextDecoder()
    let buffer = ''

    while (true) {
      const { done, value } = await reader.read()
      
      if (done) {
        if (!completed) {
          onComplete()
        }
        break
      }

      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          try {
            const data = JSON.parse(line.slice(6))
            
            // Debug log tool-related events only when enabled (reduces console spam)
            if (DEBUG_API && data && data.type && (data.type.includes('tool') || data.type === 'tool_usage_details' || data.type === 'tool_executing')) {
              debugLog('[SSE Parser] Received event:', { type: data.type, tool_name: data.tool_name || 'N/A' })
            }
            
            // Handle both 'content' and 'message' types (backend sends 'message')
            // Support delta chunks (is_delta: true) for token-by-token streaming
            if ((data.type === 'content' || data.type === 'message') && data.content) {
              // Pass the full data object so handler can check is_delta flag
              onChunk(data)
            } else if (data.type === 'provider_unavailable') {
              const providerName = data.provider || 'model provider'
              onError(
                `The selected ${providerName} is currently unavailable. Add credits or switch to an available model and try again.`
              )
              completed = true
              return
            } else if (data.type === 'rate_limited') {
              onError(data.error || 'The model is currently rate limited. Please try again shortly.')
              completed = true
              return
            } else if (data.type === 'quota_exhausted') {
              onError(data.error || 'This agent has exhausted its quota. Add credits or increase limits to continue.')
              completed = true
              return
            } else if (data.type === 'error') {
              // Must handle empty/null `error` — backend may emit { type: "error", error: null };
              // the old `&& data.error` check dropped those frames and left the stream without onError.
              const raw = (data as { error?: unknown; message?: unknown }).error
                ?? (data as { message?: unknown }).message
              const msg =
                typeof raw === 'string' && raw.trim()
                  ? raw
                  : raw != null && typeof raw === 'object'
                    ? JSON.stringify(raw)
                    : 'The server reported an error but did not include a message.'
              onError(msg)
              completed = true
              return
            } else if (data.type === 'tool_usage' && onToolUsage) {
              onToolUsage(data)
            } else if (
              data.type === 'summarization_started' ||
              data.type === 'summarization_completed' ||
              data.type === 'summarization_failed'
            ) {
              // Forward context reset summarization lifecycle events (UI needs to halt input).
              if (onMetadata) {
                onMetadata(data)
              }
            } else if (data.type === 'tool_executing') {
              // Forward tool executing event to the streaming handler
              debugLog('[SSE Parser] Received tool_executing event:', {
                tool_name: data.tool_name,
                message: data.message
              })
              // Forward tool_executing event
              if (onMetadata) {
                onMetadata(data)
              } else {
                debugWarn('[SSE Parser] onMetadata callback is not defined, cannot forward tool_executing')
              }
            } else if (data.type === 'tool_usage_details') {
              // Forward tool usage details to the streaming handler
              debugLog('[SSE Parser] Received tool_usage_details event:', {
                tool_name: data.tool_name,
                status: data.status,
                has_tool_output: !!data.tool_output
              })
              // Forward tool_usage_details event
              if (onMetadata) {
                onMetadata(data)
              } else {
                debugWarn('[SSE Parser] onMetadata callback is not defined, cannot forward tool_usage_details')
              }
            } else if (data.type === 'payment_gate') {
              // Pay-gate card. In v1's placeholder_only mode this is
              // informational ("this action would have cost X"); in
              // Phase 2 the card will offer Continue/Cancel buttons
              // that hit the acknowledge / cancel REST endpoints.
              debugLog('[SSE Parser] Received payment_gate event:', {
                tool_name: data.tool_name,
                amount_cents: data.amount_cents,
                currency_code: data.currency_code,
                placeholder_only: data.placeholder_only,
                request_id: data.request_id,
              })
              if (onMetadata) {
                onMetadata(data)
              } else {
                debugWarn('[SSE Parser] onMetadata callback is not defined, cannot forward payment_gate')
              }
            } else if (data.type === 'reasoning') {
              // Forward reasoning to the streaming handler
              // Forward reasoning event
              if (onMetadata) {
                onMetadata(data)
              }
            } else if (
              data.type === 'viewport_frame' ||
              data.type === 'agent_action' ||
              data.type === 'agent_state'
            ) {
              // Live agent view — route to the viewport store; also forward as
              // metadata for any generic consumers. Ingestion is best-effort
              // and must never break the operator's stream.
              try {
                ingestLiveViewEvent(data)
              } catch {
                /* non-fatal: live-view ingestion must never break the stream */
              }
              if (onMetadata) {
                onMetadata(data)
              }
            } else if (data.type === 'raw_response') {
              // Forward raw response to the streaming handler
              // Forward raw_response event
              if (onMetadata) {
                onMetadata(data)
              }
            } else if (data.type === 'audit_status') {
              if (onMetadata) {
                onMetadata(data)
              }
            } else if (data.type === 'status') {
              // Turn-lifecycle status events. Notably awaiting_external_agent:
              // a pull-style external agent's turn ends with no LLM content —
              // the reply arrives out-of-band via the conversation WebSocket —
              // and the handler needs this signal to treat the empty stream
              // close as expected instead of an error.
              if (onMetadata) {
                onMetadata(data)
              }
            } else if (data.type === 'streaming_complete') {
              if (data.success === false) {
                onError(
                  data.error === 'provider_unavailable'
                    ? 'The selected model provider is currently unavailable. Add credits or switch to an available model and try again.'
                    : data.error || 'The agent could not produce a response.'
                )
                completed = true
                return
              }
              if (onMetadata) {
                onMetadata(data)
              }
              completed = true
              onComplete()
              return
            } else if (data.type === 'end' || data.type === 'done') {
              if (data.success === false) {
                onError(data.error || 'The agent could not produce a response.')
                completed = true
                return
              }
              // Handle both 'end' and 'done' completion signals from backend
              // Forward as streaming_complete event so StreamingChatHandler can create final message
              if (onMetadata) {
                onMetadata({
                  type: 'streaming_complete',
                  message_id: data.message_id || undefined,
                  success: data.success !== false
                })
              }
              completed = true
              onComplete()
              return
            }
          } catch (e) {
            console.error('Error parsing SSE data:', e)
          }
        }
      }
    }
  } catch (error: any) {
    if (error?.name === 'AbortError') {
      if (didTimeout) {
        onError('Request timed out after 10 minutes. The model may be too slow or unavailable.')
      } else {
        onError('The request was interrupted before a reply arrived. Please try again.')
      }
      return
    }
    onError(error instanceof Error ? error.message : 'Unknown error')
  }
}

export const sendConversationMessageStream = async (
  slug: string,
  data: MessageCreateRequest,
  onChunk: (chunk: any) => void,
  onError: (error: string) => void,
  onComplete: () => void,
  onToolUsage?: (toolUsage: any) => void,
  onMetadata?: (metadata: any) => void,
  options?: { ecosystemId?: number; signal?: AbortSignal }
) =>
  // SEC-008: Auth is via httpOnly cookies (credentials: 'include'); no
  // Authorization header needed.
  streamConversationSSE(
    `${getBaseURL()}/api/conversations/${slug}/messages/stream`,
    data,
    {
      audience: 'authenticated',
      headers: {
        'X-Ecosystem-ID': (options?.ecosystemId?.toString() || localStorage.getItem('ecosystemId') || '')
      },
      credentials: 'include',
      signal: options?.signal,
    },
    onChunk, onError, onComplete, onToolUsage, onMetadata,
  )

export const sendPublicConversationMessageStream = async (
  conversationId: number,
  data: MessageCreateRequest,
  onChunk: (chunk: any) => void,
  onError: (error: string) => void,
  onComplete: () => void,
  onToolUsage?: (toolUsage: any) => void,
  onMetadata?: (metadata: any) => void,
  options?: { signal?: AbortSignal }
) =>
  // Public surface is anonymous by design: no cookies, no ecosystem header.
  streamConversationSSE(
    `${getBaseURL()}/api/public/conversations/${conversationId}/messages/stream`,
    data,
    { audience: 'public', signal: options?.signal },
    onChunk, onError, onComplete, onToolUsage, onMetadata,
  )

export const saveMessage = async (
  slug: string,
  data: MessageCreateRequest
): Promise<Message> => {
  const response = await api.post(`/api/conversations/${slug}/messages/save`, data)
  return response.data
}

export const getConversationAnalytics = async (slug: string): Promise<ConversationAnalytics> => {
  const response = await api.get(`/api/conversations/${slug}/analytics`)
  return response.data
}

export const analyzeConversation = async (slug: string): Promise<any> => {
  const response = await api.post(`/api/conversations/${slug}/analyze`)
  return response.data
}

export const triggerConversationSummarization = async (
  conversationId: number,
  forceRefresh: boolean = false
): Promise<{
  success: boolean
  message: string
  summary_id?: number
  conversation_id?: number
  task_id?: string
}> => {
  const response = await api.post(`/api/summaries/trigger/conversation/${conversationId}`, {
    force_refresh: forceRefresh
  })
  return response.data
}

export const addFileContentToConversation = async (
  slug: string,
  fileContent: {
    file_id: number;
    filename: string;
    extracted_content: string;
  }
): Promise<{
  success: boolean;
  message: string;
  message_id: number;
  filename: string;
}> => {
  const response = await api.post(`/api/conversations/${slug}/file-content`, fileContent)
  return response.data
}

export const getConversationMetrics = async (
  slug: string,
  options?: { ecosystemId?: number }
): Promise<{
  conversation_id: number;
  current_tokens: number;
  model_context_limit: number;
  tools_count: number;
  file_count: number;
  context_usage_percentage: number;
  hud?: import('../types/chatSessionHud').ChatSessionHUD;
}> => {
  const response = await api.get(`/api/conversations/${slug}/stats`, {
    headers: options?.ecosystemId ? { 'X-Ecosystem-ID': options.ecosystemId.toString() } : undefined,
  })
  return response.data
}

export const getConversationSessionHUD = async (
  slug: string,
  options?: { ecosystemId?: number }
): Promise<import('../types/chatSessionHud').ChatSessionHUD> => {
  const stats = await getConversationMetrics(slug, options)
  if (stats.hud) {
    return stats.hud
  }
  const response = await api.get(`/api/conversations/${slug}/stats`, {
    headers: options?.ecosystemId ? { 'X-Ecosystem-ID': options.ecosystemId.toString() } : undefined,
  })
  return response.data.hud
}

export const getPublicConversationSessionHUD = async (
  conversationId: number
): Promise<import('../types/chatSessionHud').ChatSessionHUD> => {
  const response = await api.get(`/api/public/conversations/${conversationId}/session-hud`)
  return response.data
}

// ============================================================================
// MEMORY MANAGEMENT API FUNCTIONS
// ============================================================================

export const getConversationMemory = async (slug: string): Promise<{
  conversation_id: number
  agent_name: string
  memory_summary: string
  memory_enabled: boolean
}> => {
  try {
    const response = await api.get(`/api/conversations/${slug}/memory`)
    return response.data
  } catch (error: any) {
    console.error('Error getting conversation memory:', error)
    throw error
  }
}

export const clearConversationMemory = async (slug: string): Promise<{
  conversation_id: number
  message: string
}> => {
  try {
    const response = await api.delete(`/api/conversations/${slug}/memory`)
    return response.data
  } catch (error: any) {
    console.error('Error clearing conversation memory:', error)
    throw error
  }
}

// ============================================================================
// CONVERSATION DIAGNOSTICS API FUNCTIONS
// ============================================================================


export interface GetConversationDiagnosticsParams {
  limit?: number
  agent_id?: number
  conversation_type?: string
  include_healthy?: boolean
}

export const getConversationDiagnostics = async (
  params: GetConversationDiagnosticsParams = {}
): Promise<DiagnosticReport> => {
  try {
    const response = await api.get('/api/conversations/export/diagnostics', {
      params: {
        limit: params.limit ?? 100,
        agent_id: params.agent_id,
        conversation_type: params.conversation_type,
        include_healthy: params.include_healthy ?? false,
        format: 'json',
      },
    })
    return response.data
  } catch (error: any) {
    console.error('Error fetching conversation diagnostics:', error)
    throw error
  }
}

export const exportConversationDiagnosticsMarkdown = async (
  params: GetConversationDiagnosticsParams = {}
): Promise<Blob> => {
  try {
    const response = await api.get('/api/conversations/export/diagnostics', {
      params: {
        limit: params.limit ?? 100,
        agent_id: params.agent_id,
        conversation_type: params.conversation_type,
        include_healthy: params.include_healthy ?? false,
        format: 'markdown',
      },
      responseType: 'blob',
    })
    return response.data
  } catch (error: any) {
    console.error('Error exporting conversation diagnostics:', error)
    throw error
  }
}

// ============================================================================
// ECOSYSTEM MANAGEMENT API FUNCTIONS
// ============================================================================

export const getEcosystemUsers = (ecosystemId: number) =>
  api.get<Array<{
    id: number;
    email: string;
    is_active: boolean;
    is_superuser: boolean;
    roles: string[];
  }>>(`/api/ecosystems/${ecosystemId}/users`);

export const removeUserFromEcosystem = (ecosystemId: number, userId: number) =>
  api.delete<void>(`/api/ecosystems/${ecosystemId}/users/${userId}`);

export const setUserEcosystemAdmin = (ecosystemId: number, userId: number, isAdmin: boolean) =>
  api.post<void>(`/api/ecosystems/${ecosystemId}/users/${userId}/set-admin`, { is_admin: isAdmin });

export interface EcosystemInvite {
  id: number;
  email: string;
  token?: string;
  created_at: string;
  expires_at: string;
  accepted: boolean;
  invite_link?: string;
}

// Backend reads `email` as a query param on POST /invite.
export const inviteUserToEcosystem = (ecosystemSlug: string, email: string) =>
  api.post<{ message: string; invite_link?: string; email_sent?: boolean }>(
    `/api/ecosystems/${ecosystemSlug}/invite`,
    null,
    { params: { email } },
  );

export const getEcosystemInvites = (ecosystemSlug: string) =>
  api.get<EcosystemInvite[]>(`/api/ecosystems/${ecosystemSlug}/invites`);

export const resendEcosystemInvite = (ecosystemSlug: string, inviteId: number) =>
  api.post<{ message?: string; invite_link?: string; email_sent?: boolean }>(
    `/api/ecosystems/${ecosystemSlug}/invites/${inviteId}/resend`,
  );

export const revokeEcosystemInvite = (ecosystemSlug: string, inviteId: number) =>
  api.delete<void>(`/api/ecosystems/${ecosystemSlug}/invites/${inviteId}`);

export const getCurrentUserInEcosystem = (ecosystemId: number) =>
  api.get<{ role: string }>(`/api/ecosystems/${ecosystemId}/users/me`);

export const getPrimaryAgent = async (ecosystemId: number) => {
  return api.get(`/api/ecosystems/${ecosystemId}/primary-agent`)
}

// ============================================================================
// USER PROFILE API FUNCTIONS
// ============================================================================

export interface PrimaryContactAgent {
  id: number;
  slug: string;
  name: string;
  avatar_url: string | null;
  ecosystem_slug: string;
  ecosystem_name: string;
}

export interface MembershipRoleInfo {
  slug: string;
  display_name: string;
  access_tier: string;
  badge_color: string;
  badge_icon?: string | null;
}

export interface EcosystemMembershipInfo {
  ecosystem_id: number;
  ecosystem_slug: string;
  ecosystem_name: string;
  role: string;
  is_public: boolean;
  /**
   * Rich role metadata for badge rendering. Present when the user has a
   * configured EcosystemMembershipRole (e.g. a custom 'game_master' or a
   * seeded 'curator'); absent when only the legacy 'role' string is set.
   * Frontends should prefer role_info when available and fall back to
   * role for backward compatibility.
   */
  role_info?: MembershipRoleInfo | null;
}

export interface EntityLinkPlatformInfo {
  slug: string;
  display_name: string;
  category: string;
  icon_slug: string | null;
}

export interface LinkUnfurlMetadata {
  title?: string | null;
  description?: string | null;
  image_url?: string | null;
  site_name?: string | null;
  favicon_url?: string | null;
}

export interface PublicEntityLink {
  id: number;
  url: string;
  display_label: string | null;
  display_order: number;
  pinned: boolean;
  platform: EntityLinkPlatformInfo | null;
  /** Open Graph unfurl preview, populated by the enrich_entity_links task. */
  metadata?: LinkUnfurlMetadata | null;
}

export interface PublicUserProfile {
  id: number;
  username: string;
  display_name: string;
  avatar_url: string | null;
  bio: string | null;
  location: string | null;
  website_url: string | null;
  /**
   * Legacy flat dict (kept for backward-compat reads).
   * Prefer `links` for new rendering — it's the polymorphic
   * dynamic-links shape supported by users + agents + ecosystems.
   */
  social_links: Record<string, string> | null;
  /**
   * Polymorphic dynamic links from the entity_links table joined
   * with link_platforms. Replaces social_links going forward.
   */
  links: PublicEntityLink[];
  is_verified: boolean;
  created_at: string;
  primary_contact_agent: PrimaryContactAgent | null;
  ecosystem_memberships: EcosystemMembershipInfo[];
}

export interface UserSearchResult {
  id: number;
  username: string;
  display_name: string;
  avatar_url: string | null;
  is_verified: boolean;
}

export interface ProfileAuditLogEntry {
  id: number;
  field_name: string;
  old_value: string | null;
  new_value: string | null;
  changed_by_user_id: number | null;
  changed_by_username: string | null;
  ip_address: string | null;
  created_at: string;
}

export const getPublicUserProfile = (username: string) =>
  api.get<PublicUserProfile>(`/api/users/by-username/${username}`);

export const searchUsers = (query: string, ecosystemId: number, limit: number = 20) =>
  api.get<UserSearchResult[]>(`/api/users/search`, {
    params: { q: query, ecosystem_id: ecosystemId, limit }
  });

export const getUserProfileAuditLog = (userId: number, limit: number = 50, offset: number = 0) =>
  api.get<{ logs: ProfileAuditLogEntry[]; total: number }>(`/api/users/${userId}/audit-log`, {
    params: { limit, offset }
  });

export const getUserProfileSuggestions = (userId: number) =>
  api.get<{ completeness: number; suggestions: Record<string, string> }>(`/api/users/${userId}/profile-suggestions`);

// Primary contact agent management
export interface AvailableContactAgent {
  id: number;
  slug: string;
  name: string;
  avatar_url: string | null;
  persona: string | null;
  ecosystem_id: number;
  ecosystem_slug: string;
  ecosystem_name: string;
}

export const getAvailableContactAgents = (userId: number) =>
  api.get<{ agents: AvailableContactAgent[]; current_primary_contact_agent_id: number | null }>(
    `/api/users/${userId}/available-contact-agents`
  );

export const setPrimaryContactAgent = (userId: number, agentId: number) =>
  api.put<{ success: boolean; primary_contact_agent: PrimaryContactAgent }>(
    `/api/users/${userId}/primary-contact-agent`,
    { agent_id: agentId }
  );

export const removePrimaryContactAgent = (userId: number) =>
  api.delete<{ success: boolean; message: string }>(`/api/users/${userId}/primary-contact-agent`);

// Email verification
export const sendVerificationEmail = () =>
  api.post<{ message: string }>('/api/auth/send-verification-email');

export const verifyEmail = (token: string) =>
  api.post<{ message: string; user_id: number; email: string }>('/api/auth/verify-email', null, {
    params: { token }
  });

export const getVerificationStatus = () =>
  api.get<{
    is_verified: boolean;
    email_verified_at: string | null;
    has_pending_verification: boolean;
    pending_expires_at: string | null;
  }>('/api/auth/verification-status');

// ============================================================================
// USER PROFILE & SESSION MANAGEMENT
// ============================================================================

/** Get current authenticated user */
export const getCurrentUser = () =>
  api.get<{
    id: number;
    email: string;
    username: string;
    first_name: string | null;
    last_name: string | null;
    avatar_url: string | null;
    is_active: boolean;
    is_superuser: boolean;
    is_verified: boolean;
    mfa_enabled: boolean;
  }>('/api/auth/me');

/** User profile data */
export interface UserProfile {
  id: number;
  email: string;
  username: string;
  first_name: string | null;
  last_name: string | null;
  avatar_url: string | null;
  bio: string | null;
  location: string | null;
  website_url: string | null;
  social_links: Record<string, string> | null;
  timezone: string | null;
  language_preference: string;
  ui_theme: string;
  notification_preferences: Record<string, boolean>;
  privacy_settings: Record<string, boolean>;
  hotkey_overrides: Record<string, unknown> | null;
  profile_completeness: number;
  is_email_verified: boolean;
  is_verified: boolean;
  ap_federation_enabled: boolean;
  ap_discoverable: boolean;
  created_at: string;
  updated_at: string;
}

/** Get user profile by ID */
export const getUserProfile = (userId: number) =>
  api.get<UserProfile>(`/api/users/${userId}/profile`);

/** Update user profile data */
export interface UserProfileUpdateData {
  first_name?: string | null;
  last_name?: string | null;
  bio?: string | null;
  location?: string | null;
  website_url?: string | null;
  social_links?: Record<string, string> | null;
  timezone?: string | null;
  language_preference?: string;
  ui_theme?: string;
  notification_preferences?: Record<string, boolean>;
  privacy_settings?: Record<string, boolean>;
  /** Personal hotkey overrides (layer 4). Envelope: { bindings: HotkeyBinding[] }. */
  hotkey_overrides?: Record<string, unknown> | null;
  ap_federation_enabled?: boolean;
  ap_discoverable?: boolean;
}

/** Update user profile */
export const updateUserProfile = (userId: number, data: UserProfileUpdateData) =>
  api.put<UserProfile>(`/api/users/${userId}/profile`, data);

/** Change user password */
export interface ChangePasswordRequest {
  current_password: string;
  new_password: string;
}

export const changePassword = (data: ChangePasswordRequest) =>
  api.post<{ message: string }>('/api/users/change-password', data);

/** User session info */
export interface UserSession {
  id: number;
  device_info: Record<string, string> | null;
  ip_address: string;
  user_agent: string;
  last_activity: string;
  created_at: string;
  expires_at: string;
}

/** Get all active sessions for current user */
export const getUserSessions = () =>
  api.get<{ sessions: UserSession[]; total: number }>('/api/users/sessions');

/** Revoke a specific session */
export const revokeSession = (sessionId: number) =>
  api.delete<{ message: string; session_id: number; is_current_session: boolean }>(
    `/api/users/sessions/${sessionId}`
  );

/** Revoke all sessions (logout everywhere) */
export const revokeAllSessions = () =>
  api.delete<{ message: string; revoked_count: number }>('/api/users/sessions');

/** Upload user avatar (multipart/form-data) */
export const uploadAvatar = (file: File) => {
  const formData = new FormData();
  formData.append('file', file);
  return api.post<{ success: boolean; avatar_url: string; message: string }>(
    '/api/users/avatar',
    formData,
    { headers: { 'Content-Type': 'multipart/form-data' } }
  );
};

/** Delete user avatar */
export const deleteAvatar = () =>
  api.delete<{ success: boolean; message: string }>('/api/users/avatar');

/** Generate API key for user */
export const generateUserApiKey = (userId: number) =>
  api.post<{ api_key: string; message: string }>(`/api/users/${userId}/generate-api-key`);

/** SSO provider info */
export interface SSOProvider {
  provider_name: string;
  display_name: string;
  is_configured: boolean;
  is_active: boolean;
}

/** List available SSO providers for ecosystem */
export const listSSOProviders = (ecosystemId?: number) =>
  api.get<SSOProvider[]>('/api/sso/providers', {
    params: ecosystemId ? { ecosystem_id: ecosystemId } : undefined,
  });

// ============================================================================
// ANALYTICS API FUNCTIONS - EFFICIENT SNAPSHOT-BASED ENDPOINTS
// ============================================================================

export const getConversationStats = (timeRange: string = '30d') =>
  api.get<{
    total_conversations: number
    active_conversations: number
    total_messages: number
    messages_with_tokens: number
    ecosystem_breakdown: Array<{
      ecosystem_id: number
      ecosystem_name: string
      conversation_count: number
      message_count: number
    }>
    time_range: string
    calculated_at: string
    error?: string
  }>(`/api/analytics/conversations/stats?time_range=${timeRange}`)

export const getAgentPerformance = () =>
  api.get<{
    total_agents: number
    active_agents: number
    system_agents: number
    agent_performance: Array<{
      agent_id: number
      agent_name: string
      conversation_count: number
      message_count: number
    }>
    ecosystem_agent_breakdown: Array<{
      ecosystem_name: string
      total_agents: number
      active_agents: number
    }>
    calculated_at: string
    error?: string
  }>('/api/analytics/agents/performance')

export const getEcosystemComparison = () =>
  api.get<{
    total_ecosystems: number
    active_ecosystems: number
    ecosystem_comparison: Array<{
      ecosystem_id: number
      ecosystem_name: string
      ecosystem_slug: string
      user_count: number
      agent_count: number
      conversation_count: number
      message_count: number
    }>
    calculated_at: string
    error?: string
  }>('/api/analytics/ecosystems/comparison')

export const getPlatformGrowthTrends = async (timeRange: string = '1w'): Promise<GrowthTrendsData> => {
  try {
    const response = await api.get<GrowthTrendsData>(`/api/analytics/growth-trends?time_range=${timeRange}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getPlatformGrowthTrends', timeRange })
    throw error
  }
}

export const getPlatformStats = async (): Promise<PlatformStats> => {
  try {
    const response = await api.get<PlatformStats>('/api/analytics/platform-stats')
    return response.data
  } catch (error) {
    logError(error, { context: 'getPlatformStats' })
    throw error
  }
}

// ============================================================================
// SCHEDULER API FUNCTIONS
// ============================================================================

export const getScheduledTasks = () =>
  api.get<ScheduledTask[]>('/api/scheduler/tasks').then(r => r.data)

export const getScheduledTasksByEcosystem = (ecosystemId: number) =>
  api.get<ScheduledTask[]>(`/api/scheduler/tasks/ecosystem/${ecosystemId}`).then(r => r.data)

export const getRunningTasks = () =>
  api.get<ScheduledTask[]>('/api/scheduler/tasks/running').then(r => r.data)

export const getQueuedTasks = () =>
  api.get<ScheduledTask[]>('/api/scheduler/tasks/queue').then(r => r.data)

export const triggerTask = (taskId: string) =>
  api.post<void>(`/api/scheduler/tasks/${taskId}/trigger`)

export const startScheduledTask = (taskId: string) =>
  api.post<void>(`/api/scheduler/tasks/${taskId}/start`)

export const deleteTask = (taskId: string) =>
  api.delete<void>(`/api/scheduler/tasks/${taskId}`)

export const pauseTask = (taskId: string) =>
  api.post<void>(`/api/scheduler/tasks/${taskId}/pause`)

export const resumeTask = (taskId: string) =>
  api.post<void>(`/api/scheduler/tasks/${taskId}/resume`)

// ============================================================================
// COMMS STRATEGY API FUNCTIONS
// ============================================================================

export const getCommsStrategyConfig = () =>
  api.get<CommsStrategyConfigResponse>('/api/settings/comms-strategy').then(r => r.data)

export const getCommsStrategySummary = () =>
  api.get<CommsStrategySummaryResponse>('/api/settings/comms-strategy/summary').then(r => r.data)

export const updateCommsStrategyConfig = (config: Record<string, unknown>) =>
  api.put<CommsStrategyConfigResponse>('/api/settings/comms-strategy', { config }).then(r => r.data)

export const resetCommsStrategyConfig = () =>
  api.delete<CommsStrategyConfigResponse>('/api/settings/comms-strategy').then(r => r.data)

export const runCommsStrategyNow = (dispatch = true) =>
  api.post<{ result_count: number; results: CommsStrategyExecutionRecord[] }>(
    `/api/settings/comms-strategy/run?dispatch=${dispatch}`,
  ).then(r => r.data)

// Donated key pool — per-ecosystem toggle (cascading config, default-enabled).
export interface DonatedKeysConfig {
  enabled: boolean
  inherited: boolean
  default_enabled: boolean
}

export const getDonatedKeysConfig = () =>
  api.get<DonatedKeysConfig>('/api/settings/donated-keys').then(r => r.data)

export const updateDonatedKeysConfig = (enabled: boolean) =>
  api.put<DonatedKeysConfig>('/api/settings/donated-keys', { enabled }).then(r => r.data)

export const resetDonatedKeysConfig = () =>
  api.delete<DonatedKeysConfig>('/api/settings/donated-keys').then(r => r.data)

// Donated key pool — admin management (list / re-test / revoke / reactivate).
export interface DonatedPoolKey {
  id: number
  provider: string
  status: string
  priority: number | null
  balance_usd: number | null
  donor_label: string | null
  ref: string | null
  last_checked_at: string | null
  last_used_at: string | null
  last_error: string | null
}

export const listDonatedPoolKeys = (provider?: string) =>
  api.get<DonatedPoolKey[]>('/api/key-pool/admin/keys', {
    params: provider ? { provider } : undefined,
  }).then(r => r.data)

export const retestDonatedPoolKey = (poolId: number) =>
  api.post<DonatedPoolKey>(`/api/key-pool/admin/keys/${poolId}/retest`).then(r => r.data)

export const revokeDonatedPoolKey = (poolId: number) =>
  api.post<DonatedPoolKey>(`/api/key-pool/admin/keys/${poolId}/revoke`).then(r => r.data)

export const reactivateDonatedPoolKey = (poolId: number) =>
  api.post<DonatedPoolKey>(`/api/key-pool/admin/keys/${poolId}/reactivate`).then(r => r.data)

// ============================================================================
// INTERFACE DEFINITIONS
// ============================================================================

export interface CommsStrategyExecutionRecord {
  task_id?: string
  ecosystem_id: number
  status: string
  description?: string
  created_at?: string | null
  updated_at?: string | null
  last_run?: string | null
  next_run?: string | null
  strategy_slug?: string
  lane_key?: string
  message_class?: string
  window_key?: string
  channels?: string[]
  allowed_channels?: string[]
  blocked_channels?: string[]
  dispatch_mode?: string
  workflow_slug?: string | null
  deferred_reason?: string | null
  due_reason?: string | null
  is_due?: boolean
  audience?: string
  display_name?: string
  outcome?: Record<string, unknown>
}

export interface CommsStrategyConfigResponse {
  ecosystem_id: number
  config: Record<string, any>
  source: string
  is_inherited: boolean
}

export interface CommsStrategySummaryResponse extends CommsStrategyConfigResponse {
  degradation: Record<string, any>
  executors: Record<string, any>
  preview: {
    generated_at: string
    ecosystem_id: number
    phase: string
    due_count: number
    intents: CommsStrategyExecutionRecord[]
  }
  recent_executions: CommsStrategyExecutionRecord[]
}

export interface GrowthTrendsData {
  time_range: string
  start_date: string
  end_date: string
  group_by: string
  growth_data: {
    users: {
      data: Array<{ date: string; count: number }>
      growth_rate: number
      total: number
    }
    agents: {
      data: Array<{ date: string; count: number }>
      growth_rate: number
      total: number
    }
    conversations: {
      data: Array<{ date: string; count: number }>
      growth_rate: number
      total: number
    }
    messages: {
      data: Array<{ date: string; count: number }>
      growth_rate: number
      total: number
    }
    tasks: {
      data: Array<{ date: string; count: number }>
      growth_rate: number
      total: number
    },
    errors: {
      data: Array<{ date: string; count: number }>
      growth_rate: number
      total: number
    }
  }
}

export interface PlatformStats {
  total_ecosystems: number
  active_ecosystems: number
  total_platform_users: number
  total_platform_agents: number
  total_platform_conversations: number
  total_platform_messages: number
  total_platform_cost: number
  system_uptime: number
  average_response_time: number
  database_usage: number
  storage_usage: number
  api_call_volume: number
  cost_by_ecosystem: Record<string, number>
  cost_by_provider: Record<string, number>
  ecosystem_comparison: Array<{
    ecosystem_id: number
    ecosystem_name: string
    user_count: number
    agent_count: number
    conversation_count: number
    cost: number
  }>
}

export interface EcosystemStats {
  ecosystem_id: number
  ecosystem_name: string
  ecosystem_slug: string
  user_count: number
  agent_count: number
  conversation_count: number
  task_count: number
  recent_conversations: Array<{
    id: number
    created_at: string | null
    updated_at: string | null
    message_count: number
  }>
  recent_agents: Array<{
    id: number
    name: string
    provider: string
    enabled: boolean
    created_at: string | null
  }>
}

export interface PlatformAnalyticsOverview {
  platform_metrics: {
    total_ecosystems: number
    active_ecosystems: number
    total_users: number
    total_agents: number
    total_conversations: number
    total_tasks: number
  }
  recent_activity: {
    conversations_last_30_days: number
    agents_created_last_30_days: number
    tasks_created_last_30_days: number
  }
  provider_distribution: Record<string, number>
  ecosystem_activity: Array<{
    ecosystem_id: number
    ecosystem_name: string
    ecosystem_slug: string
    user_count: number
    agent_count: number
    conversation_count: number
    activity_score: number
  }>
  trends: {
    user_growth_rate: number
    conversation_growth_rate: number
    agent_growth_rate: number
  }
}

export interface EcosystemAnalytics {
  ecosystem_info: {
    ecosystem_id: number
    ecosystem_name: string
    ecosystem_slug: string
  }
  current_metrics: {
    user_count: number
    agent_count: number
    conversation_count: number
    task_count: number
    completed_tasks: number
    pending_tasks: number
    completion_rate: number
  }
  recent_activity: {
    conversations_last_30_days: number
    agents_created_last_30_days: number
    tasks_created_last_30_days: number
  }
  agent_performance: Array<{
    agent_id: number
    agent_name: string
    provider: string
    enabled: boolean
    conversation_count: number
    created_at: string | null
  }>
  trends: {
    user_growth_rate: number
    conversation_growth_rate: number
    task_completion_rate: number
  }
}

export interface EcosystemSummary {
  id: number
  name: string
  slug: string
  is_active?: boolean
  created_at?: string | null
  updated_at?: string | null
  description?: string | null
}

export const listEcosystems = async (): Promise<EcosystemSummary[]> => {
  try {
    const response = await api.get<EcosystemSummary[]>('/api/admin/ecosystems')
    return response.data
  } catch (error) {
    logError(error, { context: 'listEcosystems' })
    throw error
  }
}

export interface PlatformHealthData {
  status: 'healthy' | 'warning' | 'error'
  uptime: number
  average_response_time: number
  error_rate: number
  last_updated: string
  ecosystem_metrics?: {
    ecosystem_id: number
    ecosystem_name: string
    agent_count: number
    conversation_count: number
    user_count: number
    average_response_time: number
  }
}

// Backwards compatibility alias
export type SystemHealthData = PlatformHealthData

export interface PlatformHealthSummary {
  platform_health: PlatformHealthData
  platform_metrics: {
    total_ecosystems: number
    active_ecosystems: number
    total_users: number
    total_agents: number
    total_conversations: number
    database_usage: number
    storage_usage: number
    api_call_volume: number
  }
}

// ============================================================================
// ADMIN API FUNCTIONS
// ============================================================================

export const getEcosystemStats = async (ecosystemId: number): Promise<EcosystemStats> => {
  try {
    const response = await api.get<EcosystemStats>(`/api/admin/ecosystem-stats/${ecosystemId}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEcosystemStats', ecosystemId })
    throw error
  }
}

export const getPlatformAnalyticsOverview = async (): Promise<PlatformAnalyticsOverview> => {
  try {
    const response = await api.get<PlatformAnalyticsOverview>('/api/admin/analytics/platform-overview')
    return response.data
  } catch (error) {
    logError(error, { context: 'getPlatformAnalyticsOverview' })
    throw error
  }
}

export const getEcosystemAnalytics = async (ecosystemId: number): Promise<EcosystemAnalytics> => {
  try {
    const response = await api.get<EcosystemAnalytics>(`/api/admin/analytics/ecosystem/${ecosystemId}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEcosystemAnalytics', ecosystemId })
    throw error
  }
}

export const getPlatformHealth = async (): Promise<PlatformHealthSummary> => {
  try {
    const response = await api.get<PlatformHealthSummary>('/api/admin/public/platform-health')
    return response.data
  } catch (error) {
    logError(error, { context: 'getPlatformHealth' })
    throw error
  }
}

// Backwards compatibility alias
export const getSystemHealth = getPlatformHealth

export const getEcosystemPlatformHealth = async (ecosystemId: number): Promise<PlatformHealthData> => {
  try {
    const response = await api.get<PlatformHealthData>(`/api/admin/public/platform-health/ecosystem/${ecosystemId}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEcosystemPlatformHealth', ecosystemId })
    throw error
  }
}

// Backwards compatibility alias
export const getEcosystemSystemHealth = getEcosystemPlatformHealth

// ============================================================================
// COMPREHENSIVE SYSTEM MONITORING (psutil-based)
// ============================================================================

export interface ComprehensiveSystemMetrics {
  success: boolean
  data: {
    timestamp: string
    system: {
      cpu: {
        usage_percent: number
        count: number
        frequency_mhz: number | null
        load_average: number[] | null
      }
      memory: {
        total_gb: number
        available_gb: number
        used_gb: number
        usage_percent: number
        free_gb: number
      }
      disk: {
        total_gb: number
        used_gb: number
        free_gb: number
        usage_percent: number
        read_bytes: number
        write_bytes: number
      }
      network: {
        bytes_sent: number
        bytes_recv: number
        packets_sent: number
        packets_recv: number
      }
      process: {
        cpu_percent: number
        memory_percent: number
        memory_info_mb: {
          rss: number
          vms: number
        }
        num_threads: number
        num_fds: number | null
      }
    }
    database: {
      metrics: {
        total_size_bytes: number
        table_sizes: Record<string, { size: string; size_bytes: number }>
        row_counts: Record<string, number>
      }
      performance: {
        active_connections: number
        cache_hit_rate: number
        transactions_per_second: number
      }
    }
    application: {
      ecosystem_counts: { total: number; active: number }
      user_counts: { total: number; active_24h: number }
      agent_counts: { total: number; enabled: number }
      conversation_counts: { total: number; recent_24h: number }
      message_counts: { total: number }
      performance: {
        avg_response_time_ms: number
        error_rate_percent: number
        total_requests: number
      }
    }
    health_status: 'healthy' | 'warning' | 'error' | 'unknown'
    history_size: number
  }
  timestamp: string
}

export const getComprehensivePlatformMonitoring = async (): Promise<ComprehensiveSystemMetrics> => {
  try {
    const response = await api.get<ComprehensiveSystemMetrics>('/api/admin/platform-monitoring')
    return response.data
  } catch (error) {
    logError(error, { context: 'getComprehensivePlatformMonitoring' })
    throw error
  }
}

// Backwards compatibility alias
export const getComprehensiveSystemMonitoring = getComprehensivePlatformMonitoring

// ============================================================================
// DASHBOARD SNAPSHOT (PRE-COMPUTED DASHBOARD DATA)
// ============================================================================

export interface DashboardSnapshotResponse {
  success: boolean
  data: {
    scopeType: 'platform' | 'ecosystem'
    ecosystemId?: number
    snapshotAt: string
    generationTimeMs: number
    snapshotAgeSeconds: number
    platform?: PlatformDashboardData
    ecosystem?: EcosystemDashboardData
  }
  timestamp: string
}

/**
 * Get the latest pre-computed dashboard snapshot.
 * 
 * **Performance**: Returns in 5-10ms (single DB query) vs 500-2000ms for 13+ API calls.
 * 
 * This replaces all individual dashboard API calls with a single optimized endpoint.
 * Dashboard data is pre-computed every 10 minutes by a scheduled task.
 * 
 * @param scope - 'platform' or 'ecosystem'
 * @param ecosystemId - Required if scope='ecosystem'
 * @returns Complete dashboard data
 */
export const getDashboardSnapshot = async (options: {
  scope: 'platform' | 'ecosystem'
  ecosystemId?: number
}): Promise<DashboardSnapshotResponse> => {
  try {
    const params = new URLSearchParams()
    params.append('scope', options.scope)
    if (options.ecosystemId !== undefined) {
      params.append('ecosystem_id', options.ecosystemId.toString())
    }
    
    const response = await api.get<DashboardSnapshotResponse>(
      `/api/dashboard/snapshot?${params.toString()}`
    )
    return response.data
  } catch (error) {
    logError(error, { context: 'getDashboardSnapshot', options })
    throw error
  }
}

/**
 * Manually trigger dashboard snapshot generation (superuser only).
 * 
 * @param scope - 'platform', 'ecosystem', or 'all'
 * @param ecosystemId - Required if scope='ecosystem'
 * @returns Generation results
 */
export const triggerDashboardSnapshotGeneration = async (options?: {
  scope?: 'platform' | 'ecosystem' | 'all'
  ecosystemId?: number
}): Promise<any> => {
  try {
    const params = new URLSearchParams()
    if (options?.scope) {
      params.append('scope', options.scope)
    }
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', options.ecosystemId.toString())
    }
    
    const response = await api.post(
      `/api/dashboard/snapshot/generate?${params.toString()}`
    )
    return response.data
  } catch (error) {
    logError(error, { context: 'triggerDashboardSnapshotGeneration', options })
    throw error
  }
}

// ============================================================================
// SYSTEM INTEGRITY (READINESS / INVARIANT CHECKS)
// ============================================================================

export type IntegrityScope = 'platform' | 'ecosystem'
export type IntegrityMode = 'light' | 'deep'
export type IntegrityStatus = 'pass' | 'warn' | 'fail'

export interface IntegrityCheckResult {
  check_key: string
  status: IntegrityStatus
  message: string
  details?: Record<string, unknown>
  recommendations?: string[]
  related_resources?: Array<Record<string, unknown>>
}

export interface IntegrityReportSummary {
  counts?: { pass?: number; warn?: number; fail?: number }
  total_checks?: number
  started_at?: string
  finished_at?: string
  duration_ms?: number
}

export interface IntegrityReport {
  id: number
  scope: IntegrityScope
  ecosystem_id?: number | null
  mode: IntegrityMode
  status: IntegrityStatus
  summary: IntegrityReportSummary
  checks?: IntegrityCheckResult[]
  created_at?: string
  metadata?: Record<string, unknown>
}

export const getLatestIntegrityReport = async (options: {
  scope: IntegrityScope
  ecosystemId?: number
}): Promise<IntegrityReport> => {
  try {
    const params = new URLSearchParams()
    params.append('scope', options.scope)
    if (options.ecosystemId !== undefined) params.append('ecosystem_id', options.ecosystemId.toString())

    const response = await api.get<IntegrityReport>(`/api/integrity/latest?${params.toString()}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getLatestIntegrityReport', options })
    throw error
  }
}

export const listIntegrityReports = async (options: {
  scope: IntegrityScope
  ecosystemId?: number
  limit?: number
}): Promise<Array<IntegrityReport>> => {
  try {
    const params = new URLSearchParams()
    params.append('scope', options.scope)
    if (options.ecosystemId !== undefined) params.append('ecosystem_id', options.ecosystemId.toString())
    if (options.limit !== undefined) params.append('limit', options.limit.toString())

    const response = await api.get<Array<IntegrityReport>>(`/api/integrity/history?${params.toString()}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'listIntegrityReports', options })
    throw error
  }
}

export const getIntegrityReport = async (reportId: number): Promise<IntegrityReport> => {
  try {
    const response = await api.get<IntegrityReport>(`/api/integrity/${reportId}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getIntegrityReport', reportId })
    throw error
  }
}

export const runIntegrityReport = async (options: {
  scope: IntegrityScope
  mode: IntegrityMode
  ecosystemId?: number
}): Promise<{ success: boolean; report_id: number; status: IntegrityStatus; created_at?: string }> => {
  try {
    const response = await api.post(`/api/integrity/run`, {
      scope: options.scope,
      mode: options.mode,
      ecosystem_id: options.scope === 'ecosystem' ? options.ecosystemId : undefined
    })
    return response.data
  } catch (error) {
    logError(error, { context: 'runIntegrityReport', options })
    throw error
  }
}

export const requestIntegrityFollowup = async (reportId: number): Promise<{ success: boolean; status: string; task_id?: string; reason?: string }> => {
  try {
    const response = await api.post(`/api/integrity/${reportId}/followup`)
    return response.data
  } catch (error) {
    logError(error, { context: 'requestIntegrityFollowup', reportId })
    throw error
  }
}

export type IntegrityReportFormat = 'markdown' | 'json'

/**
 * Build a download URL for an integrity report.
 * Can be used as href for download buttons.
 */
export const buildIntegrityReportDownloadUrl = (reportId: number, format: IntegrityReportFormat = 'markdown'): string => {
  return `${getBaseURL()}/api/integrity/${reportId}/download?format=${format}`
}

/**
 * Download an integrity report and trigger browser download.
 * Use this for authenticated downloads that need the JWT token.
 */
export const downloadIntegrityReport = async (reportId: number, format: IntegrityReportFormat = 'markdown'): Promise<void> => {
  try {
    const response = await api.get(`/api/integrity/${reportId}/download`, {
      params: { format },
      responseType: 'blob'
    })

    // Get filename from Content-Disposition header or generate one
    const contentDisposition = response.headers['content-disposition']
    let filename = `integrity_report_${reportId}.${format === 'json' ? 'json' : 'md'}`
    if (contentDisposition) {
      const match = contentDisposition.match(/filename="?([^";\n]+)"?/)
      if (match && match[1]) {
        filename = match[1]
      }
    }

    // Create blob and trigger download
    const blob = new Blob([response.data], {
      type: format === 'json' ? 'application/json' : 'text/markdown'
    })
    const url = window.URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
  } catch (error) {
    logError(error, { context: 'downloadIntegrityReport', reportId, format })
    throw error
  }
}

/**
 * Export system configuration audit as markdown or JSON.
 * Downloads the file directly to the browser.
 */
export const exportConfigAudit = async (format: IntegrityReportFormat = 'markdown'): Promise<void> => {
  try {
    const response = await api.get('/api/integrity/config-audit/export', {
      params: { format },
      responseType: 'blob'
    })

    // Get filename from Content-Disposition header or generate one
    const contentDisposition = response.headers['content-disposition']
    let filename = `config_audit.${format === 'json' ? 'json' : 'md'}`
    if (contentDisposition) {
      const match = contentDisposition.match(/filename="?([^";\n]+)"?/)
      if (match && match[1]) {
        filename = match[1]
      }
    }

    // Create blob and trigger download
    const blob = new Blob([response.data], {
      type: format === 'json' ? 'application/json' : 'text/markdown'
    })
    const url = window.URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
  } catch (error) {
    logError(error, { context: 'exportConfigAudit', format })
    throw error
  }
}

/**
 * Export MCP tool catalog as markdown or JSON.
 * Downloads the file directly to the browser.
 */
export const exportMCPCatalog = async (
  format: IntegrityReportFormat = 'markdown',
  ecosystemId?: number
): Promise<void> => {
  try {
    const response = await api.get('/api/integrity/mcp-catalog/export', {
      params: { format, ecosystem_id: ecosystemId },
      responseType: 'blob'
    })

    // Get filename from Content-Disposition header or generate one
    const contentDisposition = response.headers['content-disposition']
    let filename = `mcp_catalog.${format === 'json' ? 'json' : 'md'}`
    if (contentDisposition) {
      const match = contentDisposition.match(/filename="?([^";\n]+)"?/)
      if (match && match[1]) {
        filename = match[1]
      }
    }

    // Create blob and trigger download
    const blob = new Blob([response.data], {
      type: format === 'json' ? 'application/json' : 'text/markdown'
    })
    const url = window.URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
  } catch (error) {
    logError(error, { context: 'exportMCPCatalog', format })
    throw error
  }
}

/**
 * Export agent diagnostics as markdown or JSON.
 * Downloads the file directly to the browser.
 */
export const exportAgentDiagnostics = async (
  format: IntegrityReportFormat = 'markdown',
  options?: {
    agentId?: number
    ecosystemId?: number
    includeConversations?: boolean
    includeErrors?: boolean
  }
): Promise<void> => {
  try {
    const response = await api.get('/api/integrity/agent-diagnostics/export', {
      params: {
        format,
        agent_id: options?.agentId,
        ecosystem_id: options?.ecosystemId,
        include_conversations: options?.includeConversations ?? true,
        include_errors: options?.includeErrors ?? true
      },
      responseType: 'blob'
    })

    // Get filename from Content-Disposition header or generate one
    const contentDisposition = response.headers['content-disposition']
    let filename = `agent_diagnostics.${format === 'json' ? 'json' : 'md'}`
    if (contentDisposition) {
      const match = contentDisposition.match(/filename="?([^";\n]+)"?/)
      if (match && match[1]) {
        filename = match[1]
      }
    }

    // Create blob and trigger download
    const blob = new Blob([response.data], {
      type: format === 'json' ? 'application/json' : 'text/markdown'
    })
    const url = window.URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
  } catch (error) {
    logError(error, { context: 'exportAgentDiagnostics', format })
    throw error
  }
}

// ============================================================================
// DEV DIAGNOSTICS (dev-only, superadmin-only)
// ============================================================================

export type DevDiagnosticKind = 'migration_integrity' | 'python_syntax_integrity' | 'python_symbol_index'

export interface DevDiagnosticTask {
  task_id: string
  status: string
  description?: string
  created_at?: string | null
  updated_at?: string | null
  error?: string | null
  result?: string | null
  tool_results?: any
}

export const runDevDiagnostic = async (kind: DevDiagnosticKind): Promise<{ success: boolean; task_id: string; status: string }> => {
  try {
    const response = await api.post(`/api/integrity/dev-diagnostics/run`, { kind })
    return response.data
  } catch (error) {
    logError(error, { context: 'runDevDiagnostic', kind })
    throw error
  }
}

export const getDevDiagnosticTask = async (taskId: string): Promise<DevDiagnosticTask> => {
  try {
    const response = await api.get<DevDiagnosticTask>(`/api/integrity/dev-diagnostics/tasks/${encodeURIComponent(taskId)}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getDevDiagnosticTask', taskId })
    throw error
  }
}

export const listDevDiagnosticTasks = async (options?: { limit?: number }): Promise<DevDiagnosticTask[]> => {
  try {
    const params = new URLSearchParams()
    if (options?.limit !== undefined) params.append('limit', options.limit.toString())
    const qs = params.toString()
    const response = await api.get<DevDiagnosticTask[]>(
      `/api/integrity/dev-diagnostics/history${qs ? `?${qs}` : ''}`
    )
    return response.data
  } catch (error) {
    logError(error, { context: 'listDevDiagnosticTasks', options })
    throw error
  }
}

export const buildDevDiagnosticDownloadUrl = (taskId: string, filename: string) => {
  // use axios baseURL (same origin) + credentialed cookie session
  const base = (api.defaults.baseURL || '').replace(/\/$/, '')
  return `${base}/api/integrity/dev-diagnostics/tasks/${encodeURIComponent(taskId)}/download/${encodeURIComponent(filename)}`
}

// ============================================================================
// DIAGNOSTIC EXPORTS (Server-side storage)
// ============================================================================

export type DiagnosticExportType = 'logs' | 'config_audit' | 'mcp_catalog' | 'agent_diagnostics' | 'integrity'

export interface DiagnosticExport {
  id: number
  export_type: DiagnosticExportType
  format: 'markdown' | 'json'
  scope: 'platform' | 'ecosystem'
  ecosystem_id?: number | null
  filename: string
  file_path: string
  file_size_bytes?: number | null
  created_at: string
  created_by_user_id?: number | null
  expires_at?: string | null
  filters_applied: Record<string, any>
  summary: Record<string, any>
}

export interface DiagnosticExportStats {
  total_count: number
  total_size_bytes: number
  by_type: Record<DiagnosticExportType, { count: number; size_bytes: number }>
  expired_count: number
  retention_days: number
  base_directory: string
}

/**
 * Save a diagnostic export to the server.
 */
export const saveExportToServer = async (
  exportType: DiagnosticExportType,
  format: 'markdown' | 'json' = 'markdown',
  options?: {
    ecosystemId?: number
    filters?: Record<string, any>
  }
): Promise<{ success: boolean; export: DiagnosticExport }> => {
  try {
    const response = await api.post('/api/integrity/exports/save', {
      export_type: exportType,
      format,
      ecosystem_id: options?.ecosystemId,
      filters: options?.filters
    })
    return response.data
  } catch (error) {
    logError(error, { context: 'saveExportToServer', exportType, format })
    throw error
  }
}

/**
 * List diagnostic exports saved to the server.
 */
export const listSavedExports = async (
  options?: {
    exportType?: DiagnosticExportType
    ecosystemId?: number
    limit?: number
    offset?: number
  }
): Promise<{ exports: DiagnosticExport[]; count: number; offset: number; limit: number }> => {
  try {
    const params = new URLSearchParams()
    if (options?.exportType) params.append('export_type', options.exportType)
    if (options?.ecosystemId !== undefined) params.append('ecosystem_id', options.ecosystemId.toString())
    if (options?.limit !== undefined) params.append('limit', options.limit.toString())
    if (options?.offset !== undefined) params.append('offset', options.offset.toString())

    const qs = params.toString()
    const response = await api.get(`/api/integrity/exports${qs ? `?${qs}` : ''}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'listSavedExports', options })
    throw error
  }
}

/**
 * Get storage statistics for saved exports.
 */
export const getExportStorageStats = async (): Promise<DiagnosticExportStats> => {
  try {
    const response = await api.get<DiagnosticExportStats>('/api/integrity/exports/stats')
    return response.data
  } catch (error) {
    logError(error, { context: 'getExportStorageStats' })
    throw error
  }
}

/**
 * Get metadata for a specific saved export.
 */
export const getSavedExport = async (exportId: number): Promise<DiagnosticExport> => {
  try {
    const response = await api.get<DiagnosticExport>(`/api/integrity/exports/${exportId}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getSavedExport', exportId })
    throw error
  }
}

/**
 * Download a saved export file.
 */
export const downloadSavedExport = async (exportId: number): Promise<void> => {
  try {
    const response = await api.get(`/api/integrity/exports/${exportId}/download`, {
      responseType: 'blob'
    })

    // Get filename from Content-Disposition header
    const contentDisposition = response.headers['content-disposition']
    let filename = `export_${exportId}`
    if (contentDisposition) {
      const match = contentDisposition.match(/filename="?([^";\n]+)"?/)
      if (match && match[1]) {
        filename = match[1]
      }
    }

    // Create blob and trigger download
    const blob = new Blob([response.data])
    const url = window.URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    window.URL.revokeObjectURL(url)
  } catch (error) {
    logError(error, { context: 'downloadSavedExport', exportId })
    throw error
  }
}

/**
 * Delete a saved export.
 */
export const deleteSavedExport = async (exportId: number): Promise<{ success: boolean; deleted: number }> => {
  try {
    const response = await api.delete(`/api/integrity/exports/${exportId}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'deleteSavedExport', exportId })
    throw error
  }
}

/**
 * Trigger cleanup of expired exports.
 */
export const cleanupExpiredExports = async (
  retentionDays?: number
): Promise<{ success: boolean; deleted_expired: number; deleted_orphaned_files: number }> => {
  try {
    const params = retentionDays ? `?retention_days=${retentionDays}` : ''
    const response = await api.post(`/api/integrity/exports/cleanup${params}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'cleanupExpiredExports', retentionDays })
    throw error
  }
}

// ============================================================================
// DATABASE HEALTH MONITORING
// ============================================================================

export interface DatabaseHealthData {
  ecosystem_id: number
  ecosystem_name: string
  ecosystem_slug: string
  provider_name: string
  provider_display_name: string
  config_source: 'own' | 'cascaded' | 'system_default' | 'unknown'
  status: 'healthy' | 'unhealthy' | 'degraded' | 'unknown' | 'error'
  response_time_ms?: number
  active_connections?: number
  max_connections?: number
  size_mb?: number
  uptime_seconds?: number
  error?: string
}

export interface DatabaseHealthResponse {
  success: boolean
  data: DatabaseHealthData[]
  total_ecosystems: number
  timestamp: string
}

export interface SingleDatabaseHealthResponse {
  success: boolean
  data: {
    ecosystem_id: number
    ecosystem_name: string
    ecosystem_slug: string
    config_source: 'own' | 'cascaded' | 'system_default'
    provider?: {
      provider_name: string
      display_name: string
      provider_type: string
      supports_migrations: boolean
      supports_transactions: boolean
    }
    health: {
      status: string
      response_time_ms?: number
      active_connections?: number
      max_connections?: number
      size_mb?: number
      uptime_seconds?: number
      error?: string
    }
  }
  timestamp: string
}

export const getAllDatabaseHealth = async (): Promise<DatabaseHealthResponse> => {
  try {
    const response = await api.get<DatabaseHealthResponse>('/api/admin/database-health/all')
    return response.data
  } catch (error) {
    logError(error, { context: 'getAllDatabaseHealth' })
    throw error
  }
}

export const getEcosystemDatabaseHealth = async (ecosystemId: number): Promise<SingleDatabaseHealthResponse> => {
  try {
    const response = await api.get<SingleDatabaseHealthResponse>(`/api/admin/database-health/${ecosystemId}`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEcosystemDatabaseHealth', ecosystemId })
    throw error
  }
}

// ============================================================================
// ADDITIONAL ANALYTICS FUNCTIONS FOR DASHBOARD
// ============================================================================

export const getPopularAgents = () =>
  api.get<{
    popular_agents: Array<{
      agent_id: number
      agent_name: string
      ecosystem_id: number
      ecosystem_name: string
      ecosystem_slug: string
      conversation_count: number
    }>
    calculated_at: string
  }>('/api/admin/analytics/agents/popular').then(r => r.data)

export const getExpensiveConversations = () =>
  api.get<{
    expensive_conversations: Array<{
      conversation_id: number
      title: string
      ecosystem_id: number
      ecosystem_name: string
      ecosystem_slug: string
      username: string
      total_tokens: number
      message_count: number
      total_cost: number
      data_point: string
    }>
    calculated_at: string
  }>('/api/admin/analytics/conversations/expensive').then(r => r.data)

export const getEcosystemCosts = (ecosystemId: number, timeRange: string = '30d') =>
  api.get<{
    total_cost: number
    cost_by_provider: Record<string, number>
    cost_by_agent: Record<string, number>
    time_range: string
    calculated_at: string
    error?: string
  }>(`/api/admin/analytics/ecosystem/${ecosystemId}?time_range=${timeRange}`)

export const getEcosystemGrowthTrends = (ecosystemId: number, timeRange: string = '1w') =>
  api.get<GrowthTrendsData>(`/api/admin/analytics/ecosystem/${ecosystemId}/growth-trends?time_range=${timeRange}`)

// Ecosystem-specific analytics
export const getEcosystemAgentPerformance = async (ecosystemId: number): Promise<any> => {
  try {
    const response = await api.get(`/api/analytics/ecosystems/${ecosystemId}/agent-performance`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEcosystemAgentPerformance', ecosystemId })
    throw error
  }
}

export const getEcosystemUserEngagement = async (ecosystemId: number): Promise<any> => {
  try {
    const response = await api.get(`/api/analytics/ecosystems/${ecosystemId}/user-engagement`)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEcosystemUserEngagement', ecosystemId })
    throw error
  }
}

// ============================================================================
// ADDITIONAL INTERFACES FOR ANALYTICS DASHBOARD
// ============================================================================

export interface LogStats {
  total_errors: number
  total_warnings: number
  total_info: number
  recent_errors: Array<{
    timestamp: string
    level: string
    message: string
    error_type?: string
    context?: any
  }>
  performance_metrics: {
    avg_response_time: number
    total_requests: number
    error_rate: number
  }
}

export interface Settings {
  // Placeholder for settings interface
  providers_config?: Record<string, any>
  available_models?: Record<string, any[]>
}

export const getSettings = () =>
  api.get<Settings>('/api/settings')

export const getProviders = () =>
  api.get<Record<string, any>>('/api/settings/providers')

export const getDefaultModels = () =>
  api.get<Record<string, string>>('/api/settings/default-models')

export const getProviderFullConfig = (provider: string) =>
  api.get<Record<string, any>>(`/api/settings/providers/${provider}/full-config`)

export const getProviderModels = (provider: string) =>
  api.get<Record<string, any>>(`/api/settings/providers/${provider}/models`)

// --- Local image model manager (browse + pull installed/installable local image models) ---
export interface LocalImageModelEntry {
  id: string
  installed: boolean
  size_class: string
  description?: string | null
}
export interface LocalImageModelsResponse {
  applicable: boolean
  engine_reachable: boolean
  endpoint?: string | null
  reason?: string
  installed: LocalImageModelEntry[]
  installable: LocalImageModelEntry[]
}
export const getLocalImageModels = (ecosystemId?: number) =>
  api.get<LocalImageModelsResponse>(
    '/api/model-catalog/image-models',
    ecosystemId ? { params: { ecosystem_id: ecosystemId } } : undefined,
  )
export const installLocalImageModel = (name: string, ecosystemId?: number) =>
  api.post<{ accepted: boolean; job_id?: string; reason?: string }>(
    '/api/model-catalog/image-models/install',
    { name },
    ecosystemId ? { params: { ecosystem_id: ecosystemId } } : undefined,
  )

export const getLogStats = () =>
  api.get<LogStats>('/api/logs/stats')

export const updateSettings = (data: Settings) =>
  api.put<Settings>('/api/settings', data)

export const resetDatabase = () =>
  api.post<{ message: string }>('/api/settings/reset-database')

export const testModel = (provider: string, model: string, prompt: string) =>
  api.post<{ response: string; success: boolean }>(`/api/settings/providers/${provider}/models/${model}/test`, { prompt })

export const testModelStream = (provider: string, model: string, prompt: string) =>
  api.post<{ response: string; success: boolean }>(`/api/settings/providers/${provider}/models/${model}/test-stream`, { prompt })

export const testProviderConnection = (provider: string) =>
  api.post<{ success: boolean; message: string }>(`/api/settings/providers/${provider}/test-connection`)

export const clearLogs = () =>
  api.delete<{ message: string }>('/api/settings/logs')

export interface TestCatalogResponse {
  dynamic_tests: {
    suites: Array<{
      path: string
      name: string
      markers: string[]
      tests: any[]
      is_test_file: boolean
      suite_id?: number
      description?: string
    }>
    total_suites: number
    type: string
  }
  static_tests: {
    suites: Record<string, Array<{
      path: string
      name: string
      markers: string[]
      tests: any[]
      is_test_file: boolean
    }>>
    total_files: number
    type: string
  }
  generated_at: string
}

export interface TestSuiteSummary {
  id: number
  name: string
  slug: string
  category: string
  test_type: string
  ecosystem_id?: number | null
}

export interface TestSuite extends TestSuiteSummary {
  description?: string | null
  execution_mode: string
  schedule_cron?: string | null
  is_active: boolean
  requires_agents: boolean
  agent_ids: number[]
  test_config: Record<string, any>
  variables: Record<string, any>
  prompts: Record<string, any>
  timeout_seconds: number
  max_retries: number
  parallel_execution: boolean
  tags: string[]
  created_at: string
  updated_at: string
}

export interface TestPrompt {
  id: number
  name: string
  description?: string | null
  prompt_type: string
  content: string
  variables: Record<string, any>
  suite_id?: number | null
  agent_id?: number | null
  ecosystem_id?: number | null
  is_system_prompt: boolean
  priority: number
  is_active: boolean
  tags: string[]
  created_at?: string | null
  updated_at?: string | null
}

export interface TestVariable {
  id: number
  name: string
  description?: string | null
  value_type: string
  default_value?: string | null
  value?: string | null
  suite_id?: number | null
  ecosystem_id?: number | null
  is_global: boolean
  is_encrypted: boolean
  is_required: boolean
  validation_rules: Record<string, any>
  created_at?: string | null
  updated_at?: string | null
}

export interface CreateTestSuitePayload {
  name: string
  slug?: string
  description?: string
  category?: string
  test_type?: string
  execution_mode?: string
  schedule_cron?: string
  is_active?: boolean
  requires_agents?: boolean
  agent_ids?: number[]
  ecosystem_id?: number
  test_config?: Record<string, any>
  variables?: Record<string, any>
  prompts?: Record<string, any>
  timeout_seconds?: number
  max_retries?: number
  parallel_execution?: boolean
  tags?: string[]
}

export type UpdateTestSuitePayload = Partial<CreateTestSuitePayload>

export interface CreateTestPromptPayload {
  suite_id: number
  name: string
  content: string
  description?: string
  prompt_type?: string
  variables?: Record<string, any>
  is_system_prompt?: boolean
  priority?: number
  is_active?: boolean
  agent_id?: number
  ecosystem_id?: number
  tags?: string[]
}

export type UpdateTestPromptPayload = Partial<CreateTestPromptPayload>

export interface CreateTestVariablePayload {
  suite_id: number
  name: string
  variable_type: string
  default_value?: string
  value?: string
  description?: string
  is_required?: boolean
  is_global?: boolean
  is_encrypted?: boolean
  ecosystem_id?: number
  validation_rules?: Record<string, any>
}

export type UpdateTestVariablePayload = Partial<CreateTestVariablePayload>

export interface TestExecution {
  execution_id: string
  test_suite_id: number
  status: string
  execution_mode?: string | null
  triggered_by?: string | null
  start_time?: string | null
  end_time?: string | null
  duration_seconds?: number | null
  result_summary?: string | null
  success_count: number
  failure_count: number
  total_count: number
  created_at: string
  suite?: TestSuiteSummary | null
}

export interface TestExecutionList {
  total: number
  items: TestExecution[]
}

export interface PrerequisiteReport {
  can_run: boolean
  blocking_issues: string[]
  warnings: string[]
  missing_agents: Array<{
    id?: number
    name?: string
    reason: string
  }>
  missing_api_keys: string[]
  missing_ecosystem_config: string[]
  missing_providers: string[]
  available_agents: Array<{
    id: number
    name: string
    slug: string
    system_purpose?: string
  }>
  ecosystem_status?: {
    id: number
    name: string
    slug: string
    is_active: boolean
  }
  recommendations: string[]
}

export const getTestsCatalog = async (): Promise<TestCatalogResponse> => {
  const response = await api.get<TestCatalogResponse>('/api/tests/catalog')
  return response.data
}

export const getTestSuites = async (): Promise<TestSuite[]> => {
  const response = await api.get<TestSuite[]>('/api/tests/suites')
  return response.data
}

export const createTestSuite = async (data: CreateTestSuitePayload): Promise<TestSuite> => {
  const response = await api.post<TestSuite>('/api/tests/suites', data)
  return response.data
}

export const updateTestSuite = async (id: number, data: UpdateTestSuitePayload): Promise<TestSuite> => {
  const response = await api.put<TestSuite>(`/api/tests/suites/${id}`, data)
  return response.data
}

export const deleteTestSuite = async (id: number): Promise<{ message: string }> => {
  const response = await api.delete<{ message: string }>(`/api/tests/suites/${id}`)
  return response.data
}

export const getTestPrompts = async (): Promise<TestPrompt[]> => {
  const response = await api.get<TestPrompt[]>('/api/tests/prompts')
  return response.data
}

export const createTestPrompt = async (data: CreateTestPromptPayload): Promise<TestPrompt> => {
  const response = await api.post<TestPrompt>('/api/tests/prompts', data)
  return response.data
}

export const updateTestPrompt = async (id: number, data: UpdateTestPromptPayload): Promise<TestPrompt> => {
  const response = await api.put<TestPrompt>(`/api/tests/prompts/${id}`, data)
  return response.data
}

export const deleteTestPrompt = async (id: number): Promise<{ message: string }> => {
  const response = await api.delete<{ message: string }>(`/api/tests/prompts/${id}`)
  return response.data
}

export const getTestVariables = async (): Promise<TestVariable[]> => {
  const response = await api.get<TestVariable[]>('/api/tests/variables')
  return response.data
}

export const createTestVariable = async (data: CreateTestVariablePayload): Promise<TestVariable> => {
  const response = await api.post<TestVariable>('/api/tests/variables', data)
  return response.data
}

export const updateTestVariable = async (id: number, data: UpdateTestVariablePayload): Promise<TestVariable> => {
  const response = await api.put<TestVariable>(`/api/tests/variables/${id}`, data)
  return response.data
}

export const deleteTestVariable = async (id: number): Promise<{ message: string }> => {
  const response = await api.delete<{ message: string }>(`/api/tests/variables/${id}`)
  return response.data
}

export const executeTestSuite = async (data: {
  test_suite_id: number
  execution_mode?: string
  triggered_by?: string
  variables?: Record<string, any>
  ecosystem_slug?: string
}): Promise<TestExecution> => {
  const response = await api.post<TestExecution>('/api/tests/execute', data)
  return response.data
}

export const listTestExecutions = async (params?: {
  suite_id?: number
  status?: string
  triggered_by?: string
  limit?: number
  offset?: number
  order?: 'asc' | 'desc'
}): Promise<TestExecutionList> => {
  const response = await api.get<TestExecutionList>('/api/tests/executions', { params })
  return response.data
}

export const getTestExecutionStatus = async (executionId: string) => {
  const response = await api.get(`/api/tests/executions/${executionId}`)
  return response.data
}

export const cancelTestExecution = async (executionId: string): Promise<{ message: string }> => {
  const response = await api.post<{ message: string }>(`/api/tests/executions/${executionId}/cancel`, {})
  return response.data
}

export const getTestExecutionResults = async (executionId: string) => {
  const response = await api.get(`/api/tests/executions/${executionId}/results`)
  return response.data
}

export const validateTestPrerequisites = async (
  suiteId: number,
  ecosystemSlug?: string
): Promise<PrerequisiteReport> => {
  const response = await api.get<PrerequisiteReport>(
    `/api/tests/suites/${suiteId}/prerequisites`,
    { params: { ecosystem_slug: ecosystemSlug } }
  )
  return response.data
}

// ============================================================================
// CONTENT API FUNCTIONS
// ============================================================================

export const getContentList = () =>
  api.get<Content[]>('/api/content')

export const uploadContent = (agentId: number, file: File) => {
  const formData = new FormData()
  formData.append('agent_id', agentId.toString())
  formData.append('file', file)
  
  return api.post<Content>('/api/content', formData, {
    headers: {
      'Content-Type': 'multipart/form-data'
    }
  })
}

export const deleteContent = (id: number) =>
  api.delete<void>(`/api/content/${id}`)

// ============================================================================
// IMPORT API FUNCTIONS
// ============================================================================

export const scanAndImportAll = () =>
  api.post<{
    success: boolean
    message: string
    results: {
      ecosystems: any[]
      users: any[]
      agents: any[]
      errors: any[]
    }
  }>('/api/import/scan-and-import')

export const uploadCSV = (
  ecosystem: string,
  dataType: string,
  file: File
) => {
  const formData = new FormData()
  formData.append('ecosystem', ecosystem)
  formData.append('data_type', dataType)
  formData.append('file', file)
  
  return api.post<{
    success: boolean
    message: string
    file: string
    result: any
  }>('/api/import/upload-csv', formData, {
    headers: {
      'Content-Type': 'multipart/form-data'
    }
  })
}

export const getImportStatus = () =>
  api.get<{
    imports_directory_exists: boolean
    ecosystems: Array<{
      name: string
      files: {
        ecosystem?: { exists: boolean; size?: number; modified?: number }
        users?: { exists: boolean; size?: number; modified?: number }
        agents?: { exists: boolean; size?: number; modified?: number }
      }
    }>
  }>('/api/import/status')

export const getCSVTemplate = (dataType: string) =>
  api.get<{ csv_template: string }>(`/api/import/template/${dataType}`)

export const deleteEcosystemImports = (ecosystemName: string) =>
  api.delete<{
    success: boolean
    message: string
    deleted_files: string[]
  }>(`/api/import/ecosystem/${ecosystemName}`)

// ============================================================================
// PLACEHOLDER INTERFACES FOR COMPATIBILITY
// ============================================================================

export interface Metrics {
  // Placeholder for metrics interface
}

export interface RLHFSignal {
  // Placeholder for RLHF signal interface
}

export interface AgentRead {
  id: number
  name: string
  persona?: string
  instructions?: string
  model?: string
  provider?: string
  tools?: any
  confidence?: number
  memory_scope?: string
  enabled?: boolean
  is_platform_agent?: boolean
  ecosystem_id?: number
  slug?: string
  resource_refs?: Record<string, any>
  display_name: string
}

export interface AgentCreate {
  name: string
  persona?: string
  instructions?: string
  model?: string
  provider?: string
  tools?: any
  confidence?: number
  memory_scope?: string
  enabled?: boolean
  is_platform_agent?: boolean
}

export interface AgentUpdate {
  name?: string
  persona?: string
  instructions?: string
  model?: string
  provider?: string
  tools?: any
  confidence?: number
  memory_scope?: string
  enabled?: boolean
  is_platform_agent?: boolean
}

export interface Task {
  task_id: string
  created_by: string
  provider: string
  action_type: string
  description: string
  input_data?: any
  scheduled_for?: string
  requires_approval?: boolean
  status?: string
  result?: string
  resource_refs?: Record<string, any>
  display_name: string
  // RAG-specific fields for progress tracking
  rag_progress?: number
  rag_metadata?: {
    processing_stage?: string
    progress?: number
    stage_details?: string
    content_id?: number
    collection_name?: string
    chunks_created?: number
    processing_time?: number
  }
  rag_result_summary?: string
  rag_retry_count?: number
  rag_max_retries?: number
}

export interface TaskCreate {
  created_by: string
  provider: string
  action_type: string
  description: string
  input_data?: any
  scheduled_for?: string
  requires_approval?: boolean
}

export interface MemoryEntry {
  id: string
  content: string
  created_at: string
}

export type SessionStatus = 'active' | 'completed' | 'terminated' | 'transferred' | 'expired' | 'paused'
export type SessionEndReason = 'resolved' | 'user_ended' | 'agent_ended' | 'timeout' | 'max_turns' | 'max_duration' | 'error' | 'transferred' | 'policy_violation' | 'system_shutdown'

export interface Conversation {
  id: number
  slug: string  // URL-safe identifier for external references
  agent_id: number
  ecosystem_id: number
  title?: string
  status: string
  // Session lifecycle fields
  session_status?: SessionStatus
  ended_at?: string | null
  ended_reason?: SessionEndReason | null
  end_summary?: string | null
  handoff_target_type?: string | null
  handoff_target_id?: string | null
  created_at: string
  updated_at: string
  last_activity_at?: string | null
  last_message_at?: string | null
  last_user_message_at?: string | null
  last_assistant_message_at?: string | null
  last_message_id?: number | null
  message_count: number
  first_message?: string
  agent_name?: string
  agent_persona?: string
  conversation_metadata?: any
  // Multi-agent fields
  conversation_type?: string
  participants?: Array<{id: number, type: string, role: string, name?: string, slug?: string}>
  orchestration_mode?: string
  active_participant_id?: number
  active_participant_type?: string
  resource_refs?: Record<string, any>
  display_name: string
}

export interface Message {
  id: number
  conversation_id: number
  role: string
  content: string
  created_at: string
  metadata?: any
  // Multi-agent conversation fields
  sender?: string  // "user", "agent", "system"
  sender_id?: number  // ID of sender (user or agent)
  sender_type?: string  // "user", "agent", "system"
  source_agent_id?: number  // For agent-agent conversations
  target_agent_id?: number  // For agent-agent conversations
  conversation_type?: string  // "user-agent" or "agent-agent"
  // Agent details for agent-agent conversations
  source_agent?: {id: number, name: string, slug: string}
  target_agent?: {id: number, name: string, slug: string}
  // Per-message cost (populated on the message list/window read endpoints).
  cost_usd?: number | null
  cost_status?: 'known' | 'estimated' | 'unknown' | null
}

export interface ConversationCreateRequest {
  agent_id: number
  title?: string
  ecosystem_id?: number
  idempotency_key?: string
  context?: {
    source?: string
    source_url?: string
    source_component?: string
    source_description?: string
    origin?: string
    modality?: string
    surface?: string
    audience?: string
    transport?: string
    task_id?: number
    workflow_id?: number
    extra?: Record<string, any>
  }
}

export interface PublicConversationCreateRequest {
  source?: string
  source_url?: string
  source_component?: string
  source_description?: string
  origin?: string
  modality?: string
  surface?: string
  audience?: string
  transport?: string
  guest_visibility?: 'public' | 'private'
  extra?: Record<string, any>
  opening?: 'none' | 'assistant_first'
}

export interface PublicConversationCreateResponse {
  conversation_id: number
  id?: number
  bug_report_id?: number
  bug_reference_code?: string
  opening_pending?: boolean
  [key: string]: any
}

export interface MessageCreateRequest {
  role: string
  content: string
  content_type?: string
  metadata?: any
}

export interface ConversationAnalytics {
  // Placeholder for conversation analytics interface
}

export interface Content {
  id: number
  agent_id: number
  ecosystem_id?: number
  filename: string
  path: string
  uploaded_at: string
  resource_refs?: Record<string, any>
  display_name: string
}

export interface ConversationDetailResponse {
  id: number;
  agent_id: number;
  ecosystem_id: number;
  title?: string;
  status: string;
  // Session lifecycle fields
  session_status?: SessionStatus;
  ended_at?: string | null;
  ended_reason?: SessionEndReason | null;
  end_summary?: string | null;
  handoff_target_type?: string | null;
  handoff_target_id?: string | null;
  execution_paused?: boolean;
  execution_paused_reason?: string | null;
  created_at: string;
  updated_at: string;
  conversation_metadata?: any;
  message_count: number;
  messages: Message[];
  agent: AgentRead;
  ecosystem: {
    id: number;
    name: string;
    slug: string;
  };
  created_by_user_id: number;
  created_by_username?: string;
  // Multi-agent fields
  conversation_type?: string;
  participants?: Array<{id: number, type: string, role: string, name?: string, slug?: string}>;
  orchestration_mode?: string;
  active_participant_id?: number;
  active_participant_type?: string;
  visibility: string;
  share_link_token?: string | null;
  share_link_expires_at?: string | null;
  share_link_password_required?: boolean;
  resource_refs?: Record<string, any>;
  display_name: string;
}

export interface MessageResponse {
  id: number;
  conversation_id: number;
  role: string;
  content: string;
  created_at: string;
  updated_at: string;
  metadata?: {
    tool_usage?: string;
    reasoning?: string;
    tokens_used?: number;
    cost?: number;
  };
}

export interface ScheduledTask {
  task_id: string;
  task_type: string;
  name: string;
  schedule?: string;
  priority: string;
  category: string;
  ecosystem_id?: number;
  created_by_user_id?: number;
  created_by_agent_id?: number;
  target_agent_id?: number;
  message_content?: string;
  message_preview?: string;
  function_name?: string;
  function_params?: any;
  status: string;
  is_paused: boolean;
  last_run?: string;
  next_run?: string;
  result?: any;
  error?: string;
  created_at: string;
  updated_at: string;
}

export const getPlatformMonitoring = () =>
  api.get<{
    success: boolean
    data: {
      timestamp: string
      system: {
        cpu: {
          usage_percent: number
          count: number
          frequency_mhz?: number
          load_average?: number[]
        }
        memory: {
          total_gb: number
          available_gb: number
          used_gb: number
          usage_percent: number
          free_gb: number
        }
        disk: {
          total_gb: number
          used_gb: number
          free_gb: number
          usage_percent: number
          read_bytes: number
          write_bytes: number
        }
        network: {
          bytes_sent: number
          bytes_recv: number
          packets_sent: number
          packets_recv: number
        }
        process: {
          cpu_percent: number
          memory_percent: number
          memory_info_mb: {
            rss: number
            vms: number
          }
          num_threads: number
          num_fds?: number
        }
        system: {
          uptime_seconds: number
          boot_time: number
        }
      }
      database: {
        table_sizes: Record<string, { size: string; size_bytes: number }>
        row_counts: Record<string, number>
        active_connections: number
        slow_queries: Array<{
          query: string
          mean_time: number
          calls: number
        }>
        database_size: string
        database_size_bytes: number
        total_tables: number
        total_rows: number
      }
      application: {
        activity_24h: {
          messages: number
          conversations: number
          users: number
          agents: number
        }
        performance: {
          avg_response_time_ms: number
          error_rate_percent: number
          active_conversations: number
        }
        totals: {
          total_users: number
          total_agents: number
          total_conversations: number
          total_messages: number
          total_ecosystems: number
        }
      }
      health_status: string
      history_size: number
    }
    timestamp: string
  }>('/api/admin/platform-monitoring')

// Backwards compatibility alias
export const getSystemMonitoring = getPlatformMonitoring

export const getPlatformMonitoringHistory = () =>
  api.get<{
    success: boolean
    data: {
      history: Array<{
        timestamp: string
        system: any
        database: any
        application: any
        health_status: string
      }>
      total_measurements: number
      max_history_size: number
    }
    timestamp: string
  }>('/api/admin/platform-monitoring/history')

// Backwards compatibility alias
export const getSystemMonitoringHistory = getPlatformMonitoringHistory

// ============================================================================
// TOOLS API FUNCTIONS
// ============================================================================

export interface ToolRegistry {
  tool_id: string
  name: string
  description?: string
  category: string
  provider?: string
  permission_level: string
  ecosystem_restricted: boolean
  requires_permissions?: string[]
  implemented: boolean
  system_level_enabled: boolean
  ecosystem_level_enabled: boolean
  agent_level_enabled: boolean
  async_support: boolean
  streaming_support: boolean
  capabilities: string[]
  config_schema?: any
  prompt_template?: string
  rate_limits?: any
  validation_schema?: any
}

export interface EcosystemToolConfig {
  tool_id: string
  name: string
  description?: string
  category: string
  provider?: string
  is_enabled: boolean
  config_data: any
  api_keys: Record<string, string>
  usage_limits: any
  capabilities: string[]
  when_to_use_prompt?: string
  how_to_use_prompt?: string
  system_prompt_addition?: string
  ecosystem_restricted?: boolean
}

export interface AgentToolConfig {
  tool_id: string
  name: string
  description?: string
  category: string
  provider?: string
  is_enabled: boolean
  when_to_use_prompt?: string
  how_to_use_prompt?: string
  system_prompt_addition?: string
  capabilities: string[]
}

export interface ToolAnalytics {
  tool_id: string
  ecosystem_id?: number
  agent_id?: number
  usage_count: number
  success_count: number
  error_count: number
  success_rate: number
  avg_response_time_ms?: number
  last_used_at?: string
}

export interface ToolsSummary {
  total_tools: number
  implemented_tools: number
  system_enabled_tools: number
  ecosystem_enabled_tools: number
  agent_enabled_tools: number
  categories: string[]
  providers: string[]
  capabilities: string[]
  tools_by_category: Record<string, number>
}

export interface ToolConfigRequest {
  is_enabled: boolean
  config_data?: any
  api_keys?: Record<string, string>
  usage_limits?: any
  when_to_use_prompt?: string
  how_to_use_prompt?: string
  system_prompt_addition?: string
}

export interface AgentToolConfigRequest {
  is_enabled: boolean
  when_to_use_prompt?: string
  how_to_use_prompt?: string
  system_prompt_addition?: string
}

// Tool Registry Endpoints
export const getToolRegistry = (params?: {
  include_unimplemented?: boolean
  category?: string
  provider?: string
  capability?: string
}) =>
  api.get<ToolRegistry[]>('/api/tools/registry', { params })

export const getToolById = (toolId: string) =>
  api.get<ToolRegistry>(`/api/tools/registry/${toolId}`)

export const getToolsSummary = () =>
  api.get<ToolsSummary>('/api/tools/summary')

// Ecosystem Tool Configuration
export const getEcosystemTools = (ecosystemSlug: string) =>
  api.get<EcosystemToolConfig[]>(`/api/ecosystems/${ecosystemSlug}/tools`)

export const configureEcosystemTool = (ecosystemSlug: string, toolId: string, config: ToolConfigRequest) =>
  api.post<{ message: string }>(`/api/ecosystems/${ecosystemSlug}/tools/${toolId}/configure`, config)

// Agent Tool Configuration
export const getAgentTools = (agentId: number) =>
  api.get<AgentToolConfig[]>(`/api/tools/agent/${agentId}`)

export const configureAgentTool = (agentId: number, toolId: string, config: AgentToolConfigRequest) =>
  api.post<{ message: string }>(`/api/tools/agent/${agentId}/configure/${toolId}`, config)

// Tool Analytics
export const getToolAnalytics = (params?: {
  tool_id?: string
  ecosystem_id?: number
}) =>
  api.get<ToolAnalytics[]>('/api/tools/analytics', { params })

// Tool Testing
export const testTool = (toolId: string, testData: any) =>
  api.post<{
    tool_id: string
    status: string
    message: string
    result: any
  }>(`/api/tools/test/${toolId}`, testData)

// Tool Capabilities
export const getToolCapabilities = () =>
  api.get<{ capabilities: string[] }>('/api/tools/capabilities')

export const updateToolRegistrySettings = (toolId: string, settings: Record<string, any>) =>
  api.put<{ message: string }>(`/api/tools/registry/${toolId}/settings`, settings)

// ============================================================================
// OAUTH2 API FUNCTIONS
// ============================================================================


// OAuth2 Client Management
export const getOAuth2Clients = () =>
  api.get<OAuth2ClientResponse[]>('/api/oauth/clients')

export const createOAuth2Client = (clientData: OAuth2ClientCreate) =>
  api.post<OAuth2ClientResponse>('/api/oauth/clients', clientData)

export const updateOAuth2Client = (clientId: string, clientData: OAuth2ClientUpdate) =>
  api.put<OAuth2ClientResponse>(`/api/oauth/clients/${clientId}`, clientData)

export const deactivateOAuth2Client = (clientId: string) =>
  api.delete<{ message: string }>(`/api/oauth/clients/${clientId}`)

// OAuth2 Health Check
export const getOAuth2Health = () =>
  api.get<OAuth2HealthCheck>('/api/oauth/health')

// OAuth2 Authorization Flow
export const getOAuth2AuthorizationUrl = (params: {
  response_type: string;
  client_id: string;
  redirect_uri: string;
  scope: string;
  state?: string;
}) => {
  const searchParams = new URLSearchParams(params);
  return `/oauth/authorize?${searchParams.toString()}`;
}

/**
 * Exchange OAuth2 authorization code for tokens (internal LaborForge frontend).
 * Uses secure server-side token exchange - no client_secret required from frontend.
 */
export const exchangeOAuth2Code = (code: string, redirectUri: string) =>
  api.post<OAuth2TokenResponse>('/api/oauth/internal-token-exchange', {
    code,
    redirect_uri: redirectUri,
  })

/**
 * Exchange OAuth2 authorization code for tokens (external OAuth2 clients).
 * External clients must provide their own client credentials.
 */
export const exchangeOAuth2CodeExternal = (
  code: string,
  redirectUri: string,
  clientId: string,
  clientSecret: string
) =>
  api.post<OAuth2TokenResponse>('/api/oauth/token', {
    grant_type: 'authorization_code',
    code,
    redirect_uri: redirectUri,
    client_id: clientId,
    client_secret: clientSecret,
  })

export const getOAuth2UserInfo = (accessToken: string) =>
  api.get<OAuth2UserInfo>('/api/oauth/userinfo', {
    headers: {
      'Authorization': `Bearer ${accessToken}`
    }
  })

// OAuth2 Token Refresh
export const refreshOAuth2Token = (refreshToken: string, clientId: string, clientSecret: string) =>
  api.post<OAuth2TokenResponse>('/api/oauth/token', {
    grant_type: 'refresh_token',
    refresh_token: refreshToken,
    client_id: clientId,
    client_secret: clientSecret
  })

// ============================================================================
// VOICE API
// ============================================================================

export interface VoiceInfo {
  voice_id: string
  name: string
  category: string
  description: string
  preview_url: string
  free_users_allowed: boolean
}

export interface VoiceProviderResponse {
  voices: VoiceInfo[]
  provider: string
  supports_voice: boolean
  total_voices: number
  message?: string
}

// Get available voices from a voice-capable provider
export const getProviderVoices = (provider: string) =>
  api.get<VoiceProviderResponse>(`/api/settings/providers/${provider}/voices`)

// ============================================================================
// FOCUS STATUS API
// ============================================================================

export interface FocusStatus {
  id: number
  entity_type: 'agent' | 'ecosystem'
  entity_id: number
  status_text: string
  created_at: string
  updated_at: string
}

export interface FocusStatusCreate {
  entity_type: 'agent' | 'ecosystem'
  entity_id: number
  status_text: string
}

export interface FocusStatusUpdate {
  status_text: string
}

// Get focus status for an agent
export const getAgentFocusStatus = (agentId: number) =>
  api.get<FocusStatus | null>(`/api/focus-status/agent/${agentId}`)

// Get focus status for an ecosystem
export const getEcosystemFocusStatus = (ecosystemId: number) =>
  api.get<FocusStatus | null>(`/api/focus-status/ecosystem/${ecosystemId}`)

// Create or update focus status
export const createOrUpdateFocusStatus = (data: FocusStatusCreate) =>
  api.post<FocusStatus>('/api/focus-status/', data)

// Update agent focus status
export const updateAgentFocusStatus = (agentId: number, data: FocusStatusUpdate) =>
  api.put<FocusStatus>(`/api/focus-status/agent/${agentId}`, data)

// Update ecosystem focus status
export const updateEcosystemFocusStatus = (ecosystemId: number, data: FocusStatusUpdate) =>
  api.put<FocusStatus>(`/api/focus-status/ecosystem/${ecosystemId}`, data)

// Delete agent focus status
export const deleteAgentFocusStatus = (agentId: number) =>
  api.delete(`/api/focus-status/agent/${agentId}`)

// Delete ecosystem focus status
export const deleteEcosystemFocusStatus = (ecosystemId: number) =>
  api.delete(`/api/focus-status/ecosystem/${ecosystemId}`)

// ============================================================================
// SUMMARIES API FUNCTIONS
// ============================================================================

export const getSummaries = (params?: {
  subject_type?: string
  sentiment?: string
  limit?: number
}) => api.get<{ summaries: SummaryRead[] }>('/api/summaries/', { params })

export const getSummaryBySubject = (subjectType: string, subjectId: number) =>
  api.get<SummaryRead>(`/api/summaries/by-subject/${subjectType}/${subjectId}`)

export const sendSummaryFeedback = (summaryId: number, feedback: 'helpful' | 'unhelpful') =>
  api.post(`/api/summaries/${summaryId}/feedback`, null, { params: { feedback } })

// ============================================================================
// MODEL CAPABILITY VALIDATION API FUNCTIONS
// ============================================================================

export interface ModelCapabilityValidationRequest {
  provider: string
  model: string
  required_capabilities?: string[]
  has_tools?: boolean
  tool_count?: number
}

export interface ModelCapabilityValidationResponse {
  is_valid: boolean
  model: string
  provider: string
  required_capabilities: string[]
  missing_capabilities: string[]
  warnings: string[]
  source: string
  capabilities_summary?: {
    found: boolean
    provider: string
    model: string
    display_name?: string
    capabilities?: Record<string, boolean>
    context_window?: number
    is_deprecated?: boolean
    last_updated?: string
    source: string
  }
}

export interface ModelCapabilitySummary {
  found: boolean
  provider: string
  model: string
  display_name?: string
  capabilities: Record<string, boolean>
  context_window?: number
  is_deprecated?: boolean
  last_updated?: string
  source: string
}

/**
 * Validate that a model supports required capabilities.
 * Use this before saving agent model selections to catch incompatibilities early.
 */
export const validateModelCapabilities = (data: ModelCapabilityValidationRequest) =>
  api.post<ModelCapabilityValidationResponse>('/api/settings/models/validate-capabilities', data)

/**
 * Get capability summary for a model.
 */
export const getModelCapabilities = (provider: string, modelName: string) =>
  api.get<ModelCapabilitySummary>(`/api/settings/models/${provider}/${encodeURIComponent(modelName)}/capabilities`)

// ============================================================================
// UNIFIED CREDENTIALS API
// ============================================================================

export interface ProviderCredentialResponse {
  provider: string
  has_api_key: boolean
  api_key_masked: string | null
  custom_endpoint: string | null
  custom_config: Record<string, any> | null
  is_configured: boolean
  source_ecosystem_id: number | null
  source: 'ecosystem' | 'cascade' | null
}

export interface CredentialTestResult {
  provider: string
  status: 'configured' | 'not_configured' | 'invalid'
  is_configured: boolean
  has_api_key: boolean
  has_endpoint: boolean
  has_config: boolean
  source_ecosystem_id: number | null
  error: string | null
}

export interface CredentialSummary {
  ecosystem_id: number
  providers: { count: number; cascaded: number }
  mcp_servers: { count: number }
  tools: { count: number; cascaded: number }
  oauth: { count: number }
  system: { count: number; cascaded: number }
}

/**
 * List all configured provider credentials
 */
export const listProviderCredentials = (includeCascaded = true) =>
  api.get<ProviderCredentialResponse[]>('/api/credentials/providers', {
    params: { include_cascaded: includeCascaded }
  })

/**
 * Get credentials for a specific provider
 */
export const getProviderCredentials = (provider: string) =>
  api.get<ProviderCredentialResponse>(`/api/credentials/providers/${provider}`)

/**
 * Set credentials for a provider
 */
export const setProviderCredentials = (
  provider: string,
  apiKey: string,
  customEndpoint?: string,
  customConfig?: Record<string, any>
) =>
  api.post(`/api/credentials/providers/${provider}`, {
    api_key: apiKey,
    custom_endpoint: customEndpoint,
    custom_config: customConfig
  })

/**
 * Delete credentials for a provider
 */
export const deleteProviderCredentials = (provider: string) =>
  api.delete(`/api/credentials/providers/${provider}`)

/**
 * Test provider credentials
 */
export const testProviderCredentials = (provider: string) =>
  api.post<CredentialTestResult>(`/api/credentials/test/${provider}`)

/**
 * Get credential summary for ecosystem
 */
export const getCredentialSummary = () =>
  api.get<CredentialSummary>('/api/credentials/summary')

/**
 * Get MCP server credentials
 */
export const getMCPCredentials = (serverId: number) =>
  api.get(`/api/credentials/mcp/${serverId}`)

/**
 * Set MCP server credentials
 */
export const setMCPCredentials = (serverId: number, credentials: Record<string, string>) =>
  api.post(`/api/credentials/mcp/${serverId}`, { credentials })

/**
 * Delete MCP server credentials
 */
export const deleteMCPCredentials = (serverId: number) =>
  api.delete(`/api/credentials/mcp/${serverId}`)

/**
 * Get tool credentials
 */
export const getToolCredentials = (toolName: string) =>
  api.get(`/api/credentials/tools/${toolName}`)

/**
 * Set tool credentials
 */
export const setToolCredentials = (toolName: string, apiKey: string) =>
  api.post(`/api/credentials/tools/${toolName}`, { api_key: apiKey })

// ============================================================================
// SSO (SINGLE SIGN-ON) API
// ============================================================================

export interface SSOProvider {
  provider_name: string
  is_active: boolean
  scopes: string[]
  ecosystem_id: number | null
}

/**
 * List available SSO providers
 */
export const getSSOProviders = (ecosystemId?: number) =>
  api.get<SSOProvider[]>('/api/sso/providers', {
    params: ecosystemId ? { ecosystem_id: ecosystemId } : {}
  })

/**
 * Get SSO provider configuration
 */
export const getSSOProvider = (providerName: string, ecosystemId?: number) =>
  api.get<SSOProvider>(`/api/sso/providers/${providerName}`, {
    params: ecosystemId ? { ecosystem_id: ecosystemId } : {}
  })

/**
 * Initiate SSO login flow (redirects to OAuth provider)
 */
export const initiateSSO = (providerName: string, ecosystemId?: number, redirectUri?: string) => {
  const params: Record<string, any> = {}
  if (ecosystemId) params.ecosystem_id = ecosystemId
  if (redirectUri) params.redirect_uri = redirectUri
  
  // This will redirect, so we return the full URL
  const baseURL = api.defaults.baseURL || window.location.origin
  const queryString = new URLSearchParams(params).toString()
  return `${baseURL}/api/sso/auth/${providerName}${queryString ? `?${queryString}` : ''}`
}

/**
 * Link OAuth provider to existing account
 */
export const linkSSOProvider = (providerName: string, password: string) =>
  api.post<{ message: string }>(`/api/sso/link/${providerName}`, {
    provider_name: providerName,
    password
  })

/**
 * Unlink OAuth provider from account
 */
export const unlinkSSOProvider = (providerName: string, password: string) =>
  api.post<{ message: string }>(`/api/sso/unlink/${providerName}`, { password })

// ============================================================================
// MFA (Multi-Factor Authentication) API
// ============================================================================

export interface MFAStatus {
  enabled: boolean
  enabled_at: string | null
  last_used_at: string | null
  backup_codes_remaining: number
}

export interface MFASetupResponse {
  secret: string
  qr_uri: string
  backup_codes: string[]
}

export interface MFAVerifyResponse {
  success: boolean
  code_type: 'totp' | 'backup'
  backup_codes_remaining: number | null
}

/**
 * Get MFA status for current user
 */
export const getMFAStatus = () =>
  api.get<MFAStatus>('/api/auth/mfa/status')

/**
 * Setup MFA - generates secret and backup codes
 */
export const setupMFA = () =>
  api.post<MFASetupResponse>('/api/auth/mfa/setup')

/**
 * Enable MFA by verifying initial TOTP code
 */
export const enableMFA = (code: string) =>
  api.post<{ message: string; enabled: boolean }>('/api/auth/mfa/enable', { code })

/**
 * Verify MFA code (for step-up auth)
 */
export const verifyMFA = (code: string) =>
  api.post<MFAVerifyResponse>('/api/auth/mfa/verify', { code })

/**
 * Disable MFA (requires password)
 */
export const disableMFA = (password: string) =>
  api.post<{ message: string; enabled: boolean }>('/api/auth/mfa/disable', { password })

/**
 * Regenerate backup codes (requires MFA verification)
 */
export const regenerateBackupCodes = (code: string) =>
  api.post<{ backup_codes: string[]; remaining_count: number }>('/api/auth/mfa/backup-codes/regenerate', { code })

/**
 * Get backup codes count
 */
export const getBackupCodesCount = () =>
  api.get<{ remaining: number; enabled: boolean }>('/api/auth/mfa/backup-codes/count')

// ============================================================================
// SITEWIDE NOTICES API
// ============================================================================

export interface SitewideNotice {
  id: number
  ecosystem_id: number | null
  title: string
  message: string
  severity: 'info' | 'warning' | 'error' | 'critical'
  priority: number
  is_dismissable: boolean
  is_active: boolean
  action_url: string | null
  action_label: string | null
  action_buttons: Array<{ label: string; url: string; variant?: string }>
  notice_type: string
  metadata: Record<string, any>
  starts_at: string | null
  expires_at: string | null
  created_at: string
  updated_at: string | null
  created_by_user_id: number | null
  created_by_agent_id: number | null
  is_platform_wide: boolean
  is_dismissed: boolean
}

export interface CapabilityHintsSummary {
  active: boolean
  impact_level: 'none' | 'soft' | 'elevated' | 'hard'
  capability_hints: string[]
  states: Array<Record<string, any>>
  task_rules: Record<string, any>
  gate_status: Record<string, any>
  display: {
    title: string
    message: string
    state_type: string | null
    status: string
  }
  degradation: DegradationSummary
}

export interface DegradationSummary {
  active: boolean
  scope: 'none' | 'platform' | 'ecosystem' | 'agent' | 'provider'
  entity_id: number | null
  status: 'healthy' | 'degraded' | 'disabled' | 'maintenance'
  tier: string
  title: string
  message: string
  reason: string
  blocked_capabilities: string[]
  available_capabilities: string[]
  provider_issues: Array<{
    provider: string
    model: string | null
    state: string
    last_error_type: string | null
    opened_at: string | null
  }>
  degraded_ecosystems: Array<Record<string, any>>
  degraded_agents: Array<Record<string, any>>
  admin_impacted: boolean
  provider_budget_active: boolean
}

export interface NoticeCreateRequest {
  title: string
  message: string
  severity?: 'info' | 'warning' | 'error' | 'critical'
  priority?: number
  is_dismissable?: boolean
  is_active?: boolean
  action_url?: string | null
  action_label?: string | null
  action_buttons?: Array<{ label: string; url: string; variant?: string }>
  notice_type?: string
  metadata?: Record<string, any>
  starts_at?: string | null
  expires_at?: string | null
  ecosystem_id?: number | null  // null = platform-wide
}

export interface NoticeUpdateRequest {
  title?: string
  message?: string
  severity?: 'info' | 'warning' | 'error' | 'critical'
  priority?: number
  is_dismissable?: boolean
  is_active?: boolean
  action_url?: string | null
  action_label?: string | null
  action_buttons?: Array<{ label: string; url: string; variant?: string }>
  notice_type?: string
  metadata?: Record<string, any>
  starts_at?: string | null
  expires_at?: string | null
}

/**
 * Get active sitewide notices for current user/ecosystem
 */
export const getSitewideNotices = (includeDismissed = false, ecosystemId?: number | null) =>
  api.get<SitewideNotice[]>('/api/notices', {
    params: {
      include_dismissed: includeDismissed,
      ...(ecosystemId !== undefined ? { ecosystem_id: ecosystemId } : {})
    }
  })

/**
 * Dismiss a notice for the current user
 */
export const dismissNotice = (noticeId: number) =>
  api.post<{ success: boolean; message: string }>(`/api/notices/${noticeId}/dismiss`)

/**
 * Create a new notice (admin only)
 */
export const createNotice = (data: NoticeCreateRequest) =>
  api.post<SitewideNotice>('/api/notices', data)

/**
 * Update an existing notice (admin only)
 */
export const updateNotice = (noticeId: number, data: NoticeUpdateRequest) =>
  api.put<SitewideNotice>(`/api/notices/${noticeId}`, data)

/**
 * Delete a notice (admin only)
 */
export const deleteNotice = (noticeId: number) =>
  api.delete<{ success: boolean; message: string }>(`/api/notices/${noticeId}`)

/**
 * List all notices for management (admin only)
 */
export const listAllNotices = (options?: {
  ecosystem_id?: number
  include_inactive?: boolean
  platform_only?: boolean
}) =>
  api.get<SitewideNotice[]>('/api/notices/all', { params: options })

export const getCapabilityHints = (ecosystemId?: number | null) =>
  api.get<CapabilityHintsSummary>('/api/notices/capability-hints', {
    params: ecosystemId !== undefined ? { ecosystem_id: ecosystemId } : undefined
  })

// ============================================================================
// Jobs App Store (Job Stacks)
// ============================================================================

export const getJobsCatalog = () => api.get<JobTemplateRead[]>('/api/jobs/catalog')

export const listEcosystemJobInstalls = (ecosystemSlug: string) =>
  api.get<JobInstallRead[]>(`/api/ecosystems/${ecosystemSlug}/jobs`)

export const installEcosystemJobRelease = (
  ecosystemSlug: string,
  payload: { template_id?: number; release_id?: number; version?: string; install_config_overrides?: Record<string, any> }
) => api.post<JobInstallRead>(`/api/ecosystems/${ecosystemSlug}/jobs/install`, payload)

export const getAgentJobStack = (agentId: number) =>
  api.get<AgentJobAssignmentRead[]>(`/api/agents/${agentId}/jobs`)

export const replaceAgentJobStack = (agentId: number, assignments: AgentJobAssignmentUpsert[]) =>
  api.put<AgentJobAssignmentRead[]>(`/api/agents/${agentId}/jobs`, { assignments })

export const publishJobTemplate = (templateId: number, payload?: { visibility?: string }) =>
  api.post(`/api/jobs/${templateId}/publish`, payload || { visibility: 'public' })

export const createJobTemplate = (payload: {
  slug?: string
  display_name: string
  description?: string
  category?: string
  visibility?: string
  assignability?: string
  mcp_requirements?: Record<string, any>
  tool_policy?: Record<string, any>
}) => api.post<{ template: JobTemplateRead; release: { id: number; version: string } }>(`/api/jobs`, payload)

export const updateJobTemplate = (
  templateId: number,
  payload: Partial<{
    display_name: string
    description: string | null
    category: string | null
    visibility: string
    assignability: string
    mcp_requirements: Record<string, any>
    tool_policy: Record<string, any>
  }>
) => api.put<JobTemplateRead>(`/api/jobs/${templateId}`, payload)

export const deleteJobTemplate = (templateId: number) => api.delete<{ success: boolean }>(`/api/jobs/${templateId}`)

export const updateEcosystemJobInstall = (
  ecosystemSlug: string,
  installId: number,
  payload: Partial<{ status: string; install_config_overrides: Record<string, any> }>
) => api.put<JobInstallRead>(`/api/ecosystems/${ecosystemSlug}/jobs/${installId}`, payload)

export const uninstallEcosystemJobInstall = (ecosystemSlug: string, installId: number) =>
  api.delete<{ success: boolean }>(`/api/ecosystems/${ecosystemSlug}/jobs/${installId}`)

// ============================================================================
// Contextual Artifacts (Podcast Mode)
// ============================================================================

interface ContextualArtifactsRequest {
  message_content: string
  conversation_context?: string[]
  max_artifacts?: number
  min_relevance?: number
  agent_id?: number
  conversation_id?: number
}

// ContextualArtifact + ContextualArtifactsResponse live in ../types/artifacts
// (the canonical, strongly-typed union). This module previously redeclared a
// flat, incompatible duplicate whose display_type was `string` and which had no
// `data` field, so its artifacts were not assignable to the `Artifact[]` state
// in ChatPage/PublicChatPage (TS2345). Use the canonical response type.

/**
 * Fetch contextual artifacts for a message in podcast mode.
 * Analyzes the message content to surface relevant definitions, content links,
 * and semantic matches from the ecosystem's knowledge base.
 */
export const getContextualArtifacts = async (
  request: ContextualArtifactsRequest
): Promise<ContextualArtifactsResponse> => {
  try {
    const response = await api.post<ContextualArtifactsResponse>(
      '/api/contextual-artifacts/analyze',
      request
    )
    return response.data
  } catch (error) {
    console.error('Failed to fetch contextual artifacts:', error)
    return {
      success: false,
      artifacts: [],
      keywords_extracted: [],
      message: 'Failed to fetch contextual artifacts'
    }
  }
}

/**
 * Extract keywords from text for contextual analysis.
 */
export const extractKeywords = async (text: string): Promise<{ success: boolean; keywords: string[] }> => {
  try {
    const response = await api.post<{ success: boolean; keywords: string[] }>(
      '/api/contextual-artifacts/keywords',
      { text }
    )
    return response.data
  } catch (error) {
    console.error('Failed to extract keywords:', error)
    return { success: false, keywords: [] }
  }
}

/**
 * Get available contextual artifact types.
 */
export const getContextualArtifactTypes = () =>
  api.get<{ success: boolean; types: Array<{ type: string; description: string }> }>(
    '/api/contextual-artifacts/types'
  )

// ============================================================================
// ECOSYSTEM IMPORT API (Superuser in Admin Ecosystem Only)
// ============================================================================

export interface SchemaFieldPreview {
  type: string
  value?: any
  count?: number
  sample?: any[]
  keys?: string[]
}

export interface SchemaPreview {
  identity?: Record<string, SchemaFieldPreview>
  behavior?: Record<string, SchemaFieldPreview>
  capabilities?: Record<string, SchemaFieldPreview>
  config?: Record<string, SchemaFieldPreview>
  access?: Record<string, SchemaFieldPreview>
  features?: Record<string, SchemaFieldPreview>
  urls?: Record<string, SchemaFieldPreview>
  requirements?: Record<string, SchemaFieldPreview>
}

export interface DocumentPreview {
  path: string
  size: number
  extension: string
}

export interface EcosystemImportPreview {
  ecosystem_name: string | null
  ecosystem_slug: string | null
  files_found: string[]
  directories_found: string[]
  agents_count: number
  users_count: number
  jobs_count: number
  documents_count: number
  // Detailed schema previews
  ecosystem_schema: SchemaPreview | null
  agents_schema: SchemaPreview[]
  users_schema: SchemaPreview[]
  jobs_schema: SchemaPreview[]
  social_rooms_schema: SchemaPreview[]
  documents_list: DocumentPreview[]
}

export interface EcosystemImportValidationResponse {
  valid: boolean
  errors: string[]
  preview: EcosystemImportPreview
}

export interface EcosystemImportResult {
  success: boolean
  ecosystem: {
    id: number | null
    slug: string | null
    name: string | null
  }
  created: {
    agents: number
    users: number
    jobs: number
    documents: number
  }
  warnings: string[]
  errors: string[]
}

export interface EcosystemImportTemplateStructure {
  description: string
  root_directory: string
  required_files: Record<string, { description: string; example_fields: string[] }>
  optional_files: Record<string, { description: string; example_fields: string[] }>
  optional_directories: Record<string, { description: string; supported_formats: string[] }>
  example_structure: string[]
}

export interface EcosystemImportExampleYaml {
  'ecosystem.yaml': string
  'agents.yaml': string
  'users.yaml': string
}

/**
 * Validate an ecosystem ZIP file before import.
 * Returns a preview of what will be imported.
 * Requires: Superuser in ecosystem 1 (admin)
 */
export const validateEcosystemZip = async (file: File): Promise<EcosystemImportValidationResponse> => {
  const formData = new FormData()
  formData.append('file', file)
  
  const response = await api.post<EcosystemImportValidationResponse>(
    '/api/import/ecosystem-zip/validate',
    formData,
    {
      headers: {
        'Content-Type': 'multipart/form-data'
      }
    }
  )
  return response.data
}

/**
 * Import a new ecosystem from a ZIP file.
 * Requires: Superuser in ecosystem 1 (admin)
 */
export const importEcosystemZip = async (
  file: File,
  seedDocuments: boolean = true
): Promise<EcosystemImportResult> => {
  const formData = new FormData()
  formData.append('file', file)
  
  const response = await api.post<EcosystemImportResult>(
    `/api/import/ecosystem-zip/import?seed_documents=${seedDocuments}`,
    formData,
    {
      headers: {
        'Content-Type': 'multipart/form-data'
      },
      timeout: 120000 // 2 minute timeout for large imports
    }
  )
  return response.data
}

/**
 * Get the expected structure for an ecosystem import ZIP file.
 * Requires: Superuser in ecosystem 1 (admin)
 */
export const getEcosystemImportTemplate = async (): Promise<EcosystemImportTemplateStructure> => {
  const response = await api.get<EcosystemImportTemplateStructure>(
    '/api/import/ecosystem-zip/template'
  )
  return response.data
}

/**
 * Get example YAML content for ecosystem configuration files.
 * Requires: Superuser in ecosystem 1 (admin)
 */
export const getEcosystemImportExampleYaml = async (): Promise<EcosystemImportExampleYaml> => {
  const response = await api.get<EcosystemImportExampleYaml>(
    '/api/import/ecosystem-zip/example-yaml'
  )
  return response.data
}

// ============================================================================
// ACTIVITY CONTROL (KILL SWITCH)
// ============================================================================

export interface ActivityControlEffectiveResponse {
  ecosystem_id: number
  agent_id?: number | null
  conversation_id?: number | null
  decisions: Record<
    string,
    {
      allowed: boolean
      scope: string
      reason: string
      effective_mode: string
    }
  >
}

export const getActivityControlEffective = (params?: { agent_id?: number; conversation_id?: number }) =>
  api.get<ActivityControlEffectiveResponse>('/api/activity-control/effective', { params })

// ============================================================================
// SEO METADATA (ADMIN OVERRIDES)
// ============================================================================

export type SeoPageType = 'website' | 'article' | 'profile'

export interface SeoMetadataEffective {
  title: string
  description: string
  image_url?: string | null
  page_type: SeoPageType
  canonical_path: string
  canonical_url?: string | null
  site_name: string
  twitter_card: string
}

export interface SeoMetadataRecord {
  id: number
  ecosystem_id?: number | null
  subject_type: string
  subject_id: number
  generated_title?: string | null
  generated_description?: string | null
  generated_image_url?: string | null
  generated_type?: string | null
  generated_canonical_path?: string | null
  override_title?: string | null
  override_description?: string | null
  override_image_url?: string | null
  override_type?: string | null
  override_canonical_path?: string | null
  last_generated_at?: string | null
  last_generated_by_agent_id?: number | null
  source_summary_id?: number | null
  created_at?: string | null
  updated_at?: string | null
}

export const getSeoMetadata = (subjectType: string, subjectId: number) =>
  api.get<{ success: boolean; record: SeoMetadataRecord | null; effective: SeoMetadataEffective }>(
    `/api/seo-metadata/${encodeURIComponent(subjectType)}/${subjectId}`
  )

export const upsertSeoOverride = (
  subjectType: string,
  subjectId: number,
  payload: {
    override_title?: string | null
    override_description?: string | null
    override_image_url?: string | null
    override_type?: SeoPageType | null
    override_canonical_path?: string | null
  }
) =>
  api.put<{ success: boolean; id: number; effective: SeoMetadataEffective }>(
    `/api/seo-metadata/${encodeURIComponent(subjectType)}/${subjectId}/override`,
    {
      subject_type: subjectType,
      subject_id: subjectId,
      ...payload,
    }
  )

// =============================================================================
// Conversation-scoped MCP Tasks (for frontend progress display)
// =============================================================================

/**
 * Response type for conversation MCP tasks endpoint.
 * Maps to MCPTaskStatusResponse from the backend.
 */
export interface ConversationMCPTask {
  task_id: string
  tool_name: string
  state: MCPTaskState
  progress?: number // 0.0 to 1.0
  message?: string
  created_at: string
  updated_at: string
}

/**
 * Get active MCP tasks for a conversation.
 * Used by frontend to poll for Curator progress and display MCPTaskProgress components.
 */
export const getConversationMCPTasks = async (
  slug: string,
  activeOnly: boolean = true
): Promise<ConversationMCPTask[]> => {
  const response = await api.get<ConversationMCPTask[]>(
    `/api/conversations/${slug}/mcp-tasks`,
    { params: { active_only: activeOnly } }
  )
  return response.data
}

// ============================================================================
// PUBLIC ACCESS OBSERVABILITY
// ============================================================================

export interface PublicRateLimitWindowItem {
  id: number
  identifier: string
  identifier_type: string
  resource_type: string
  resource_id: number
  agent_name?: string | null
  agent_slug?: string | null
  ecosystem_id?: number | null
  interaction_count: number
  limit_hour: number
  utilization_pct: number
  depleted: boolean
  window_start?: string | null
  window_end?: string | null
  resource_refs?: Record<string, unknown>
}

export interface PublicRateLimitEventItem {
  id: number
  identifier: string
  identifier_type: string
  resource_type: string
  resource_id: number
  trigger: string
  request_path?: string | null
  user_id?: number | null
  conversation_id?: number | null
  count_after?: number | null
  denied?: boolean
  created_at?: string | null
  agent_name?: string | null
  resource_refs?: {
    conversation?: { slug?: string; ecosystemSlug?: string }
  }
}

export const getPublicRateLimits = async (options: {
  ecosystemId?: number
  agentId?: number
  limit?: number
}): Promise<{ items: PublicRateLimitWindowItem[] }> => {
  const params = new URLSearchParams()
  if (options.agentId != null) params.set('agent_id', String(options.agentId))
  if (options.limit != null) params.set('limit', String(options.limit))
  const base =
    options.ecosystemId != null
      ? `/api/ecosystems/${options.ecosystemId}/public-access/rate-limits`
      : `/api/admin/public-access/rate-limits`
  const response = await api.get(`${base}?${params.toString()}`)
  return response.data
}

export const getPublicRateLimitEvents = async (options: {
  ecosystemId?: number
  agentId?: number
  hours?: number
  limit?: number
}): Promise<{ total: number; items: PublicRateLimitEventItem[] }> => {
  const params = new URLSearchParams()
  if (options.agentId != null) params.set('agent_id', String(options.agentId))
  if (options.hours != null) params.set('hours', String(options.hours))
  if (options.limit != null) params.set('limit', String(options.limit))
  const base =
    options.ecosystemId != null
      ? `/api/ecosystems/${options.ecosystemId}/public-access/rate-limit-events`
      : `/api/admin/public-access/rate-limit-events`
  const response = await api.get(`${base}?${params.toString()}`)
  return response.data
}

export const getPublicAccessCorrelation = async (options: {
  agentId: number
  identifier?: string
  hours?: number
  ecosystemId?: number
}): Promise<{
  success: boolean
  recent_chat_starts?: number
  window?: { count?: number; limit?: number }
  recent_events_by_trigger?: Record<string, number>
  linked_conversations?: Array<{
    id: number
    title?: string
    slug?: string
    message_count?: number
    source?: string
  }>
}> => {
  const params = new URLSearchParams()
  params.set('agent_id', String(options.agentId))
  if (options.identifier) params.set('identifier', options.identifier)
  if (options.hours != null) params.set('hours', String(options.hours))
  const base =
    options.ecosystemId != null
      ? `/api/ecosystems/${options.ecosystemId}/public-access/correlation`
      : `/api/admin/public-access/correlation`
  const response = await api.get(`${base}?${params.toString()}`)
  return response.data
}
