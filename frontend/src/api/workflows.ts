import { api } from './index'


// Workflow Analytics Types
export interface WorkflowAnalyticsSummary {
  success: boolean
  data: {
    total_executions: number
    success_count: number
    failure_count: number
    success_rate: number
    avg_duration_ms: number
    executions_by_status: Record<string, number>
    executions_by_trigger_type: Record<string, number>
    time_range: string
  }
  timestamp: string
}

export interface WorkflowExecutionAnalytics {
  success: boolean
  data: Array<{
    execution_id: number
    workflow_id: number
    workflow_name: string
    ecosystem_id: number
    status: string
    trigger_type: string
    started_at: string | null
    completed_at: string | null
    duration_ms: number | null
    nodes_executed: number
    current_node: string | null
    error_message: string | null
    error_node: string | null
    retry_count: number
  }>
  total: number
  timestamp: string
}

export interface WorkflowNodeAnalytics {
  success: boolean
  data: Array<{
    node_type: string
    execution_count: number
    success_count: number
    failure_count: number
    success_rate: number
    avg_duration_ms: number
  }>
  timestamp: string
}

// Workflow Analytics API Functions
export const getWorkflowAnalyticsSummary = async (
  ecosystemId?: number,
  timeRange: string = '7d'
): Promise<WorkflowAnalyticsSummary> => {
  try {
    const params = new URLSearchParams({ time_range: timeRange })
    if (ecosystemId) {
      params.append('ecosystem_id', ecosystemId.toString())
    }
    const response = await api.get<WorkflowAnalyticsSummary>(
      `/api/workflows/analytics/summary?${params.toString()}`
    )
    return response.data
  } catch (error) {
    console.error('Error fetching workflow analytics summary:', error)
    throw error
  }
}

export const getWorkflowExecutionAnalytics = async (
  ecosystemId?: number,
  workflowId?: number,
  status?: string,
  timeRange: string = '7d',
  limit: number = 50
): Promise<WorkflowExecutionAnalytics> => {
  try {
    const params = new URLSearchParams({
      time_range: timeRange,
      limit: limit.toString()
    })
    if (ecosystemId) params.append('ecosystem_id', ecosystemId.toString())
    if (workflowId) params.append('workflow_id', workflowId.toString())
    if (status) params.append('status', status)
    
    const response = await api.get<WorkflowExecutionAnalytics>(
      `/api/workflows/analytics/executions?${params.toString()}`
    )
    return response.data
  } catch (error) {
    console.error('Error fetching workflow execution analytics:', error)
    throw error
  }
}

export const getWorkflowNodeAnalytics = async (
  ecosystemId?: number,
  workflowId?: number,
  timeRange: string = '7d'
): Promise<WorkflowNodeAnalytics> => {
  try {
    const params = new URLSearchParams({ time_range: timeRange })
    if (ecosystemId) params.append('ecosystem_id', ecosystemId.toString())
    if (workflowId) params.append('workflow_id', workflowId.toString())
    
    const response = await api.get<WorkflowNodeAnalytics>(
      `/api/workflows/analytics/nodes?${params.toString()}`
    )
    return response.data
  } catch (error) {
    console.error('Error fetching workflow node analytics:', error)
    throw error
  }
}

