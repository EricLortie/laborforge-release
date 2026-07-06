import { keepPreviousData, useQuery } from '@tanstack/react-query'
import {
  getDashboardSnapshot,
  type ComprehensiveSystemMetrics,
  type DatabaseHealthResponse,
  type EcosystemAnalytics,
  type EcosystemStats,
  type GrowthTrendsData,
  type LogStats,
  type PlatformAnalyticsOverview,
  type PlatformHealthSummary,
  type PlatformStats
} from '../../../api'
import { type PrometheusMetricsSummary } from '../../../api/prometheusMetrics'
import { type ToolStatsResponse } from '../../../api/toolAnalytics'
import { type WorkflowStatsResponse } from '../../../api/workflowAnalytics'
import { type DashboardScopeType, type DashboardTimeRange } from './useDashboardScope'




interface ExtendedTokenMetricsPayload {
  reasoning_tokens?: number
  cache_read_tokens?: number
  cache_creation_tokens?: number
  retry_tokens?: number
  context_tokens_avg?: number
  context_tokens_max?: number
  cache_hit_ratio?: number
  retry_waste_ratio?: number
}

interface PlatformCostPayload {
  total_cost: number
  cost_by_provider: Record<string, number>
  cost_by_agent: Record<string, number>
  cost_by_ecosystem?: Record<string, number>
  known_cost_usd?: number
  unknown_cost_count?: number
  unknown_units_by_type?: Record<string, number>
  extended_tokens?: ExtendedTokenMetricsPayload
  time_range: string
  calculated_at?: string
  error?: string
}

interface EcosystemCostPayload {
  total_cost: number
  cost_by_provider: Record<string, number>
  cost_by_agent: Record<string, number>
  known_cost_usd?: number
  unknown_cost_count?: number
  unknown_units_by_type?: Record<string, number>
  extended_tokens?: ExtendedTokenMetricsPayload
  time_range: string
  calculated_at?: string
  error?: string
}

interface EcosystemAgentPerformancePayload {
  agent_performance: Array<{
    agent_id: number
    agent_name: string
    conversation_count: number
    message_count: number
    avg_response_time?: number
    total_cost?: number
  }>
  calculated_at?: string
  [key: string]: unknown
}

interface EcosystemUserEngagementPayload {
  total_users: number
  active_users_24h: number
  total_conversations: number
  recent_conversations_24h: number
  engagement_rate?: number
  [key: string]: unknown
}

export interface DashboardMetaV2 {
  schemaVersion?: string
  scope?: 'platform' | 'ecosystem'
  ecosystemId?: number
  generatedAt?: string
  dataCutoffAt?: string
  windows?: {
    supported?: string[]
    default?: string
  }
}

export interface DashboardCountsV2 {
  scope?: string
  ecosystem_id?: number
  users_total?: number
  agents_total?: number
  conversations_total?: number
  messages_total?: number
  tasks_total?: number
  content_uploads_total?: number
  content_eligible_total?: number
  vector_collections_total?: number
  managed_storage_bytes_total?: number
  social_rooms_total?: number
  [key: string]: unknown
}

export interface DashboardActivityWindowV2 {
  time_range: string
  cutoff_at: string
  conversations_created: number
  messages_created: number
  tasks_created: number
  tasks_completed: number
  tasks_failed: number
  uploads_count: number
  uploads_bytes: number
  active_users: number
  workflow_executions: number
  tool_calls: number
  social_room_messages?: number
  social_room_joins?: number
  [key: string]: unknown
}

export interface PlatformDashboardData {
  // Core platform stats
  stats: PlatformStats | null
  overview: PlatformAnalyticsOverview | null
  costs: PlatformCostPayload | null
  growth: GrowthTrendsData | null
  health: PlatformHealthSummary | null
  comprehensiveMetrics: ComprehensiveSystemMetrics | null
  logStats: LogStats | null
  meta?: DashboardMetaV2
  counts?: DashboardCountsV2
  activityByWindow?: Record<string, DashboardActivityWindowV2 | null>
  costsByWindow?: Record<string, PlatformCostPayload | { error?: string; time_range?: string } | null>
  
  // Per-ecosystem time-filtered metrics (for activity panel)
  ecosystemMetrics?: Record<number, {
    workflow_executions_7d: number
    tool_calls_7d: number
  }>
  
  // Infrastructure monitoring
  databaseHealth: DatabaseHealthResponse | null
  prometheusMetrics: PrometheusMetricsSummary | null
  
