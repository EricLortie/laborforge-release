import OntologyIcon from '@mui/icons-material/AccountTree'
import WorkflowsIcon from '@mui/icons-material/AccountTree'
import TasksIcon from '@mui/icons-material/Assignment'
import AutomationIcon from '@mui/icons-material/AutoMode'
import ProjectsIcon from '@mui/icons-material/BugReport'
import ToolsIcon from '@mui/icons-material/Build'
import EntitiesIcon from '@mui/icons-material/Business'
import ConversationsIcon from '@mui/icons-material/Chat'
import PlatformColumnIcon from '@mui/icons-material/Computer'
import OrganizationIcon from '@mui/icons-material/CorporateFare'
import ContentIcon from '@mui/icons-material/Description'
import EcoContentIcon from '@mui/icons-material/Folder'
import ForksIcon from '@mui/icons-material/ForkRight'
import EngagementIcon from '@mui/icons-material/Forum'
import SocialIcon from '@mui/icons-material/Groups'
import WorkColumnIcon from '@mui/icons-material/Handyman'
import MessagesIcon from '@mui/icons-material/Message'
import MembersIcon from '@mui/icons-material/People'
import RunsIcon from '@mui/icons-material/PlayArrow'
import MemoryIcon from '@mui/icons-material/Psychology'
import SecurityIcon from '@mui/icons-material/Security'
import SocialColumnIcon from '@mui/icons-material/Share'
import AgentsIcon from '@mui/icons-material/SmartToy'
import InfrastructureIcon from '@mui/icons-material/Storage'
import InteractionsIcon from '@mui/icons-material/TouchApp'
import ContentEngagementIcon from '@mui/icons-material/TrendingUp'
import VerifiedIcon from '@mui/icons-material/Verified'
import ViewsIcon from '@mui/icons-material/Visibility'
import JobsIcon from '@mui/icons-material/Work'
import type { SvgIconComponent } from '@mui/icons-material'
/**
 * Platform Metrics Types
 *
 * Single source of truth for platform metric structures.
 * Used across PublicStatusPage, Dashboard, and other views.
 */


// =============================================================================
// Metric Group Interfaces
// =============================================================================

export interface MetricGroupMeta {
  available?: boolean
  error?: string | null
  source?: string
  scope?: string
}

export type MetricValueFormat =
  | 'count'
  | 'percentage'
  | 'duration_ms'
  | 'duration_seconds'
  | 'decimal_1'
  | 'decimal_2'
  | 'currency_usd'

/**
 * Core platform entities - ecosystems, users, agents
 */
export interface EntityMetrics extends MetricGroupMeta {
  ecosystems: number
  users: number
  agents: number
  // Secondary data
  agentsTotal?: number
  agentsEnabled?: number
  agentsDisabled?: number
  usersTotal?: number
  usersSuperuser?: number
}

/**
 * User engagement metrics - conversations and messages
 */
export interface EngagementMetrics extends MetricGroupMeta {
  conversations: number
  messages: number
  // Conversation status breakdown
  conversationsActive?: number
  conversationsArchived?: number
  // Conversation type breakdown
  conversationsByType?: Record<string, number>
  // Message sender breakdown
  messagesFromUsers?: number
  messagesFromAgents?: number
  messagesFromSystem?: number
  // Temporal metrics
  conversationsLast24h?: number
  conversationsLast7d?: number
  messagesLast24h?: number
  messagesLast7d?: number
  // Participation metrics
  uniqueUsersEngaged?: number
  avgMessagesPerConversation?: number
  // Performance metrics
  avgResponseTimeMs?: number
  totalTokens?: number
}

/**
 * Content/knowledge base metrics
 */
export interface ContentMetrics extends MetricGroupMeta {
  documents: number
  // Processing status breakdown
  completed?: number
  processing?: number
  failed?: number
  pending?: number
  // Summaries generated
  summaries?: number
  // File/media counts
  files?: number
  images?: number
  videos?: number
  audio?: number
}

/**
 * Automation metrics - workflows, runs, tool usage
 */
export interface AutomationMetrics extends MetricGroupMeta {
  workflows: number
  workflowRuns: number
  workflowTemplates?: number
  workflowShared?: number
  toolCalls: number
  // Tool call outcome breakdown
  toolCallsSuccessful?: number
  toolCallsFailed?: number
  toolCallsSuccessRate?: number
  // Tool calls by MCP server category
  toolCallsByCategory?: Record<string, number>
  // Performance metrics
  toolAvgDurationMs?: number
  toolCallsFast?: number  // < 100ms
  toolCallsSlow?: number  // > 1000ms
  // Cost/action point metrics
  actionPointsCharged?: number
  actionPointsExempt?: number
}

/**
 * Social metrics - posts, comments, rooms, reactions
 */
export interface SocialMetrics extends MetricGroupMeta {
  posts: number
  comments: number
  rooms: number
  reactions: number
  engagementEvents?: number
  reactionsByType?: Record<string, number>
  uniqueReactors?: number
}

/**
 * Content engagement metrics - comments, reactions, trending
 */
export interface ContentEngagementMetrics extends MetricGroupMeta {
  contentComments: number
  contentReactions: number
  activeDiscussions: number
  trendingContent: number
  agentMentions: number
  engagementRate: number
  // Detailed breakdowns
  commentsBySubjectType?: Record<string, number>
  reactionsByType?: Record<string, number>
  topEngagedContent?: Array<{ id: number; title: string; score: number }>
}

/**
 * Security metrics - MCP tool/server security scans
 */
export interface SecurityMetrics extends MetricGroupMeta {
  scansTotal: number
  scansSafe: number
  scansUnsafe: number
  criticalFindings: number
  highFindings: number
  totalFindings: number
  scansByTargetType?: Record<string, number>
  avgScanDurationMs?: number
  uniqueTargetsScanned?: number
}

/**
 * Infrastructure metrics - MCP servers, models, providers
 */
export interface InfrastructureMetrics extends MetricGroupMeta {
  mcpServers: number
  mcpInstances?: number
  mcpInstancesHealthy?: number
  toolsDiscovered?: number
  models: number
  providers: number
}

/**
 * Task metrics - scheduled and executed tasks
 */
export interface TaskMetrics extends MetricGroupMeta {
  total: number
  scheduled: number
  completed: number
  failed: number
}

/**
 * Job metrics - installs, assignments, and health
 */
export interface JobMetrics extends MetricGroupMeta {
  installs: number
  assignments: number
  agentsWithJobs: number
  agentsWithoutJobs: number
  blockedInstalls: number
  scheduledTasksEnabled: number
}

/**
 * Memory metrics - agent memories and knowledge
 */
export interface MemoryMetrics extends MetricGroupMeta {
  total: number
  // By entity type
  userMemories?: number
  agentMemories?: number
  ecosystemMemories?: number
  // By category breakdown
  byCategory?: Record<string, number>
  // By tier breakdown
  byTier?: Record<string, number>
  // Importance metrics
  highImportance?: number
  lowImportance?: number
  avgImportance?: number
  // Access patterns
  avgAccessCount?: number
  neverAccessed?: number
  withEmbeddings?: number
  // Temporal metrics
  last24h?: number
  last7d?: number
  // Extraction tracking
  extractionConversationsTracked?: number
  extractionPending?: number
  extractionCompleted?: number
  extractionFailed?: number
  extractionMessagesPending?: number
  extractionErrors?: number
  // Participation
  uniqueAgentsWithMemories?: number
}

/**
 * Ontology metrics - knowledge graph schema
 */
export interface OntologyMetrics extends MetricGroupMeta {
  activeVersions: number
  entityTypes: number
  relationshipTypes: number
}

