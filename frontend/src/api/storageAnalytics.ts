import { logError } from '../utils/errorHandling'
import { api } from './index'
/**
 * Storage Analytics API Client
 * 
 * Provides TypeScript functions for accessing storage analytics endpoints.
 * New in v0.32.5
 */



// ============================================================================
// Type Definitions
// ============================================================================

export interface StorageProviderOverview {
  total_providers: number
  active_providers: number
  inactive_providers: number
  providers_by_type: Record<string, number>
}

export interface StorageFileStats {
  total_files: number
  total_size_bytes: number
  total_versions: number
  files_by_provider: Record<string, number>
  size_by_provider: Record<string, number>
  files_by_type: Record<string, number>
  average_file_size_bytes: number
  median_file_size_bytes: number
}

export interface StorageFileActivity {
  uploads_count: number
  bandwidth_usage_bytes: number
  recent_activity_count: number
}

export interface StorageProcessingJobs {
  total_jobs: number
  completed_jobs: number
  failed_jobs: number
  pending_jobs: number
  success_rate: number
  jobs_by_status: Record<string, number>
}

export interface StorageProviderDetail {
  provider_id: number
  provider_name: string
  provider_type: string
  file_count: number
  total_size_bytes: number
  is_active: boolean
}

export interface StorageFileListing {
  file_id: number
  file_name: string
  size_bytes: number
  provider_name: string
  uploaded_at: string
}

export interface StorageCapacityInfo {
  total_capacity_bytes: number | null
  used_capacity_bytes: number
  available_capacity_bytes: number | null
  usage_percentage: number | null
  quota_limit_bytes: number | null
}

export interface StorageStatsResponse {
  success: boolean
  data: {
    provider_overview: StorageProviderOverview
    file_stats: StorageFileStats
    file_activity: StorageFileActivity
    processing_jobs: StorageProcessingJobs
    providers?: StorageProviderDetail[]
    largest_files?: StorageFileListing[]
    recent_uploads?: StorageFileListing[]
    capacity?: StorageCapacityInfo
    ecosystem_id: number | null
    time_range: string
    timestamp: string
  }
  timestamp: string
}

export interface StorageProvidersResponse {
  success: boolean
  data: StorageProviderDetail[]
  total: number
  timestamp: string
}

export interface StorageCapacityResponse {
  success: boolean
  data: StorageCapacityInfo
  timestamp: string
}

// ============================================================================
// API Functions
// ============================================================================

/**
 * Get comprehensive storage statistics
 * 
 * @param options Query options
 * @returns Storage statistics data
 */
export const getStorageStats = async (options?: {
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  includeProviders?: boolean
  includeLargestFiles?: boolean
  includeRecentUploads?: boolean
  includeCapacity?: boolean
  fileLimit?: number
}): Promise<StorageStatsResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    if (options?.timeRange) {
      params.append('time_range', options.timeRange)
    }
    if (options?.includeProviders !== undefined) {
      params.append('include_providers', String(options.includeProviders))
    }
    if (options?.includeLargestFiles !== undefined) {
      params.append('include_largest_files', String(options.includeLargestFiles))
    }
    if (options?.includeRecentUploads !== undefined) {
      params.append('include_recent_uploads', String(options.includeRecentUploads))
    }
    if (options?.includeCapacity !== undefined) {
      params.append('include_capacity', String(options.includeCapacity))
    }
    if (options?.fileLimit !== undefined) {
      params.append('file_limit', String(options.fileLimit))
    }
    
    const queryString = params.toString()
    const url = `/api/storage/stats${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getStorageStats', options })
    throw error
  }
}

/**
 * Get storage providers
 * 
 * @param options Query options
 * @returns Storage providers data
 */
export const getStorageProviders = async (options?: {
  ecosystemId?: number
}): Promise<StorageProvidersResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    
    const queryString = params.toString()
    const url = `/api/storage/providers${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getStorageProviders', options })
    throw error
  }
}

/**
 * Get storage capacity information
 * 
 * @param options Query options
 * @returns Storage capacity data
 */
export const getStorageCapacity = async (options?: {
  ecosystemId?: number
}): Promise<StorageCapacityResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    
    const queryString = params.toString()
    const url = `/api/storage/capacity${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getStorageCapacity', options })
    throw error
  }
}

