import type { CostAnalyticsParams, CostByAgentParams, CostByAgentResponse, CostByModalityResponse, CostByModelParams, CostByModelResponse, CostTimeSeriesParams, CostTimeSeriesResponse, TokenAnalyticsResponse, WorkflowCostsParams, WorkflowCostsResponse } from '../types/costAnalytics'
import { api } from './index'
/**
 * Cost Analytics API Client
 *
 * API functions for the cost analytics dashboard.
 */



export async function getCostTimeSeries(
  params: CostTimeSeriesParams
): Promise<CostTimeSeriesResponse> {
  const response = await api.get<CostTimeSeriesResponse>(
    '/api/cost-analytics/time-series',
    { params }
  )
  return response.data
}

export async function getCostByAgent(
  params: CostByAgentParams
): Promise<CostByAgentResponse> {
  const response = await api.get<CostByAgentResponse>(
    '/api/cost-analytics/by-agent',
    { params }
  )
  return response.data
}

export async function getCostByModel(
  params: CostByModelParams
): Promise<CostByModelResponse> {
  const response = await api.get<CostByModelResponse>(
    '/api/cost-analytics/by-model',
    { params }
  )
  return response.data
}

export async function getTokenAnalytics(
  params: CostAnalyticsParams
): Promise<TokenAnalyticsResponse> {
  const response = await api.get<TokenAnalyticsResponse>(
    '/api/cost-analytics/tokens',
    { params }
  )
  return response.data
}

export async function getWorkflowCosts(
  params: WorkflowCostsParams
): Promise<WorkflowCostsResponse> {
  const response = await api.get<WorkflowCostsResponse>(
    '/api/cost-analytics/workflows',
    { params }
  )
  return response.data
}

export async function getCostByModality(
  params: CostAnalyticsParams
): Promise<CostByModalityResponse> {
  const response = await api.get<CostByModalityResponse>(
    '/api/cost-analytics/by-modality',
    { params }
  )
  return response.data
}