/**
 * Organization metrics - roles, assignments, coverage
 */
export interface OrganizationMetrics extends MetricGroupMeta {
  roles: number
  rolesPlatform?: number
  rolesEcosystem?: number
  // By temporal layer
  rolesStrategic?: number
  rolesTactical?: number
  rolesReactive?: number
  // Installs and assignments
  roleInstalls: number
  roleAssignments: number
  agentsWithRoles?: number
  // Assignment types
  primaryAssignments?: number
  backupAssignments?: number
  // Coverage
  filledRoles: number
  coveredRoles?: number
  understaffedRoles?: number
  vacantRoles: number
  coveragePercent: number
  fillPercent?: number
  // Delegations
  activeDelegations?: number
}

/**
 * Project management metrics - projects, issues, providers
 */
export interface ProjectMetrics extends MetricGroupMeta {
  total: number
  public?: number
  private?: number
  // Issue metrics
  issues: number
  issuesBacklog?: number
  issuesInProgress?: number
  issuesOpen: number
  issuesClosed: number
  issuesOverdue: number
  // Breakdowns (objects, not rendered as simple metrics)
  issuesByStatus?: Record<string, number>
  issuesByPriority?: Record<string, number>
  // Comments
  issueComments: number
  // Temporal metrics
  issuesCreated24h?: number
  issuesCreated7d?: number
  issuesCompleted24h?: number
  issuesCompleted7d?: number
  // Providers
  providersTotal?: number
  providersConnected?: number
}

// =============================================================================
// Extended Metrics (Voice, Federation, Costs, Provider Health)
// =============================================================================

/**
 * Voice chat and phone messaging metrics
 */
export interface VoiceMetrics extends MetricGroupMeta {
  voiceSessions: number
  voiceSessionsActive: number
  voiceSessionsEnded: number
  avgSessionDurationSec: number
  phoneMessages: number
  phoneMessagesInbound: number
  phoneMessagesOutbound: number
}

/**
 * Federation network and ActivityPub metrics (for metrics display)
 */
export interface FederationMetrics extends MetricGroupMeta {
  peersTotal: number
  peersReachable: number
  peersBlocked: number
  invocationsTotal: number
  invocationsSuccessRate: number
  avgResponseTimeMs: number
  activityPubActors: number
  activityPubFollowers: number
}

/**
 * Federation status from /api/public/status endpoint
 * Used for Status and Diagnostics page display
 */
export interface FederationStatusResponse {
  enabled: boolean
  kill_switch_active: boolean
  maintenance_mode: boolean
  maintenance_message: string | null
  maintenance_ends_at: string | null
  peer_count: number
  peers_by_trust: {
    trusted: number
    verified: number
    unknown: number
    blocked: number
  }
  a2a_enabled: boolean
  a2a_tasks_today: number
  adp_enabled: boolean
  adp_queries_hour: number
  inbound_invocations_today: number
  outbound_invocations_today: number
}

/**
 * Instance metadata from /api/public/status endpoint
 */
export interface InstanceMetadata {
  instance_id?: string
  created_at?: string
  instance_card_url?: string
  public_key?: string
  key_version?: number
}

export interface ProviderBalanceStatus {
  overall?: 'healthy' | 'degraded' | 'exhausted' | 'unknown' | string
  summary?: string
  exhaustedProviders?: string[]
  degradedProviders?: string[]
  lastExhaustedAt?: string | null
}

/**
 * Canonical public cost metrics (UCR-first, live on /status)
 */
export interface CostMetrics extends MetricGroupMeta {
  trackedUsd24h?: number | null
  trackedUsd7d?: number | null
  knownUsd24h?: number | null
  estimatedUsd24h?: number | null
  unknownPricingCount24h?: number
  recordCount24h?: number
  unbilledFailedAttempts24h?: number
  failedPcaCount24h?: number
  orphanUcrRatio24h?: number
  openrouterReconcilePending24h?: number
  budgetRemainingPct?: number
  budgetScope?: string
  quotaUtilizationPct?: number
  costRecordsTotal?: number
  pricingKnown?: number
  pricingUnknown?: number
  providerBalanceStatus?: ProviderBalanceStatus
  /** @deprecated misleading row-count proxy — no longer shown */
  cacheHitRate?: number
}

/**
 * LLM provider health and circuit breaker metrics
 */
export interface ProviderHealthMetrics extends MetricGroupMeta {
  providersTotal: number
  providersHealthy: number
  circuitBreakersOpen: number
  avgSuccessRate: number
  avgLatencyMs: number
  degradedAgents: number
  degradedEcosystems: number
}

/**
 * Capability maturity metrics — the *proven* axis of the Capability Expression System.
 * How many declared capabilities have reached each evidence tier (wired → proven-once →
 * proven-reliable). Distinct from the completeness axis carried by the capability census.
 */
export interface CapabilityMetrics extends MetricGroupMeta {
  total: number
  wired: number
  provenOnce: number
  provenReliable: number
  proven: number
}

// =============================================================================
// Combined Platform Metrics
// =============================================================================

/**
 * Complete platform metrics structure with logical groupings
 */
export interface PlatformMetrics {
  entities: EntityMetrics
  engagement: EngagementMetrics
  content: ContentMetrics
  automation: AutomationMetrics
  social: SocialMetrics
  contentEngagement: ContentEngagementMetrics
  security: SecurityMetrics
  infrastructure: InfrastructureMetrics
  tasks: TaskMetrics
  jobs: JobMetrics
  memory: MemoryMetrics
  ontology: OntologyMetrics
  organization: OrganizationMetrics
  projects: ProjectMetrics
  // Extended metrics (optional)
  voice?: VoiceMetrics
  federation?: FederationMetrics
  costs?: CostMetrics
  providerHealth?: ProviderHealthMetrics
  capabilities?: CapabilityMetrics
}

// =============================================================================
// Display Configuration
// =============================================================================

/**
 * Individual metric display configuration
 */
export interface MetricConfig {
  key: string
  label: string
  tooltip?: string
  format?: MetricValueFormat
}

/**
 * Metric group display configuration
 */
export interface MetricGroupConfig {
  key: keyof PlatformMetrics
  label: string
  description?: string
  icon: SvgIconComponent
  metrics: MetricConfig[]
  /** Keys of the 3-4 most important metrics to show in collapsed view */
  primaryMetricKeys: string[]
}

// =============================================================================
// Helper Functions
// =============================================================================

/**
 * Convert flat stats object to structured PlatformMetrics
 *
 * Handles backward compatibility with old flat format from API.
 *
 * @param flat - Flat stats object from API (Record<string, number>)
 * @returns Structured PlatformMetrics object
 */