  // Leaderboards
  popularAgents: Array<{
    agent_id: number
    agent_name: string
    ecosystem_id: number
    ecosystem_name: string
    ecosystem_slug: string
    conversation_count: number
  }>
  expensiveConversations: Array<{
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
  
  // Advanced analytics
  workflowStats: WorkflowStatsResponse | null
  toolStats: ToolStatsResponse | null

  // System integrity (latest report summary, embedded in dashboard snapshot)
  integrity?: {
    reportId?: number
    status?: 'pass' | 'warn' | 'fail'
    mode?: 'light' | 'deep'
    lastRunAt?: string
    failCount?: number
    warnCount?: number
    passCount?: number
    totalChecks?: number | null
    [key: string]: unknown
  } | null

  // Extended metrics from collectors (added after type definitions below)
  extended?: ExtendedMetrics
}

// Extended metrics from collectors (voice, federation, costs, health)
export interface VoiceMetrics {
  voice_sessions_total: number
  voice_sessions_active: number
  voice_sessions_ended: number
  voice_sessions_failed: number
  voice_sessions_expired: number
  voice_sessions_recent: number
  avg_session_duration_sec: number
  phone_messages_total: number
  phone_messages_inbound: number
  phone_messages_outbound: number
  phone_messages_recent: number
  phone_messages_delivered: number
  phone_messages_failed: number
  time_range: string
  collected_at: string
  error?: string
}

export interface FederationMetrics {
  peers_total: number
  peers_reachable: number
  peers_blocked: number
  peers_trusted: number
  peers_verified: number
  seed_servers: number
  invocations_total: number
  invocations_successful: number
  invocations_failed: number
  invocations_recent: number
  invocations_success_rate: number
  avg_response_time_ms: number
  avg_reputation_score: number
  activitypub_actors_total: number
  activitypub_actors_local: number
  activitypub_actors_remote: number
  activitypub_followers: number
  activitypub_following: number
  time_range: string
  collected_at: string
  error?: string
}

export interface ExtendedCostMetrics {
  total_cost_usd: number
  cost_by_provider: Record<string, number>
  cost_by_model: Record<string, number>
  top_conversations: Array<{
    conversation_id: number
    total_cost: number
    message_count: number
  }>
  time_range: string
  collected_at: string
  error?: string
}

export interface HealthMetrics {
  system_health_score: number
  component_status: Record<string, string>
  recent_errors: number
  recent_warnings: number
  uptime_seconds: number
  time_range: string
  collected_at: string
  error?: string
}

export interface ExtendedMetrics {
  voice?: VoiceMetrics | { error: string }
  federation?: FederationMetrics | { error: string }
  costs?: ExtendedCostMetrics | { error: string }
  health?: HealthMetrics | { error: string }
}

export interface EcosystemDashboardData {
  // Core ecosystem stats
  stats: EcosystemStats | null
  analytics: EcosystemAnalytics | null
  costs: EcosystemCostPayload | null
  growth: GrowthTrendsData | null
  agentPerformance: EcosystemAgentPerformancePayload | null
  userEngagement: EcosystemUserEngagementPayload | null
  logStats: LogStats | null
  meta?: DashboardMetaV2
  counts?: DashboardCountsV2
  activityByWindow?: Record<string, DashboardActivityWindowV2 | null>
  costsByWindow?: Record<string, EcosystemCostPayload | { error?: string; time_range?: string } | null>
  workflowStatsByWindow?: Record<string, unknown>
  toolStatsByWindow?: Record<string, unknown>
  ragStatsByWindow?: Record<string, unknown>
  storageStatsByWindow?: Record<string, unknown>
  emailStatsByWindow?: Record<string, unknown>
  expensiveConversationsByWindow?: Record<string, unknown>

  // Extended metrics from collectors
  extended?: ExtendedMetrics

  // Advanced analytics
  workflowStats: WorkflowStatsResponse | null
  toolStats: ToolStatsResponse | null

  // Leaderboards
  popularAgents: Array<{
    agent_id: number
    agent_name: string
    ecosystem_id: number
    conversation_count: number
    description?: string
  }>
  expensiveConversations: Array<{
    conversation_id: number
    title: string
    username: string
    total_tokens: number
    message_count: number
    total_cost: number
    data_point: string
  }>

  // System integrity (latest report summary, embedded in dashboard snapshot)
  integrity?: {
    reportId?: number
    status?: 'pass' | 'warn' | 'fail'
    mode?: 'light' | 'deep'
    lastRunAt?: string
    failCount?: number
    warnCount?: number
    passCount?: number
    totalChecks?: number | null
    [key: string]: unknown
  } | null
}

export interface DashboardDataPayload {
  scopeType: DashboardScopeType
  snapshotAt?: string
  platform?: PlatformDashboardData
  ecosystem?: EcosystemDashboardData
}

interface UseDashboardDataParams {
  scopeType: DashboardScopeType
  ecosystemId?: number
  timeRange: DashboardTimeRange
}

export const useDashboardData = ({
  scopeType,
  ecosystemId,
  timeRange
}: UseDashboardDataParams) => {
  return useQuery<DashboardDataPayload, Error>({
    queryKey: ['dashboard', 'data', scopeType, ecosystemId],
    queryFn: async () => {
      // ============================================
      // NEW: Single Snapshot API Call
      // ============================================
      // Replaces 13+ individual API calls with 1 pre-computed snapshot
      // Performance improvement: 5-10ms vs 500-2000ms
      
      const snapshot = await getDashboardSnapshot({
        scope: scopeType,
        ecosystemId: scopeType === 'ecosystem' ? ecosystemId : undefined
      })
      
      // Return data structure matching original format
      // The snapshot already contains all the data we need
      return {
        scopeType: snapshot.data.scopeType,
        snapshotAt: snapshot.data.snapshotAt,
        platform: snapshot.data.platform || null,
        ecosystem: snapshot.data.ecosystem || null
      }
    },
    enabled: scopeType === 'platform' ? true : Boolean(ecosystemId),
    placeholderData: keepPreviousData, // React Query v5 pattern
    refetchOnWindowFocus: false,
    staleTime: 30_000
  })
}
