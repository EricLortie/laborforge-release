import { logError } from '../utils/errorHandling'
import { api } from './index'
/**
 * RAG Analytics API Client
 * 
 * Provides TypeScript functions for accessing RAG system analytics endpoints.
 * New in v0.32.5
 */



// ============================================================================
// Type Definitions
// ============================================================================

export interface RagProviderOverview {
  total_providers: number
  active_providers: number
  inactive_providers: number
  total_collections: number
  total_vectors: number
  providers_by_type: Record<string, number>
}

export interface RagDocumentStats {
  total_documents: number
  processed_documents: number
  pending_documents: number
  failed_documents: number
  total_chunks: number
  average_chunks_per_document: number
  total_size_bytes: number
  documents_by_status: Record<string, number>
  documents_by_chunking_strategy: Record<string, number>
}

export interface RagVectorAnalytics {
  total_queries: number
  average_query_latency_ms: number
  p95_query_latency_ms: number
  total_query_cost: number
  error_rate: number
}

export interface RagCollectionDetail {
  collection_id: number
  collection_name: string
  provider_name: string
  vector_count: number
  dimension: number
  distance_metric: string
  embedding_model: string
  last_updated_at: string | null
}

export interface RagDocumentLeaderboardItem {
  document_id: number
  document_name: string
  chunk_count: number
  size_bytes: number
  processing_status: string
  chunking_strategy: string
  created_at: string
}

export interface RagStatsResponse {
  success: boolean
  data: {
    provider_overview: RagProviderOverview
    document_stats: RagDocumentStats
    vector_analytics: RagVectorAnalytics
    embedding_model_info?: any
    collections?: RagCollectionDetail[]
    documents?: RagDocumentLeaderboardItem[]
    audit_summary?: any
    ecosystem_id: number | null
    time_range: string
    timestamp: string
  }
  timestamp: string
}

export interface RagCollectionsResponse {
  success: boolean
  data: RagCollectionDetail[]
  total: number
  timestamp: string
}

export interface RagDocumentsResponse {
  success: boolean
  data: RagDocumentLeaderboardItem[]
  total: number
  timestamp: string
}

// ============================================================================
// API Functions
// ============================================================================

/**
 * Get comprehensive RAG statistics
 * 
 * @param options Query options
 * @returns RAG statistics data
 */
export const getRagStats = async (options?: {
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  includeCollections?: boolean
  includeDocuments?: boolean
  includeAudit?: boolean
  collectionLimit?: number
  documentLimit?: number
}): Promise<RagStatsResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    if (options?.timeRange) {
      params.append('time_range', options.timeRange)
    }
    if (options?.includeCollections !== undefined) {
      params.append('include_collections', String(options.includeCollections))
    }
    if (options?.includeDocuments !== undefined) {
      params.append('include_documents', String(options.includeDocuments))
    }
    if (options?.includeAudit !== undefined) {
      params.append('include_audit', String(options.includeAudit))
    }
    if (options?.collectionLimit !== undefined) {
      params.append('collection_limit', String(options.collectionLimit))
    }
    if (options?.documentLimit !== undefined) {
      params.append('document_limit', String(options.documentLimit))
    }
    
    const queryString = params.toString()
    const url = `/api/rag/stats${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getRagStats', options })
    throw error
  }
}

/**
 * Get vector collections
 * 
 * @param options Query options
 * @returns Vector collections data
 */
export const getRagCollections = async (options?: {
  ecosystemId?: number
  limit?: number
}): Promise<RagCollectionsResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    if (options?.limit !== undefined) {
      params.append('limit', String(options.limit))
    }
    
    const queryString = params.toString()
    const url = `/api/rag/collections${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getRagCollections', options })
    throw error
  }
}

/**
 * Get documents leaderboard
 * 
 * @param options Query options
 * @returns Documents leaderboard data
 */
export const getRagDocuments = async (options?: {
  ecosystemId?: number
  orderBy?: 'chunks' | 'size' | 'recent'
  limit?: number
}): Promise<RagDocumentsResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    if (options?.orderBy) {
      params.append('order_by', options.orderBy)
    }
    if (options?.limit !== undefined) {
      params.append('limit', String(options.limit))
    }
    
    const queryString = params.toString()
    const url = `/api/rag/documents${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getRagDocuments', options })
    throw error
  }
}