export function structurePlatformStats(
  flat: Record<string, unknown> | undefined | null
): PlatformMetrics {
  const get = (key: string): number => (flat && typeof flat[key] === 'number' ? flat[key] as number : 0)
  const getObj = <T>(key: string): T | undefined => {
    if (!flat || typeof flat[key] !== 'object' || flat[key] === null) return undefined
    return flat[key] as T
  }
  const getMeta = (key: string): MetricGroupMeta => {
    const group = getObj<Record<string, unknown>>(key)
    return {
      available: typeof group?.available === 'boolean' ? group.available : undefined,
      error: typeof group?.error === 'string' || group?.error === null ? (group.error as string | null) : undefined,
      source: typeof group?.source === 'string' ? group.source : undefined,
      scope: typeof group?.scope === 'string' ? group.scope : undefined,
    }
  }

  return {
    entities: {
      ...getMeta('entities'),
      ecosystems: get('ecosystems'),
      users: get('users'),
      agents: get('agents'),
      agentsTotal: get('agents_total') || get('agentsTotal'),
      agentsEnabled: get('agents_enabled') || get('agentsEnabled'),
      agentsDisabled: get('agents_disabled') || get('agentsDisabled'),
      usersTotal: get('users_total') || get('usersTotal'),
      usersSuperuser: get('users_superuser') || get('usersSuperuser'),
    },
    engagement: {
      ...getMeta('engagement'),
      conversations: get('conversations'),
      messages: get('messages'),
      conversationsActive: get('conversations_active') || get('conversationsActive'),
      conversationsArchived: get('conversations_archived') || get('conversationsArchived'),
      conversationsByType: getObj<Record<string, number>>('conversations_by_type') || getObj<Record<string, number>>('conversationsByType'),
      messagesFromUsers: get('messages_from_users') || get('messagesFromUsers'),
      messagesFromAgents: get('messages_from_agents') || get('messagesFromAgents'),
      messagesFromSystem: get('messages_from_system') || get('messagesFromSystem'),
      conversationsLast24h: get('conversations_last_24h') || get('conversationsLast24h'),
      conversationsLast7d: get('conversations_last_7d') || get('conversationsLast7d'),
      messagesLast24h: get('messages_last_24h') || get('messagesLast24h'),
      messagesLast7d: get('messages_last_7d') || get('messagesLast7d'),
      uniqueUsersEngaged: get('unique_users_engaged') || get('uniqueUsersEngaged'),
      avgMessagesPerConversation: get('avg_messages_per_conversation') || get('avgMessagesPerConversation'),
      avgResponseTimeMs: get('avg_response_time_ms') || get('avgResponseTimeMs'),
      totalTokens: get('total_tokens') || get('totalTokens'),
    },
    content: {
      ...getMeta('content'),
      documents: get('content') || get('documents'),
      completed: get('content_completed') || get('completed'),
      processing: get('content_processing') || get('processing'),
      failed: get('content_failed') || get('failed'),
      pending: get('content_pending') || get('pending'),
      summaries: get('summaries_total') || get('summaries'),
      files: get('files_total') || get('files'),
      images: get('files_images') || get('images'),
      videos: get('files_videos') || get('videos'),
      audio: get('files_audio') || get('audio'),
    },
    automation: {
      ...getMeta('automation'),
      workflows: get('workflows'),
      workflowRuns: get('workflow_runs') || get('workflowRuns'),
      workflowTemplates: get('workflow_templates') || get('workflowTemplates'),
      workflowShared: get('workflow_shared') || get('workflowShared'),
      toolCalls: get('tool_calls') || get('toolCalls'),
      toolCallsSuccessful: get('tool_calls_successful') || get('toolCallsSuccessful'),
      toolCallsFailed: get('tool_calls_failed') || get('toolCallsFailed'),
      toolCallsSuccessRate: get('tool_calls_success_rate') || get('toolCallsSuccessRate'),
      toolCallsByCategory: getObj<Record<string, number>>('tool_calls_by_category') || getObj<Record<string, number>>('toolCallsByCategory'),
      toolAvgDurationMs: get('tool_avg_duration_ms') || get('toolAvgDurationMs'),
      toolCallsFast: get('tool_calls_fast') || get('toolCallsFast'),
      toolCallsSlow: get('tool_calls_slow') || get('toolCallsSlow'),
      actionPointsCharged: get('action_points_charged') || get('actionPointsCharged'),
      actionPointsExempt: get('action_points_exempt') || get('actionPointsExempt'),
    },
    social: {
      ...getMeta('social'),
      posts: get('social_posts') || get('posts'),
      comments: get('social_comments') || get('comments'),
      rooms: get('social_rooms') || get('rooms'),
      reactions: get('social_reactions') || get('reactions'),
      engagementEvents: get('engagement_events') || get('engagementEvents'),
      reactionsByType: getObj<Record<string, number>>('reactions_by_type') || getObj<Record<string, number>>('reactionsByType'),
      uniqueReactors: get('unique_reactors') || get('uniqueReactors'),
    },
    contentEngagement: {
      ...getMeta('contentEngagement'),
      contentComments: get('content_comments') || get('contentComments'),
      contentReactions: get('content_reactions') || get('contentReactions'),
      activeDiscussions: get('active_discussions') || get('activeDiscussions'),
      trendingContent: get('trending_content') || get('trendingContent'),
      agentMentions: get('agent_mentions') || get('agentMentions'),
      engagementRate: get('engagement_rate') || get('engagementRate'),
      commentsBySubjectType: getObj<Record<string, number>>('comments_by_subject_type') || getObj<Record<string, number>>('commentsBySubjectType'),
      reactionsByType: getObj<Record<string, number>>('content_reactions_by_type') || getObj<Record<string, number>>('contentReactionsByType'),
      topEngagedContent: getObj<Array<{ id: number; title: string; score: number }>>('top_engaged_content') || getObj<Array<{ id: number; title: string; score: number }>>('topEngagedContent'),
    },
    security: {
      ...getMeta('security'),
      scansTotal: get('security_scans_total') || get('scansTotal'),
      scansSafe: get('security_scans_safe') || get('scansSafe'),
      scansUnsafe: get('security_scans_unsafe') || get('scansUnsafe'),
      criticalFindings: get('security_critical_findings') || get('criticalFindings'),
      highFindings: get('security_high_findings') || get('highFindings'),
      totalFindings: get('security_total_findings') || get('totalFindings'),
      scansByTargetType: getObj<Record<string, number>>('security_scans_by_target') || getObj<Record<string, number>>('scansByTargetType'),
      avgScanDurationMs: get('security_avg_duration_ms') || get('avgScanDurationMs'),
      uniqueTargetsScanned: get('security_unique_targets') || get('uniqueTargetsScanned'),
    },
    infrastructure: {
      ...getMeta('infrastructure'),
      mcpServers: get('mcp_servers') || get('mcpServers'),
      mcpInstances: get('mcp_instances') || get('mcpInstances'),
      mcpInstancesHealthy: get('mcp_instances_healthy') || get('mcpInstancesHealthy'),
      toolsDiscovered: get('tools_discovered') || get('toolsDiscovered'),
      models: get('models'),
      providers: get('providers'),
    },
    tasks: {
      ...getMeta('tasks'),
      total: get('tasks_total') || get('total_tasks'),
      scheduled: get('tasks_scheduled') || get('scheduled_tasks'),
      completed: get('tasks_completed') || get('completed_tasks'),
      failed: get('tasks_failed') || get('failed_tasks'),
    },
    jobs: {
      ...getMeta('jobs'),
      installs: get('job_installs') || get('installs'),
      assignments: get('job_assignments') || get('assignments'),
      agentsWithJobs: get('agents_with_jobs') || get('agentsWithJobs'),
      agentsWithoutJobs: get('agents_without_jobs') || get('agentsWithoutJobs'),
      blockedInstalls: get('blocked_job_installs') || get('blockedInstalls'),
      scheduledTasksEnabled: get('scheduled_tasks_enabled') || get('scheduledTasksEnabled'),
    },
    memory: {
      ...getMeta('memory'),
      total: get('memories_total') || get('total'),
      userMemories: get('memories_user') || get('userMemories'),
      agentMemories: get('memories_agent') || get('agentMemories'),
      ecosystemMemories: get('memories_ecosystem') || get('ecosystemMemories'),
      byCategory: getObj<Record<string, number>>('memories_by_category') || getObj<Record<string, number>>('byCategory'),
      byTier: getObj<Record<string, number>>('memories_by_tier') || getObj<Record<string, number>>('byTier'),
      highImportance: get('memories_high_importance') || get('highImportance'),
      lowImportance: get('memories_low_importance') || get('lowImportance'),
      avgImportance: get('memories_avg_importance') || get('avgImportance'),
      avgAccessCount: get('memories_avg_access_count') || get('avgAccessCount'),
      neverAccessed: get('memories_never_accessed') || get('neverAccessed'),
      withEmbeddings: get('memories_with_embeddings') || get('withEmbeddings'),
      last24h: get('memories_last_24h') || get('last24h'),
      last7d: get('memories_last_7d') || get('last7d'),
      extractionConversationsTracked: get('extraction_conversations_tracked') || get('extractionConversationsTracked'),
      extractionPending: get('extraction_pending') || get('extractionPending'),
      extractionCompleted: get('extraction_completed') || get('extractionCompleted'),
      extractionFailed: get('extraction_failed') || get('extractionFailed'),
      extractionMessagesPending: get('extraction_messages_pending') || get('extractionMessagesPending'),
      extractionErrors: get('extraction_errors') || get('extractionErrors'),
      uniqueAgentsWithMemories: get('unique_agents_with_memories') || get('uniqueAgentsWithMemories'),
    },
    ontology: {
      ...getMeta('ontology'),
      activeVersions: get('ontology_versions') || get('activeVersions'),
      entityTypes: get('ontology_entity_types') || get('entityTypes'),
      relationshipTypes: get('ontology_relationship_types') || get('relationshipTypes'),
    },
    organization: {
      ...getMeta('organization'),
      roles: get('org_roles') || get('roles'),
      rolesPlatform: get('org_roles_platform') || get('rolesPlatform'),
      rolesEcosystem: get('org_roles_ecosystem') || get('rolesEcosystem'),
      rolesStrategic: get('org_roles_strategic') || get('rolesStrategic'),
      rolesTactical: get('org_roles_tactical') || get('rolesTactical'),
      rolesReactive: get('org_roles_reactive') || get('rolesReactive'),
      roleInstalls: get('org_role_installs') || get('roleInstalls'),
      roleAssignments: get('org_role_assignments') || get('roleAssignments'),
      agentsWithRoles: get('org_agents_with_roles') || get('agentsWithRoles'),
      primaryAssignments: get('org_primary_assignments') || get('primaryAssignments'),
      backupAssignments: get('org_backup_assignments') || get('backupAssignments'),
      filledRoles: get('org_filled_roles') || get('filledRoles'),
      coveredRoles: get('org_covered_roles') || get('coveredRoles'),
      understaffedRoles: get('org_understaffed_roles') || get('understaffedRoles'),
      vacantRoles: get('org_vacant_roles') || get('vacantRoles'),
      coveragePercent: get('org_coverage_percent') || get('coveragePercent'),
      fillPercent: get('org_fill_percent') || get('fillPercent'),
      activeDelegations: get('org_active_delegations') || get('activeDelegations'),
    },
    projects: {
      ...getMeta('projects'),
      total: get('projects_total') || get('total'),
      public: get('projects_public') || get('public'),
      private: get('projects_private') || get('private'),
      issues: get('issues_total') || get('issues'),
      issuesBacklog: get('issues_backlog') || get('issuesBacklog'),
      issuesInProgress: get('issues_in_progress') || get('issuesInProgress'),
      issuesOpen: get('issues_open') || get('issuesOpen'),
      issuesClosed: get('issues_closed') || get('issuesClosed'),
      issuesOverdue: get('issues_overdue') || get('issuesOverdue'),
      issuesByStatus: getObj<Record<string, number>>('issues_by_status') || getObj<Record<string, number>>('issuesByStatus'),
      issuesByPriority: getObj<Record<string, number>>('issues_by_priority') || getObj<Record<string, number>>('issuesByPriority'),
      issueComments: get('issue_comments') || get('issueComments'),
      issuesCreated24h: get('issues_created_24h') || get('issuesCreated24h'),
      issuesCreated7d: get('issues_created_7d') || get('issuesCreated7d'),
      issuesCompleted24h: get('issues_completed_24h') || get('issuesCompleted24h'),
      issuesCompleted7d: get('issues_completed_7d') || get('issuesCompleted7d'),
      providersTotal: get('project_providers_total') || get('providersTotal'),
      providersConnected: get('project_providers_connected') || get('providersConnected'),
    },
    // Extended metrics
    voice: getObj<VoiceMetrics>('voice'),
    federation: getObj<FederationMetrics>('federation'),
    costs: getObj<CostMetrics>('costs'),
    providerHealth: getObj<ProviderHealthMetrics>('providerHealth'),
    capabilities: getObj<CapabilityMetrics>('capabilities'),
  }
}

