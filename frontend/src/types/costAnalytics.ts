
/**
 * Cost Analytics Types
 *
 * Types for the cost analytics dashboard endpoints.
 */

export interface CostTimeSeriesDataPoint {
  date: string
  cost_usd: number
  input_tokens: number
  output_tokens: number
  message_count: number
  group_key?: string
}

export interface CostComparison {
  previous_total: number
  current_total: number
  change_percent: number
  direction: 'up' | 'down' | 'stable'
}

export interface CostTimeSeriesResponse {
  scope: string
  range: string
  granularity: string
  series: CostTimeSeriesDataPoint[]
  comparison?: CostComparison
}

export interface AgentCost {
  agent_id: number
  agent_name: string
  agent_slug: string
  total_cost_usd: number
  input_tokens: number
  output_tokens: number
  message_count: number
  conversation_count: number
  avg_cost_per_conversation: number
}

export interface CostByAgentResponse {
  agents: AgentCost[]
  total_cost_usd: number
}

export interface ModelCost {
  provider: string
  model_name: string
  total_cost_usd: number
  input_tokens: number
  output_tokens: number
  message_count: number
  input_price_per_1m?: number
  output_price_per_1m?: number
}

export interface CostByModelResponse {
  models: ModelCost[]
  total_cost_usd: number
}

export interface TokenAnalyticsResponse {
  total_input_tokens: number
  total_output_tokens: number
  total_tokens: number
  input_output_ratio: number
  avg_tokens_per_message: number
  by_provider: Record<string, { input: number; output: number }>
}

export interface WorkflowCostEntry {
  workflow_id: number
  workflow_name: string
  workflow_slug: string
  execution_count: number
  total_cost_usd: number
  total_input_tokens: number
  total_output_tokens: number
  avg_cost_per_execution: number
}

export interface WorkflowCostsResponse {
  workflows: WorkflowCostEntry[]
  total_cost_usd: number
  total_executions: number
}

export interface ModalityCost {
  modality: string
  display_name: string
  total_cost_usd: number
  record_count: number
  known_cost_count: number
  unknown_cost_count: number
  // Modality-specific metrics
  total_input_tokens?: number
  total_output_tokens?: number
  total_characters?: number
  total_duration_seconds?: number
  total_image_count?: number
}

export interface CostByModalityResponse {
  modalities: ModalityCost[]
  total_cost_usd: number
  total_records: number
  unknown_pricing_count: number
}

/**
 * Extended Token Metrics
 *
 * Captures hidden costs and efficiency metrics:
 * - Reasoning tokens (Claude 3.5+ thinking)
 * - Cache tokens (prompt caching)
 * - Retry tokens (wasted on failed requests)
 */
export interface ExtendedTokenMetrics {
  reasoning_tokens: number
  cache_read_tokens: number
  cache_creation_tokens: number
  retry_tokens: number
  context_tokens_avg: number
  context_tokens_max: number
  cache_hit_ratio: number
  retry_waste_ratio: number
}

/**
 * Dashboard cost data with extended metrics
 */
export interface DashboardCosts {
  total_cost: number
  known_cost_usd: number
  unknown_cost_count: number
  cost_by_provider: Record<string, number>
  cost_by_ecosystem?: Record<string, number>
  cost_by_agent?: Record<string, number>
  extended_tokens?: ExtendedTokenMetrics
  time_range: string
}

// Query parameter types
export interface CostAnalyticsParams {
  scope?: 'platform' | 'ecosystem'
  ecosystem_id?: number
  range?: '7d' | '30d' | '90d'
}

export interface CostTimeSeriesParams extends CostAnalyticsParams {
  granularity?: 'day' | 'week'
  group_by?: 'provider' | 'model' | 'agent'
  include_comparison?: boolean
}

export interface CostByAgentParams extends CostAnalyticsParams {
  limit?: number
}

export interface CostByModelParams extends CostAnalyticsParams {
  limit?: number
}

export interface WorkflowCostsParams extends CostAnalyticsParams {
  limit?: number
}
