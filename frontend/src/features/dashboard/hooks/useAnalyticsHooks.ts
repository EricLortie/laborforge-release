import { UseQueryResult, useQuery } from '@tanstack/react-query'
import {
  getEmailAgents,
  getEmailConfiguration,
  getEmailProviders,
  getEmailStats,
  type EmailAgentsResponse,
  type EmailConfigurationResponse,
  type EmailProvidersResponse,
  type EmailStatsResponse
} from '../../../api/emailAnalytics'
import {
  getRagCollections,
  getRagDocuments,
  getRagStats,
  type RagCollectionsResponse,
  type RagDocumentsResponse,
  type RagStatsResponse
} from '../../../api/ragAnalytics'
import {
  getStorageCapacity,
  getStorageProviders,
  getStorageStats,
  type StorageCapacityResponse,
  type StorageProvidersResponse,
  type StorageStatsResponse
} from '../../../api/storageAnalytics'
import {
  getToolLeaderboard,
  getToolStats,
  getToolTimeseries,
  type ToolLeaderboardResponse,
  type ToolStatsResponse,
  type ToolTimeseriesResponse
} from '../../../api/toolAnalytics'
import { getWorkflowStats, type WorkflowStatsResponse } from '../../../api/workflowAnalytics'
/**
 * Analytics Hooks
 * 
 * Consolidated React Query hooks for all analytics domains.
 * Uses the new domain-specific API clients (v0.32.5).
 */


// Import API clients






// ============================================================================
// Common Types
// ============================================================================

export interface AnalyticsOptions {
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
}

// ============================================================================
// Workflow Analytics Hooks
// ============================================================================

export const useWorkflowStats = (
  options: AnalyticsOptions & {
    includeNodes?: boolean
    includeLeaderboard?: boolean
    includePromptGraphs?: boolean
  } = {},
  enabled = true
): UseQueryResult<WorkflowStatsResponse, Error> => {
  return useQuery({
    queryKey: ['workflow-stats', options],
    queryFn: () => getWorkflowStats({
      ecosystemId: options.ecosystemId,
      timeRange: options.timeRange || '7d',
      includeNodes: options.includeNodes ?? true,
      includeLeaderboard: options.includeLeaderboard ?? true,
      includePromptGraphs: options.includePromptGraphs ?? true
    }),
    enabled,
    staleTime: 5 * 60 * 1000, // 5 minutes
    refetchInterval: 5 * 60 * 1000 // Refetch every 5 minutes
  })
}

// ============================================================================
// Tool Analytics Hooks
// ============================================================================