/**
 * Extract metrics array for a specific group
 *
 * @param metrics - Full PlatformMetrics object
 * @param groupKey - Key of the group to extract
 * @param _primaryOnly - Deprecated: no longer used, always returns all metrics
 * @returns Array of {key, value, label, tooltip} for the group
 */
export function getMetricsForGroup(
  metrics: PlatformMetrics,
  groupKey: keyof PlatformMetrics,
  _primaryOnly = false
): Array<{ key: string; value: number | null | undefined; label: string; tooltip?: string; format?: MetricValueFormat }> {
  const group = metrics[groupKey]
  const config = METRIC_GROUP_CONFIGS.find((c) => c.key === groupKey)

  if (!config) return []
  // Handle undefined optional groups (voice, federation, costs, providerHealth)
  if (!group) return []

  return config.metrics.map((m) => ({
    key: m.key,
    value: (group as Record<string, number | null | undefined>)[m.key],
    label: m.label,
    tooltip: m.tooltip,
    format: m.format,
  }))
}

export function getMetricGroupMeta(
  metrics: PlatformMetrics,
  groupKey: keyof PlatformMetrics
): MetricGroupMeta {
  const group = metrics[groupKey]
  if (!group || typeof group !== 'object') {
    return {}
  }

  const meta = group as MetricGroupMeta
  return {
    available: meta.available,
    error: meta.error,
    source: meta.source,
    scope: meta.scope,
  }
}

/**
 * @deprecated No longer needed - all metrics are always shown
 */
export function groupHasMoreMetrics(_groupKey: keyof PlatformMetrics): boolean {
  return false
}

/**
 * Format large numbers with K/M suffix
 */
