import { useQuery } from '@tanstack/react-query'
import {
  getCostByAgent,
  getCostByModality,
  getCostByModel,
  getCostTimeSeries,
  getTokenAnalytics,
  getWorkflowCosts
} from '../api/costAnalytics'
import type { CostAnalyticsParams, CostByAgentParams, CostByModelParams, CostTimeSeriesParams, WorkflowCostsParams } from '../types/costAnalytics'
/**
 * Cost Analytics React Query Hooks
 *
 * React Query hooks for fetching cost analytics data.
 */



const STALE_TIME = 30_000 // 30 seconds

export function useCostTimeSeries(params: CostTimeSeriesParams, enabled = true) {
  return useQuery({
    queryKey: ['cost-analytics', 'time-series', params],
    queryFn: () => getCostTimeSeries(params),
    staleTime: STALE_TIME,
    enabled,
  })
}

export function useCostByAgent(params: CostByAgentParams, enabled = true) {
  return useQuery({
    queryKey: ['cost-analytics', 'by-agent', params],
    queryFn: () => getCostByAgent(params),
    staleTime: STALE_TIME,
    enabled,
  })
}

export function useCostByModel(params: CostByModelParams, enabled = true) {
  return useQuery({
    queryKey: ['cost-analytics', 'by-model', params],
    queryFn: () => getCostByModel(params),
    staleTime: STALE_TIME,
    enabled,
  })
}

export function useTokenAnalytics(params: CostAnalyticsParams, enabled = true) {
  return useQuery({
    queryKey: ['cost-analytics', 'tokens', params],
    queryFn: () => getTokenAnalytics(params),
    staleTime: STALE_TIME,
    enabled,
  })
}

export function useWorkflowCosts(params: WorkflowCostsParams, enabled = true) {
  return useQuery({
    queryKey: ['cost-analytics', 'workflows', params],
    queryFn: () => getWorkflowCosts(params),
    staleTime: STALE_TIME,
    enabled,
  })
}

export function useCostByModality(params: CostAnalyticsParams, enabled = true) {
  return useQuery({
    queryKey: ['cost-analytics', 'by-modality', params],
    queryFn: () => getCostByModality(params),
    staleTime: STALE_TIME,
    enabled,
  })
}