export const useToolStats = (
  options: AnalyticsOptions & {
    includeLeaderboard?: boolean
    includeTimeseries?: boolean
    includeAgentUsage?: boolean
  } = {},
  enabled = true
): UseQueryResult<ToolStatsResponse, Error> => {
  return useQuery({
    queryKey: ['tool-stats', options],
    queryFn: () => getToolStats({
      ecosystemId: options.ecosystemId,
      timeRange: options.timeRange || '7d',
      includeLeaderboard: options.includeLeaderboard ?? true,
      includeTimeseries: options.includeTimeseries ?? false,
      includeAgentUsage: options.includeAgentUsage ?? false
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

export const useToolLeaderboard = (
  options: AnalyticsOptions & { limit?: number } = {},
  enabled = true
): UseQueryResult<ToolLeaderboardResponse, Error> => {
  return useQuery({
    queryKey: ['tool-leaderboard', options],
    queryFn: () => getToolLeaderboard({
      ecosystemId: options.ecosystemId,
      timeRange: options.timeRange || '7d',
      limit: options.limit || 20
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

export const useToolTimeseries = (
  options: AnalyticsOptions & {
    toolName?: string
    granularity?: 'hourly' | 'daily'
  } = {},
  enabled = true
): UseQueryResult<ToolTimeseriesResponse, Error> => {
  return useQuery({
    queryKey: ['tool-timeseries', options],
    queryFn: () => getToolTimeseries({
      ecosystemId: options.ecosystemId,
      toolName: options.toolName,
      timeRange: options.timeRange || '7d',
      granularity: options.granularity || 'hourly'
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

// ============================================================================
// RAG Analytics Hooks
// ============================================================================

export const useRagStats = (
  options: AnalyticsOptions & {
    includeCollections?: boolean
    includeDocuments?: boolean
    includeAudit?: boolean
  } = {},
  enabled = true
): UseQueryResult<RagStatsResponse, Error> => {
  return useQuery({
    queryKey: ['rag-stats', options],
    queryFn: () => getRagStats({
      ecosystemId: options.ecosystemId,
      timeRange: options.timeRange || '7d',
      includeCollections: options.includeCollections ?? true,
      includeDocuments: options.includeDocuments ?? true,
      includeAudit: options.includeAudit ?? false
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

export const useRagCollections = (
  options: { ecosystemId?: number; limit?: number } = {},
  enabled = true
): UseQueryResult<RagCollectionsResponse, Error> => {
  return useQuery({
    queryKey: ['rag-collections', options],
    queryFn: () => getRagCollections({
      ecosystemId: options.ecosystemId,
      limit: options.limit || 20
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

export const useRagDocuments = (
  options: {
    ecosystemId?: number
    orderBy?: 'chunks' | 'size' | 'recent'
    limit?: number
  } = {},
  enabled = true
): UseQueryResult<RagDocumentsResponse, Error> => {
  return useQuery({
    queryKey: ['rag-documents', options],
    queryFn: () => getRagDocuments({
      ecosystemId: options.ecosystemId,
      orderBy: options.orderBy || 'chunks',
      limit: options.limit || 10
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

// ============================================================================
// Storage Analytics Hooks
// ============================================================================

export const useStorageStats = (
  options: AnalyticsOptions & {
    includeProviders?: boolean
    includeLargestFiles?: boolean
    includeRecentUploads?: boolean
    includeCapacity?: boolean
  } = {},
  enabled = true
): UseQueryResult<StorageStatsResponse, Error> => {
  return useQuery({
    queryKey: ['storage-stats', options],
    queryFn: () => getStorageStats({
      ecosystemId: options.ecosystemId,
      timeRange: options.timeRange || '7d',
      includeProviders: options.includeProviders ?? true,
      includeLargestFiles: options.includeLargestFiles ?? false,
      includeRecentUploads: options.includeRecentUploads ?? true,
      includeCapacity: options.includeCapacity ?? true
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

export const useStorageProviders = (
  options: { ecosystemId?: number } = {},
  enabled = true
): UseQueryResult<StorageProvidersResponse, Error> => {
  return useQuery({
    queryKey: ['storage-providers', options],
    queryFn: () => getStorageProviders({
      ecosystemId: options.ecosystemId
    }),
    enabled,
    staleTime: 10 * 60 * 1000, // 10 minutes (providers don't change often)
    refetchInterval: 10 * 60 * 1000
  })
}

export const useStorageCapacity = (
  options: { ecosystemId?: number } = {},
  enabled = true
): UseQueryResult<StorageCapacityResponse, Error> => {
  return useQuery({
    queryKey: ['storage-capacity', options],
    queryFn: () => getStorageCapacity({
      ecosystemId: options.ecosystemId
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

// ============================================================================
// Email Analytics Hooks
// ============================================================================

export const useEmailStats = (
  options: AnalyticsOptions & {
    includeProviders?: boolean
    includeAgents?: boolean
    includeConfiguration?: boolean
  } = {},
  enabled = true
): UseQueryResult<EmailStatsResponse, Error> => {
  return useQuery({
    queryKey: ['email-stats', options],
    queryFn: () => getEmailStats({
      ecosystemId: options.ecosystemId,
      timeRange: options.timeRange || '7d',
      includeProviders: options.includeProviders ?? true,
      includeAgents: options.includeAgents ?? true,
      includeConfiguration: options.includeConfiguration ?? true
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

export const useEmailProviders = (
  options: { ecosystemId?: number } = {},
  enabled = true
): UseQueryResult<EmailProvidersResponse, Error> => {
  return useQuery({
    queryKey: ['email-providers', options],
    queryFn: () => getEmailProviders({
      ecosystemId: options.ecosystemId
    }),
    enabled,
    staleTime: 10 * 60 * 1000,
    refetchInterval: 10 * 60 * 1000
  })
}

export const useEmailAgents = (
  options: { ecosystemId?: number; limit?: number } = {},
  enabled = true
): UseQueryResult<EmailAgentsResponse, Error> => {
  return useQuery({
    queryKey: ['email-agents', options],
    queryFn: () => getEmailAgents({
      ecosystemId: options.ecosystemId,
      limit: options.limit || 10
    }),
    enabled,
    staleTime: 5 * 60 * 1000,
    refetchInterval: 5 * 60 * 1000
  })
}

export const useEmailConfiguration = (
  ecosystemId: number,
  enabled = true
): UseQueryResult<EmailConfigurationResponse, Error> => {
  return useQuery({
    queryKey: ['email-configuration', ecosystemId],
    queryFn: () => getEmailConfiguration(ecosystemId),
    enabled: enabled && !!ecosystemId,
    staleTime: 10 * 60 * 1000,
    refetchInterval: 10 * 60 * 1000
  })
}

