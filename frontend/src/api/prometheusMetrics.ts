import { api } from './index'


// Prometheus Metrics Types
export interface LLMRequestMetric {
  ecosystem_id: string
  provider: string
  model: string
  total: number
  ok: number
  error: number
}

export interface LLMLatencyMetric {
  ecosystem_id: string
  provider: string
  model: string
  total_seconds: number
  count: number
  avg_latency_ms: number
}

export interface ToolCallMetric {
  ecosystem_id: string
  tool_name: string
  total: number
  ok: number
  error: number
}

export interface ToolLatencyMetric {
  ecosystem_id: string
  tool_name: string
  total_seconds: number
  count: number
  avg_latency_ms: number
}

export interface AgentRunMetric {
  ecosystem_id: string
  total: number
  ok: number
  error: number
}

export interface AgentLatencyMetric {
  ecosystem_id: string
  total_seconds: number
  count: number
  avg_latency_ms: number
}

export interface PrometheusMetricsSummary {
  success: boolean
  data: {
    llm: {
      requests: LLMRequestMetric[]
      latency: LLMLatencyMetric[]
    }
    tools: {
      calls: ToolCallMetric[]
      latency: ToolLatencyMetric[]
    }
    agents: {
      runs: AgentRunMetric[]
      latency: AgentLatencyMetric[]
    }
  }
  timestamp: string
}

// Prometheus Metrics API Functions
export const getPrometheusMetricsSummary = async (
  ecosystemId?: number
): Promise<PrometheusMetricsSummary> => {
  try {
    const params = new URLSearchParams()
    if (ecosystemId) {
      params.append('ecosystem_id', ecosystemId.toString())
    }

    const response = await api.get<PrometheusMetricsSummary>(
      `/api/metrics/summary?${params.toString()}`
    )
    return response.data
  } catch (error) {
    console.error('Error fetching Prometheus metrics summary:', error)
    throw error
  }
}

