import { logError } from '../utils/errorHandling'
import { api } from './index'
/**
 * Tool Analytics API Client
 * 
 * Provides TypeScript functions for accessing tool analytics endpoints.
 * New in v0.32.5
 */



// ============================================================================
// Type Definitions
// ============================================================================

export interface ToolOverview {
  total_tools: number
  enabled_tools: number
  disabled_tools: number
  mcp_tools: number
  ecosystem_configured_tools: number
  agent_configured_tools: number
}

export interface ToolUsageSummary {
  total_calls: number
  successful_calls: number
  failed_calls: number
  success_rate: number
  average_latency_ms: number
  median_latency_ms: number
  p95_latency_ms: number
  p99_latency_ms: number
}

export interface ToolLeaderboardItem {
  tool_name: string
  call_count: number
  success_count: number
  failure_count: number
  success_rate: number
  average_latency_ms: number
  p95_latency_ms: number
  last_used_at: string | null
}

export interface ToolTimeseriesDataPoint {
  timestamp: string
  call_count: number
  success_count: number
  failure_count: number
  average_latency_ms: number
}

export interface AgentToolUsage {
  agent_id: number
  agent_name: string
  tool_count: number
  total_calls: number
  success_rate: number
}

export interface ToolStatsResponse {
  success: boolean
  data: {
    tool_overview: ToolOverview
    usage_summary: ToolUsageSummary
    tool_leaderboard?: ToolLeaderboardItem[]
    timeseries?: ToolTimeseriesDataPoint[]
    agent_usage?: AgentToolUsage[]
    configuration?: any
    ecosystem_id: number | null
    time_range: string
    timestamp: string
  }
  timestamp: string
}

export interface ToolLeaderboardResponse {
  success: boolean
  data: ToolLeaderboardItem[]
  total: number
  timestamp: string
}

export interface ToolTimeseriesResponse {
  success: boolean
  data: ToolTimeseriesDataPoint[]
  total: number
  timestamp: string
}

// ============================================================================
// API Functions
// ============================================================================

/**
 * Get comprehensive tool statistics
 * 
 * @param options Query options
 * @returns Tool statistics data
 */
export const getToolStats = async (options?: {
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  includeLeaderboard?: boolean
  includeTimeseries?: boolean
  includeAgentUsage?: boolean
  includeConfiguration?: boolean
  toolLimit?: number
  agentLimit?: number
  timeseriesGranularity?: 'hourly' | 'daily'
}): Promise<ToolStatsResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    if (options?.timeRange) {
      params.append('time_range', options.timeRange)
    }
    if (options?.includeLeaderboard !== undefined) {
      params.append('include_leaderboard', String(options.includeLeaderboard))
    }
    if (options?.includeTimeseries !== undefined) {
      params.append('include_timeseries', String(options.includeTimeseries))
    }
    if (options?.includeAgentUsage !== undefined) {
      params.append('include_agent_usage', String(options.includeAgentUsage))
    }
    if (options?.includeConfiguration !== undefined) {
      params.append('include_configuration', String(options.includeConfiguration))
    }
    if (options?.toolLimit !== undefined) {
      params.append('tool_limit', String(options.toolLimit))
    }
    if (options?.agentLimit !== undefined) {
      params.append('agent_limit', String(options.agentLimit))
    }
    if (options?.timeseriesGranularity) {
      params.append('timeseries_granularity', options.timeseriesGranularity)
    }
    
    const queryString = params.toString()
    const url = `/api/tools/stats${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getToolStats', options })
    throw error
  }
}

/**
 * Get tool usage leaderboard
 * 
 * @param options Query options
 * @returns Tool leaderboard data
 */
export const getToolLeaderboard = async (options?: {
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  limit?: number
}): Promise<ToolLeaderboardResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    if (options?.timeRange) {
      params.append('time_range', options.timeRange)
    }
    if (options?.limit !== undefined) {
      params.append('limit', String(options.limit))
    }
    
    const queryString = params.toString()
    const url = `/api/tools/leaderboard${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getToolLeaderboard', options })
    throw error
  }
}

/**
 * Get tool usage timeseries
 * 
 * @param options Query options
 * @returns Tool timeseries data
 */
export const getToolTimeseries = async (options?: {
  ecosystemId?: number
  toolName?: string
  timeRange?: '1d' | '7d' | '30d' | '90d'
  granularity?: 'hourly' | 'daily'
}): Promise<ToolTimeseriesResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    if (options?.toolName) {
      params.append('tool_name', options.toolName)
    }
    if (options?.timeRange) {
      params.append('time_range', options.timeRange)
    }
    if (options?.granularity) {
      params.append('granularity', options.granularity)
    }
    
    const queryString = params.toString()
    const url = `/api/tools/timeseries${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getToolTimeseries', options })
    throw error
  }
}
