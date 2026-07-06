import { logError } from '../utils/errorHandling'
import { api } from './index'
/**
 * Workflow Analytics API Client
 * 
 * Provides TypeScript functions for accessing workflow analytics endpoints.
 * New in v0.32.5
 */



// ============================================================================
// Type Definitions
// ============================================================================

export interface WorkflowOverview {
  total_workflows: number
  active_workflows: number
  inactive_workflows: number
  total_versions: number
  system_workflows: number
  user_workflows: number
  workflows_with_schedules: number
}

export interface WorkflowExecutionSummary {
  total_executions: number
  completed: number
  failed: number
  running: number
  pending: number
  cancelled: number
  success_rate: number
  average_duration_seconds: number
  total_cost: number
  executions_by_trigger: Record<string, number>
  executions_by_status: Record<string, number>
}

export interface WorkflowNodeStats {
  node_type: string
  execution_count: number
  success_count: number
  failure_count: number
  success_rate: number
  average_duration_ms: number
  median_duration_ms: number
  p95_duration_ms: number
  total_cost: number
}

export interface WorkflowLeaderboardItem {
  workflow_id: number
  workflow_name: string
  execution_count: number
  success_rate: number
  average_duration_seconds: number
  total_cost: number
  last_executed_at: string | null
}

export interface PromptGraphOverview {
  total_graphs: number
  active_graphs: number
  total_executions: number
  average_tokens_per_execution: number
  total_cost: number
}

export interface WorkflowStatsResponse {
  success: boolean
  data: {
    overview: WorkflowOverview
    execution_summary: WorkflowExecutionSummary
    node_stats?: WorkflowNodeStats[]
    workflow_leaderboard?: WorkflowLeaderboardItem[]
    prompt_graph_overview?: PromptGraphOverview
    ecosystem_id: number | null
    time_range: string
    timestamp: string
  }
  timestamp: string
}

// ============================================================================
// API Functions
// ============================================================================

/**
 * Get comprehensive workflow statistics
 * 
 * @param options Query options
 * @returns Workflow statistics data
 */
export const getWorkflowStats = async (options?: {
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  includeNodes?: boolean
  includeLeaderboard?: boolean
  includePromptGraphs?: boolean
  nodeLimit?: number
  workflowLimit?: number
}): Promise<WorkflowStatsResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    if (options?.timeRange) {
      params.append('time_range', options.timeRange)
    }
    if (options?.includeNodes !== undefined) {
      params.append('include_nodes', String(options.includeNodes))
    }
    if (options?.includeLeaderboard !== undefined) {
      params.append('include_leaderboard', String(options.includeLeaderboard))
    }
    if (options?.includePromptGraphs !== undefined) {
      params.append('include_prompt_graphs', String(options.includePromptGraphs))
    }
    if (options?.nodeLimit !== undefined) {
      params.append('node_limit', String(options.nodeLimit))
    }
    if (options?.workflowLimit !== undefined) {
      params.append('workflow_limit', String(options.workflowLimit))
    }
    
    const queryString = params.toString()
    const url = `/api/workflows/stats${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getWorkflowStats', options })
    throw error
  }
}

/**
 * Get workflow analytics summary (legacy endpoint, maintained for backward compatibility)
 * 
 * @param ecosystemId Optional ecosystem filter
 * @param timeRange Time range for analytics
 * @returns Workflow analytics summary
 */
export const getWorkflowAnalyticsSummary = async (
  ecosystemId?: number,
  timeRange: '1d' | '7d' | '1m' | '3m' | '6m' = '7d'
): Promise<any> => {
  try {
    const params = new URLSearchParams()
    
    if (ecosystemId !== undefined) {
      params.append('ecosystem_id', String(ecosystemId))
    }
    params.append('time_range', timeRange)
    
    const queryString = params.toString()
    const url = `/api/workflows/analytics/summary${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getWorkflowAnalyticsSummary', ecosystemId, timeRange })
    throw error
  }
}