export function formatMetricValue(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`
  return value.toLocaleString()
}

export function formatMetricDisplay(
  value: number | null | undefined,
  format: MetricValueFormat = 'count'
): string {
  if (value === null || value === undefined) return '—'

  switch (format) {
    case 'currency_usd':
      if (value >= 1_000_000) return `$${(value / 1_000_000).toFixed(2)}M`
      if (value >= 1_000) return `$${(value / 1_000).toFixed(2)}K`
      if (value >= 100) return `$${value.toFixed(2)}`
      if (value >= 1) return `$${value.toFixed(2)}`
      return `$${value.toFixed(4)}`
    case 'percentage':
      return `${value.toFixed(1)}%`
    case 'duration_ms':
      return formatDurationMs(value)
    case 'duration_seconds':
      if (value < 60) return `${value.toFixed(1)}s`
      return `${(value / 60).toFixed(1)}m`
    case 'decimal_1':
      return value.toFixed(1)
    case 'decimal_2':
      return value.toFixed(2)
    case 'count':
    default:
      return formatMetricValue(value)
  }
}

/**
 * Format percentage values (0-100 scale)
 */
export function formatPercentage(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  return `${value.toFixed(1)}%`
}

/**
 * Format duration in milliseconds to human-readable format
 */
export function formatDurationMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '—'
  if (ms < 1) return '<1ms'
  if (ms < 1000) return `${Math.round(ms)}ms`
  if (ms < 60000) return `${(ms / 1000).toFixed(1)}s`
  return `${(ms / 60000).toFixed(1)}m`
}

// =============================================================================
// Predefined Group Configurations
// =============================================================================

// Import icons - these will be used by components

/**
 * Predefined metric group configurations
 *
 * Used for consistent display across the application.
 */
export const METRIC_GROUP_CONFIGS: MetricGroupConfig[] = [
  {
    key: 'entities',
    label: 'Entities',
    description: 'Platform-wide inventory',
    icon: EntitiesIcon,
    primaryMetricKeys: ['ecosystems', 'users', 'agents', 'agentsEnabled'],
    metrics: [
      { key: 'ecosystems', label: 'Ecosystems', tooltip: 'Active ecosystem workspaces' },
      { key: 'users', label: 'Users', tooltip: 'Registered platform users' },
      { key: 'agents', label: 'Agents', tooltip: 'AI agents available for chat' },
      { key: 'agentsEnabled', label: 'Enabled', tooltip: 'Active agents ready for chat' },
      { key: 'agentsDisabled', label: 'Disabled', tooltip: 'Inactive agents' },
      { key: 'usersSuperuser', label: 'Admins', tooltip: 'Platform administrators' },
    ],
  },
  {
    key: 'engagement',
    label: 'Engagement',
    description: 'User interaction metrics',
    icon: EngagementIcon,
    primaryMetricKeys: ['conversations', 'messages', 'conversationsLast24h', 'avgMessagesPerConversation'],
    metrics: [
      { key: 'conversations', label: 'Conversations', tooltip: 'Total chat conversations' },
      { key: 'messages', label: 'Messages', tooltip: 'Total messages exchanged' },
      { key: 'conversationsActive', label: 'Active', tooltip: 'Active conversations' },
      { key: 'conversationsArchived', label: 'Archived', tooltip: 'Archived conversations' },
      { key: 'messagesFromUsers', label: 'User Msgs', tooltip: 'Messages from users' },
      { key: 'messagesFromAgents', label: 'Agent Msgs', tooltip: 'Messages from agents' },
      { key: 'conversationsLast24h', label: 'Convs (24h)', tooltip: 'Conversations started in last 24 hours' },
      { key: 'conversationsLast7d', label: 'Convs (7d)', tooltip: 'Conversations started in last 7 days' },
      { key: 'messagesLast24h', label: 'Msgs (24h)', tooltip: 'Messages sent in last 24 hours' },
      { key: 'messagesLast7d', label: 'Msgs (7d)', tooltip: 'Messages sent in last 7 days' },
      { key: 'uniqueUsersEngaged', label: 'Users Engaged', tooltip: 'Unique users who started conversations' },
      { key: 'avgMessagesPerConversation', label: 'Avg Msgs/Conv', tooltip: 'Average messages per conversation', format: 'decimal_1' },
      { key: 'avgResponseTimeMs', label: 'Avg Response', tooltip: 'Average response time (ms)', format: 'duration_ms' },
      { key: 'totalTokens', label: 'Total Tokens', tooltip: 'Total tokens used in conversations' },
    ],
  },
  {
    key: 'content',
    label: 'Content',
    description: 'Knowledge base & media',
    icon: ContentIcon,
    primaryMetricKeys: ['documents', 'completed', 'summaries', 'files'],
    metrics: [
      { key: 'documents', label: 'Documents', tooltip: 'Documents in the knowledge base' },
      { key: 'completed', label: 'Vectorized', tooltip: 'Documents fully processed for RAG' },
      { key: 'summaries', label: 'Summaries', tooltip: 'AI-generated content summaries' },
      { key: 'files', label: 'Files', tooltip: 'Total files stored' },
      { key: 'images', label: 'Images', tooltip: 'Image files' },
      { key: 'videos', label: 'Videos', tooltip: 'Video files' },
      { key: 'audio', label: 'Audio', tooltip: 'Audio files' },
    ],
  },
  {
    key: 'automation',
    label: 'Automation',
    description: 'Agent capabilities',
    icon: AutomationIcon,
    primaryMetricKeys: ['workflows', 'workflowRuns', 'toolCalls', 'toolCallsSuccessRate'],
    metrics: [
      { key: 'workflows', label: 'Workflows', tooltip: 'Defined automation workflows' },
      { key: 'workflowRuns', label: 'Runs', tooltip: 'Workflow executions' },
      { key: 'toolCalls', label: 'Tool Calls', tooltip: 'MCP tool invocations' },
      { key: 'toolCallsSuccessful', label: 'Successful', tooltip: 'Tool calls that succeeded' },
      { key: 'toolCallsFailed', label: 'Failed', tooltip: 'Tool calls that failed' },
      { key: 'toolCallsSuccessRate', label: 'Success Rate', tooltip: 'Percentage of successful tool calls', format: 'percentage' },
      { key: 'toolAvgDurationMs', label: 'Avg Duration', tooltip: 'Average tool execution time (ms)', format: 'duration_ms' },
      { key: 'toolCallsFast', label: 'Fast (<100ms)', tooltip: 'Tool calls under 100ms' },
      { key: 'toolCallsSlow', label: 'Slow (>1s)', tooltip: 'Tool calls over 1 second' },
      { key: 'actionPointsCharged', label: 'Points Charged', tooltip: 'Action points consumed by tool calls' },
      { key: 'actionPointsExempt', label: 'Points Exempt', tooltip: 'Action points exempted from charges' },
    ],
  },
  {
    key: 'social',
    label: 'Social',
    description: 'Community activity',
    icon: SocialIcon,
    primaryMetricKeys: ['posts', 'comments', 'rooms', 'reactions'],
    metrics: [
      { key: 'posts', label: 'Posts', tooltip: 'Social posts created' },
      { key: 'comments', label: 'Comments', tooltip: 'Comments on posts' },
      { key: 'rooms', label: 'Rooms', tooltip: 'Social rooms available' },
      { key: 'reactions', label: 'Reactions', tooltip: 'Total reactions given' },
      { key: 'engagementEvents', label: 'Events', tooltip: 'Engagement events tracked' },
      { key: 'uniqueReactors', label: 'Reactors', tooltip: 'Unique agents/users who reacted' },
    ],
  },
  {
    key: 'contentEngagement',
    label: 'Content Engagement',
    description: 'Content interactions & trending',
    icon: ContentEngagementIcon,
    primaryMetricKeys: ['contentComments', 'contentReactions', 'activeDiscussions', 'trendingContent'],
    metrics: [
      { key: 'contentComments', label: 'Comments', tooltip: 'Comments on content items' },
      { key: 'contentReactions', label: 'Reactions', tooltip: 'Reactions on content' },
      { key: 'activeDiscussions', label: 'Active Discussions', tooltip: 'Content with recent comments (7d)' },
      { key: 'trendingContent', label: 'Trending', tooltip: 'Content trending by engagement' },
      { key: 'agentMentions', label: '@Mentions', tooltip: 'Agent mentions in comments' },
      { key: 'engagementRate', label: 'Engagement Rate', tooltip: 'Interactions per content item', format: 'percentage' },
    ],
  },
  {
    key: 'security',
    label: 'Security',
    description: 'MCP tool auditing',
    icon: SecurityIcon,
    primaryMetricKeys: ['scansTotal', 'scansSafe', 'scansUnsafe', 'criticalFindings'],
    metrics: [
      { key: 'scansTotal', label: 'Scans', tooltip: 'Total security scans performed' },
      { key: 'scansSafe', label: 'Safe', tooltip: 'Tools/servers that passed security checks' },
      { key: 'scansUnsafe', label: 'Findings', tooltip: 'Scans with security findings' },
      { key: 'criticalFindings', label: 'Critical', tooltip: 'Critical severity findings' },
      { key: 'highFindings', label: 'High', tooltip: 'High severity findings' },
      { key: 'totalFindings', label: 'Total Issues', tooltip: 'Total security issues found' },
      { key: 'uniqueTargetsScanned', label: 'Targets', tooltip: 'Unique tools/servers scanned' },
      { key: 'avgScanDurationMs', label: 'Avg Duration', tooltip: 'Average scan time (ms)', format: 'duration_ms' },
    ],
  },
  {
    key: 'infrastructure',
    label: 'Infrastructure',
    description: 'MCP and model inventory',
    icon: InfrastructureIcon,
    primaryMetricKeys: ['mcpServers', 'mcpInstances', 'mcpInstancesHealthy', 'toolsDiscovered'],
    metrics: [
      { key: 'mcpServers', label: 'MCP Servers', tooltip: 'Model Context Protocol server definitions' },
      { key: 'mcpInstances', label: 'Instances', tooltip: 'Running MCP server instances' },
      { key: 'mcpInstancesHealthy', label: 'Healthy', tooltip: 'Healthy MCP instances' },
      { key: 'toolsDiscovered', label: 'Tools', tooltip: 'Total tools discovered across all servers' },
      { key: 'models', label: 'Models', tooltip: 'AI models available' },
      { key: 'providers', label: 'Model Providers', tooltip: 'Providers with available models' },
    ],
  },
  {
    key: 'capabilities',
    label: 'Capabilities',
    description: 'What the platform can reliably do',
    icon: VerifiedIcon,
    primaryMetricKeys: ['total', 'provenReliable', 'provenOnce', 'wired'],
    metrics: [
      { key: 'total', label: 'Declared', tooltip: 'Capabilities declared in the taxonomy' },
      { key: 'wired', label: 'Wired', tooltip: 'Built and reachable, but not yet proven at runtime' },
      { key: 'provenOnce', label: 'Proven Once', tooltip: 'Completed its real task at least once, measured' },
      { key: 'provenReliable', label: 'Proven Reliable', tooltip: 'Consistent in production within an error budget' },
      { key: 'proven', label: 'Proven (any)', tooltip: 'Capabilities past the wired floor (proven once or reliable)' },
    ],
  },
  {
    key: 'tasks',
    label: 'Tasks',
    description: 'Scheduled operations',
    icon: TasksIcon,
    primaryMetricKeys: ['total', 'scheduled', 'completed', 'failed'],
    metrics: [
      { key: 'total', label: 'Total', tooltip: 'All tasks created' },
      { key: 'scheduled', label: 'Scheduled', tooltip: 'Tasks pending execution' },
      { key: 'completed', label: 'Completed', tooltip: 'Successfully finished tasks' },
      { key: 'failed', label: 'Failed', tooltip: 'Tasks that encountered errors' },
    ],
  },
  {
    key: 'jobs',
    label: 'Jobs',
    description: 'Agent capabilities',
    icon: JobsIcon,
    primaryMetricKeys: ['installs', 'assignments', 'agentsWithJobs', 'blockedInstalls'],
    metrics: [
      { key: 'installs', label: 'Installs', tooltip: 'Job installs across ecosystems' },
      { key: 'assignments', label: 'Assignments', tooltip: 'Agent-job assignments' },
      { key: 'agentsWithJobs', label: 'Agents w/ Jobs', tooltip: 'Agents with at least one job' },
      { key: 'agentsWithoutJobs', label: 'Agents w/o Jobs', tooltip: 'Active agents without jobs' },
      { key: 'blockedInstalls', label: 'Blocked', tooltip: 'Installs blocked by missing MCP' },
      { key: 'scheduledTasksEnabled', label: 'Scheduled', tooltip: 'Enabled scheduled tasks' },
    ],
  },
  {
    key: 'memory',
    label: 'Memory',
    description: 'Memory quality and extraction backlog',
    icon: MemoryIcon,
    primaryMetricKeys: ['total', 'withEmbeddings', 'extractionCompleted', 'uniqueAgentsWithMemories'],
    metrics: [
      { key: 'total', label: 'Memories', tooltip: 'Total memory entries across all agents' },
      { key: 'agentMemories', label: 'Agent', tooltip: 'Memories belonging to agents' },
      { key: 'highImportance', label: 'High Priority', tooltip: 'Memories with importance score ≥ 0.7' },
      { key: 'avgImportance', label: 'Avg Importance', tooltip: 'Average importance score (0-1)', format: 'decimal_2' },
      { key: 'withEmbeddings', label: 'Embedded', tooltip: 'Memories with vector embeddings' },
      { key: 'neverAccessed', label: 'Never Accessed', tooltip: 'Memories never retrieved' },
      { key: 'avgAccessCount', label: 'Avg Access', tooltip: 'Average access count per memory', format: 'decimal_1' },
      { key: 'last24h', label: 'New (24h)', tooltip: 'Memories created in last 24 hours' },
      { key: 'extractionPending', label: 'Extraction Pending', tooltip: 'Conversations awaiting memory extraction' },
      { key: 'extractionCompleted', label: 'Extraction Done', tooltip: 'Conversations with completed extraction' },
      { key: 'extractionMessagesPending', label: 'Msgs Pending', tooltip: 'Messages waiting to be folded into memory' },
      { key: 'extractionErrors', label: 'Extraction Errors', tooltip: 'Accumulated extraction error count' },
      { key: 'uniqueAgentsWithMemories', label: 'Agents w/ Memory', tooltip: 'Unique agents with stored memories' },
    ],
  },
  {
    key: 'ontology',
    label: 'Ontology',
    description: 'Knowledge graph schema',
    icon: OntologyIcon,
    primaryMetricKeys: ['activeVersions', 'entityTypes', 'relationshipTypes'],
    metrics: [
      { key: 'activeVersions', label: 'Active Versions', tooltip: 'Active ontology versions' },
      { key: 'entityTypes', label: 'Entity Types', tooltip: 'Defined entity types' },
      { key: 'relationshipTypes', label: 'Relationships', tooltip: 'Defined relationship types' },
    ],
  },
  {
    key: 'organization',
    label: 'Organization',
    description: 'Org roles & assignments',
    icon: OrganizationIcon,
    primaryMetricKeys: ['roles', 'coveredRoles', 'vacantRoles', 'coveragePercent'],
    metrics: [
      { key: 'roles', label: 'Roles', tooltip: 'Total organizational roles defined' },
      { key: 'rolesPlatform', label: 'Platform Roles', tooltip: 'Platform-wide system roles' },
      { key: 'rolesEcosystem', label: 'Ecosystem Roles', tooltip: 'Ecosystem-specific roles' },
      { key: 'rolesStrategic', label: 'Strategic', tooltip: 'Long-horizon decision roles' },
      { key: 'rolesTactical', label: 'Tactical', tooltip: 'Medium-horizon coordination roles' },
      { key: 'rolesReactive', label: 'Reactive', tooltip: 'Immediate response roles' },
      { key: 'roleInstalls', label: 'Installs', tooltip: 'Role installations across ecosystems' },
      { key: 'roleAssignments', label: 'Assignments', tooltip: 'Agent-to-role assignments' },
      { key: 'agentsWithRoles', label: 'Agents w/ Roles', tooltip: 'Agents with org role assignments' },
      { key: 'primaryAssignments', label: 'Primary', tooltip: 'Primary role holders' },
      { key: 'backupAssignments', label: 'Backup', tooltip: 'Backup role holders' },
      { key: 'filledRoles', label: 'Filled', tooltip: 'Roles with an active primary assignee' },
      { key: 'coveredRoles', label: 'Covered', tooltip: 'Roles with any active staffing, including understaffed roles' },
      { key: 'understaffedRoles', label: 'Understaffed', tooltip: 'Roles staffed without an active primary assignee' },
      { key: 'vacantRoles', label: 'Vacant', tooltip: 'Roles without active staffing' },
      { key: 'coveragePercent', label: 'Coverage %', tooltip: 'Percentage of installed roles with any active staffing', format: 'percentage' },
      { key: 'fillPercent', label: 'Fill %', tooltip: 'Percentage of installed roles with an active primary assignee', format: 'percentage' },
      { key: 'activeDelegations', label: 'Delegations', tooltip: 'Active role delegations' },
    ],
  },
  {
    key: 'projects',
    label: 'Projects',
    description: 'Issue tracking and provider readiness',
    icon: ProjectsIcon,
    primaryMetricKeys: ['total', 'issues', 'issuesOpen', 'issuesOverdue'],
    metrics: [
      { key: 'total', label: 'Projects', tooltip: 'Total active projects' },
      { key: 'issues', label: 'Issues', tooltip: 'Total issues across all projects' },
      { key: 'issuesBacklog', label: 'Backlog', tooltip: 'Issues still in backlog' },
      { key: 'issuesInProgress', label: 'In Progress', tooltip: 'Issues actively moving through delivery states' },
      { key: 'issuesOpen', label: 'Open', tooltip: 'Issues in backlog, todo, in_progress, or in_review' },
      { key: 'issuesOverdue', label: 'Overdue', tooltip: 'Open issues past their due date' },
      { key: 'issueComments', label: 'Comments', tooltip: 'Comments on issues' },
      { key: 'issuesCreated7d', label: 'Created (7d)', tooltip: 'Issues created in last 7 days' },
      { key: 'issuesCompleted7d', label: 'Completed (7d)', tooltip: 'Issues completed in last 7 days' },
      { key: 'providersTotal', label: 'Providers', tooltip: 'Project providers configured (internal, Linear, etc.)' },
      { key: 'providersConnected', label: 'Ready', tooltip: 'Providers ready for use, including non-OAuth providers' },
    ],
  },
  // Extended metrics (voice, federation, costs, provider health)
  {
    key: 'voice',
    label: 'Voice',
    description: 'Voice & phone messaging',
    icon: EngagementIcon, // Using EngagementIcon for voice/phone
    primaryMetricKeys: ['voiceSessions', 'voiceSessionsActive', 'phoneMessages'],
    metrics: [
      { key: 'voiceSessions', label: 'Sessions', tooltip: 'Total voice sessions' },
      { key: 'voiceSessionsActive', label: 'Active', tooltip: 'Currently active voice sessions' },
      { key: 'voiceSessionsEnded', label: 'Ended', tooltip: 'Completed voice sessions' },
      { key: 'avgSessionDurationSec', label: 'Avg Duration', tooltip: 'Average session duration (seconds)', format: 'duration_seconds' },
      { key: 'phoneMessages', label: 'Phone Msgs', tooltip: 'Total phone messages (SMS/MMS)' },
      { key: 'phoneMessagesInbound', label: 'Inbound', tooltip: 'Inbound phone messages' },
      { key: 'phoneMessagesOutbound', label: 'Outbound', tooltip: 'Outbound phone messages' },
    ],
  },
  {
    key: 'federation',
    label: 'Federation Activity',
    description: 'Cross-instance activity and reachability',
    icon: SocialIcon, // Using SocialIcon for federation
    primaryMetricKeys: ['peersTotal', 'peersReachable', 'invocationsSuccessRate', 'activityPubActors'],
    metrics: [
      { key: 'peersTotal', label: 'Peers', tooltip: 'Total federated peers known' },
      { key: 'peersReachable', label: 'Reachable', tooltip: 'Peers currently reachable' },
      { key: 'peersBlocked', label: 'Blocked', tooltip: 'Peers with blocked trust level' },
      { key: 'invocationsTotal', label: 'Invocations', tooltip: 'Total cross-instance invocations' },
      { key: 'invocationsSuccessRate', label: 'Success Rate', tooltip: 'Invocation success rate', format: 'percentage' },
      { key: 'avgResponseTimeMs', label: 'Avg Response', tooltip: 'Average response time (ms)', format: 'duration_ms' },
      { key: 'activityPubActors', label: 'AP Actors', tooltip: 'ActivityPub actors' },
      { key: 'activityPubFollowers', label: 'AP Followers', tooltip: 'ActivityPub followers' },
    ],
  },
  {
    key: 'costs',
    label: 'Spend',
    description: 'Tracked provider spend from the cost ledger',
    icon: AutomationIcon,
    primaryMetricKeys: ['trackedUsd24h', 'trackedUsd7d', 'knownUsd24h', 'unknownPricingCount24h'],
    metrics: [
      { key: 'trackedUsd24h', label: 'Tracked (24h)', tooltip: 'Known + estimated USD from unified cost records', format: 'currency_usd' },
      { key: 'trackedUsd7d', label: 'Tracked (7d)', tooltip: 'Seven-day tracked spend', format: 'currency_usd' },
      { key: 'knownUsd24h', label: 'Known (24h)', tooltip: 'Spend with confirmed pricing', format: 'currency_usd' },
      { key: 'estimatedUsd24h', label: 'Estimated (24h)', tooltip: 'Spend priced from catalog estimates', format: 'currency_usd' },
      { key: 'unknownPricingCount24h', label: 'Unpriced rows', tooltip: 'Ledger rows in 24h with usage but no USD price', format: 'count' },
      { key: 'recordCount24h', label: 'Ledger rows', tooltip: 'Cost records written in last 24h', format: 'count' },
      { key: 'unbilledFailedAttempts24h', label: 'Unbilled failures', tooltip: 'Failed LLM calls with tokens but no cost row', format: 'count' },
      { key: 'openrouterReconcilePending24h', label: 'Invoice sync pending', tooltip: 'OpenRouter rows awaiting authoritative billed cost', format: 'count' },
      { key: 'budgetRemainingPct', label: 'Internal cap left', tooltip: 'Per-ecosystem daily USD cap — not provider credit balance', format: 'percentage' },
    ],
  },
  {
    key: 'providerHealth',
    label: 'Model Health',
    description: 'Monitored provider runtime',
    icon: InfrastructureIcon, // Using InfrastructureIcon for provider health
    primaryMetricKeys: ['providersTotal', 'providersHealthy', 'circuitBreakersOpen', 'avgSuccessRate'],
    metrics: [
      { key: 'providersTotal', label: 'Providers', tooltip: 'Total monitored providers with health telemetry' },
      { key: 'providersHealthy', label: 'Healthy', tooltip: 'Providers with closed circuit breaker' },
      { key: 'circuitBreakersOpen', label: 'Open CB', tooltip: 'Open circuit breakers' },
      { key: 'avgSuccessRate', label: 'Success Rate', tooltip: 'Average provider success rate', format: 'percentage' },
      { key: 'avgLatencyMs', label: 'Avg Latency', tooltip: 'Average provider latency (ms)', format: 'duration_ms' },
      { key: 'degradedAgents', label: 'Degraded Agents', tooltip: 'Agents in degraded/disabled state' },
      { key: 'degradedEcosystems', label: 'Degraded Ecosystems', tooltip: 'Ecosystems in degraded/disabled state' },
    ],
  },
]

// =============================================================================
// Column Groupings for Public Status Page
// =============================================================================

/**
 * Column grouping keys for the 3-column masonry layout
 */
export type StatusColumnKey = 'platformSystem' | 'work' | 'social'

/**
 * Column configuration for public status page
 */
export interface StatusColumnConfig {
  key: StatusColumnKey
  label: string
  icon: SvgIconComponent
  groupKeys: (keyof PlatformMetrics)[]
}

// Import icons for column headers (using unique aliases to avoid conflicts)

/**
 * Column groupings for the public status page 3-column layout
 */
export const STATUS_COLUMN_CONFIGS: StatusColumnConfig[] = [
  {
    key: 'platformSystem',
    label: 'Platform & System',
    icon: PlatformColumnIcon,
    // Scale → integration inventory → capability maturity → LLM runtime health → audit → jobs → cost
    groupKeys: ['entities', 'infrastructure', 'capabilities', 'providerHealth', 'security', 'tasks', 'costs'],
  },
  {
    key: 'work',
    label: 'Work & Knowledge',
    icon: WorkColumnIcon,
    // Throughput & knowledge first, then org structure and delivery tracking
    groupKeys: ['automation', 'content', 'memory', 'ontology', 'jobs', 'organization', 'projects'],
  },
  {
    key: 'social',
    label: 'People & Network',
    icon: SocialColumnIcon,
    groupKeys: ['engagement', 'social', 'contentEngagement', 'voice', 'federation'],
  },
]

/**
 * Get metric group configs for a specific column
 */
export function getGroupConfigsForColumn(columnKey: StatusColumnKey): MetricGroupConfig[] {
  const column = STATUS_COLUMN_CONFIGS.find((c) => c.key === columnKey)
  if (!column) return []
  return column.groupKeys
    .map((groupKey) => METRIC_GROUP_CONFIGS.find((g) => g.key === groupKey))
    .filter((g): g is MetricGroupConfig => g !== undefined)
}

// =============================================================================
// Type Guards
// =============================================================================

/**
 * Check if an object is a valid PlatformMetrics structure
 */
export function isPlatformMetrics(obj: unknown): obj is PlatformMetrics {
  if (!obj || typeof obj !== 'object') return false
  const metrics = obj as Record<string, unknown>
  // Check for core groups (entities, engagement required; others optional for backward compat)
  return (
    typeof metrics.entities === 'object' &&
    typeof metrics.engagement === 'object'
  )
}

/**
 * Check if response has structured metrics (new format) vs flat (old format)
 */
export function hasStructuredMetrics(
  publicStats: Record<string, unknown> | undefined | null
): boolean {
  if (!publicStats) return false
  return 'entities' in publicStats && 'engagement' in publicStats
}

// =============================================================================
// Ecosystem-Specific Metrics
// =============================================================================

/**
 * Core ecosystem metrics - agents, members, content
 */
export interface EcosystemCoreMetrics {
  agents: number
  members: number
  content: number
}

/**
 * Ecosystem activity metrics - conversations, messages
 */
export interface EcosystemActivityMetrics {
  conversations: number
  messages: number
}

/**
 * Ecosystem capability metrics - tools, workflows
 */
export interface EcosystemCapabilityMetrics {
  tools: number
  workflows: number
  workflowRuns: number
  workflowTemplates?: number
  workflowShared?: number
}

/**
 * Ecosystem engagement metrics - views, interactions, forks
 */
export interface EcosystemEngagementMetrics {
  views: number
  interactions: number
  forks: number
}

/**
 * Complete ecosystem metrics structure
 */
export interface EcosystemMetrics {
  core: EcosystemCoreMetrics
  activity: EcosystemActivityMetrics
  capabilities: EcosystemCapabilityMetrics
  engagement: EcosystemEngagementMetrics
}

/**
 * Convert raw ecosystem data to structured EcosystemMetrics
 */
export function structureEcosystemMetrics(
  data: Record<string, unknown> | undefined | null
): EcosystemMetrics {
  const get = (key: string): number => {
    if (!data) return 0
    const val = data[key]
    return typeof val === 'number' ? val : 0
  }

  return {
    core: {
      agents: get('agent_count') || get('agents'),
      members: get('member_count') || get('members'),
      content: get('content_count') || get('content') || get('documents'),
    },
    activity: {
      conversations: get('conversation_count') || get('conversations'),
      messages: get('messages') || get('messages_total'),
    },
    capabilities: {
      tools: get('tool_count') || get('tools'),
      workflows: get('workflow_count') || get('workflows'),
      workflowRuns: get('workflow_runs') || get('workflowRuns'),
      workflowTemplates: get('workflow_templates') || get('workflowTemplates'),
      workflowShared: get('workflow_shared') || get('workflowShared'),
    },
    engagement: {
      views: get('view_count') || get('views'),
      interactions: get('interaction_count') || get('interactions'),
      forks: get('fork_count') || get('forks'),
    },
  }
}

/**
 * Extract metrics array for a specific ecosystem group
 */
export function getEcosystemMetricsForGroup(
  metrics: EcosystemMetrics,
  groupKey: keyof EcosystemMetrics
): Array<{ key: string; value: number; label: string; tooltip?: string }> {
  const group = metrics[groupKey]
  const config = ECOSYSTEM_METRIC_GROUP_CONFIGS.find((c) => c.key === groupKey)

  if (!config) return []

  return config.metrics.map((m) => ({
    key: m.key,
    value: (group as unknown as Record<string, number>)[m.key] ?? 0,
    label: m.label,
    tooltip: m.tooltip,
  }))
}

// Import icons for ecosystem metrics (using unique aliases to avoid conflicts)


/**
 * Ecosystem metric group configuration
 */
export interface EcosystemMetricGroupConfig {
  key: keyof EcosystemMetrics
  label: string
  description?: string
  icon: SvgIconComponent
  metrics: MetricConfig[]
}

/**
 * Predefined ecosystem metric group configurations
 */
export const ECOSYSTEM_METRIC_GROUP_CONFIGS: EcosystemMetricGroupConfig[] = [
  {
    key: 'core',
    label: 'Core',
    description: 'Ecosystem fundamentals',
    icon: EntitiesIcon,
    metrics: [
      { key: 'agents', label: 'Agents', tooltip: 'AI agents in this ecosystem' },
      { key: 'members', label: 'Members', tooltip: 'Users with access' },
      { key: 'content', label: 'Content', tooltip: 'Documents and files' },
    ],
  },
  {
    key: 'activity',
    label: 'Activity',
    description: 'User interactions',
    icon: EngagementIcon,
    metrics: [
      { key: 'conversations', label: 'Conversations', tooltip: 'Chat sessions' },
      { key: 'messages', label: 'Messages', tooltip: 'Total messages exchanged' },
    ],
  },
  {
    key: 'capabilities',
    label: 'Capabilities',
    description: 'Automation features',
    icon: AutomationIcon,
    metrics: [
      { key: 'tools', label: 'Tools', tooltip: 'MCP tools available' },
      { key: 'workflows', label: 'Workflows', tooltip: 'Automation workflows' },
      { key: 'workflowRuns', label: 'Runs', tooltip: 'Workflow executions' },
    ],
  },
  {
    key: 'engagement',
    label: 'Engagement',
    description: 'Community activity',
    icon: ViewsIcon,
    metrics: [
      { key: 'views', label: 'Views', tooltip: 'Page views' },
      { key: 'interactions', label: 'Interactions', tooltip: 'User interactions' },
      { key: 'forks', label: 'Forks', tooltip: 'Times forked' },
    ],
  },
]
