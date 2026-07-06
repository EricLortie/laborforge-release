import { logError } from '../utils/errorHandling'
import { api } from './index'
/**
 * Email Analytics API Client
 * 
 * Provides TypeScript functions for accessing email system analytics endpoints.
 * New in v0.32.5
 */



// ============================================================================
// Type Definitions
// ============================================================================

export interface EmailProviderOverview {
  total_providers: number
  active_providers: number
  inactive_providers: number
  providers_by_type: Record<string, number>
  inbound_capable: number
  outbound_capable: number
}

export interface EmailAgentMapping {
  agents_with_email: number
  agents_without_email: number
  total_agents: number
  email_coverage_percentage: number
}

export interface EmailConversationStats {
  email_conversations: number
  email_messages: number
  average_messages_per_conversation: number
}

export interface EmailActivityLogs {
  estimated_sent_count: number
  estimated_received_count: number
  log_entries_count: number
}

export interface EmailProviderDetail {
  provider_id: number
  provider_name: string
  provider_type: string
  is_active: boolean
  supports_inbound: boolean
  supports_outbound: boolean
  configuration_complete: boolean
}

export interface EmailAgentDetail {
  agent_id: number
  agent_name: string
  email: string | null
  conversation_count: number
  message_count: number
  last_activity_at: string | null
}

export interface EmailConfigurationStatus {
  providers_configured: boolean
  inbound_enabled: boolean
  outbound_enabled: boolean
  agents_have_emails: boolean
  integration_ready: boolean
  missing_requirements: string[]
}

export interface EmailStatsResponse {
  success: boolean
  data: {
    provider_overview: EmailProviderOverview
    agent_mapping: EmailAgentMapping
    conversation_stats: EmailConversationStats
    activity_logs: EmailActivityLogs
    providers?: EmailProviderDetail[]
    email_agents?: EmailAgentDetail[]
    configuration?: EmailConfigurationStatus
    ecosystem_id: number | null
    time_range: string
    timestamp: string
  }
  timestamp: string
}

export interface EmailProvidersResponse {
  success: boolean
  data: EmailProviderDetail[]
  total: number
  timestamp: string
}

export interface EmailAgentsResponse {
  success: boolean
  data: EmailAgentDetail[]
  total: number
  timestamp: string
}

export interface EmailConfigurationResponse {
  success: boolean
  data: EmailConfigurationStatus
  timestamp: string
}

// ============================================================================
// API Functions
// ============================================================================

/**
 * Get comprehensive email statistics
 * 
 * @param options Query options
 * @returns Email statistics data
 */
export const getEmailStats = async (options?: {
  ecosystemId?: number
  timeRange?: '1d' | '7d' | '30d' | '90d'
  includeProviders?: boolean
  includeAgents?: boolean
  includeConfiguration?: boolean
  agentLimit?: number
}): Promise<EmailStatsResponse> => {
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
    if (options?.includeAgents !== undefined) {
      params.append('include_agents', String(options.includeAgents))
    }
    if (options?.includeConfiguration !== undefined) {
      params.append('include_configuration', String(options.includeConfiguration))
    }
    if (options?.agentLimit !== undefined) {
      params.append('agent_limit', String(options.agentLimit))
    }
    
    const queryString = params.toString()
    const url = `/api/email/stats${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEmailStats', options })
    throw error
  }
}

/**
 * Get email providers
 * 
 * @param options Query options
 * @returns Email providers data
 */
export const getEmailProviders = async (options?: {
  ecosystemId?: number
}): Promise<EmailProvidersResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    
    const queryString = params.toString()
    const url = `/api/email/providers${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEmailProviders', options })
    throw error
  }
}

/**
 * Get email-enabled agents
 * 
 * @param options Query options
 * @returns Email agents data
 */
export const getEmailAgents = async (options?: {
  ecosystemId?: number
  limit?: number
}): Promise<EmailAgentsResponse> => {
  try {
    const params = new URLSearchParams()
    
    if (options?.ecosystemId !== undefined) {
      params.append('ecosystem_id', String(options.ecosystemId))
    }
    if (options?.limit !== undefined) {
      params.append('limit', String(options.limit))
    }
    
    const queryString = params.toString()
    const url = `/api/email/agents${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEmailAgents', options })
    throw error
  }
}

/**
 * Get email configuration status
 * 
 * @param ecosystemId Ecosystem ID (required for configuration check)
 * @returns Email configuration status
 */
export const getEmailConfiguration = async (
  ecosystemId: number
): Promise<EmailConfigurationResponse> => {
  try {
    const params = new URLSearchParams()
    params.append('ecosystem_id', String(ecosystemId))
    
    const queryString = params.toString()
    const url = `/api/email/configuration${queryString ? `?${queryString}` : ''}`
    
    const response = await api.get(url)
    return response.data
  } catch (error) {
    logError(error, { context: 'getEmailConfiguration', ecosystemId })
    throw error
  }
}

