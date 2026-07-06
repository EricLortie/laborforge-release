import { api } from './index'
/**
 * Database Providers API Client
 * 
 * Handles all API calls for database provider management, ecosystem database
 * configuration, and data residency policies.
 */



// ============================================================================
// Types
// ============================================================================

export interface DatabaseProvider {
  id: number;
  provider_name: string;
  display_name: string;
  provider_type: 'relational' | 'document' | 'key_value' | 'graph';
  description?: string;
  connection_template: Record<string, any>;
  is_system_provider: boolean;
  is_default: boolean;
  is_active: boolean;
  supports_migrations: boolean;
  supports_transactions: boolean;
  supports_json: boolean;
  supports_full_text_search: boolean;
  created_at: string;
  updated_at: string;
}

export interface DatabaseProviderListResponse {
  providers: DatabaseProvider[];
  total: number;
  page: number;
  page_size: number;
}

export interface EcosystemDatabaseConfig {
  id: number;
  ecosystem_id: number;
  database_provider_id: number;
  connection_config: Record<string, any>;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  provider: DatabaseProvider;
}

export interface EcosystemDatabaseConfigCreate {
  ecosystem_id: number;
  database_provider_id: number;
  connection_config: Record<string, any>;
  is_active?: boolean;
}

export interface EcosystemDatabaseConfigUpdate {
  connection_config?: Record<string, any>;
  is_active?: boolean;
}

export interface ConnectionTestRequest {
  database_provider_id: number;
  connection_config: Record<string, any>;
}

export interface ConnectionTestResponse {
  status: 'success' | 'failed';
  latency_ms?: number;
  connected_as?: string;
  database?: string;
  ssl_enabled?: boolean;
  error?: string;
  error_type?: string;
}

export interface DatabaseHealthResponse {
  status: 'healthy' | 'degraded' | 'unhealthy';
  response_time_ms?: number;
  active_connections?: number;
  max_connections?: number;
  size_mb?: number;
  uptime_seconds?: number;
  error?: string;
}

export interface DataResidencyPolicy {
  id: number;
  policy_name: string;
  display_name: string;
  description?: string;
  policy_type: string;
  default_strategy: string;
  strategy_config: Record<string, any>;
  is_system_default: boolean;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface EcosystemDataResidencyConfig {
  id: number;
  ecosystem_id: number;
  data_residency_policy_id: number;
  custom_strategy_config?: Record<string, any>;
  created_at: string;
  updated_at: string;
  policy: DataResidencyPolicy;
}

export interface EcosystemDataResidencyConfigCreate {
  ecosystem_id: number;
  data_residency_policy_id: number;
  custom_strategy_config?: Record<string, any>;
}

// ============================================================================
// Database Provider API
// ============================================================================

/**
 * List all available database providers
 */
export const listDatabaseProviders = async (params?: {
  provider_type?: string;
  is_active?: boolean;
  supports_migrations?: boolean;
  page?: number;
  page_size?: number;
}): Promise<DatabaseProviderListResponse> => {
  const response = await api.get('/database-providers', { params });
  return response.data;
};

/**
 * Get a specific database provider by ID
 */
export const getDatabaseProvider = async (providerId: number): Promise<DatabaseProvider> => {
  const response = await api.get(`/database-providers/${providerId}`);
  return response.data;
};

/**
 * Test database connection without saving configuration
 */
export const testDatabaseConnection = async (
  request: ConnectionTestRequest
): Promise<ConnectionTestResponse> => {
  const response = await api.post('/database-providers/test-connection', request);
  return response.data;
};

// ============================================================================
// Ecosystem Database Configuration API
// ============================================================================

/**
 * Get database configuration for a specific ecosystem
 */
export const getEcosystemDatabaseConfig = async (
  ecosystemId: number
): Promise<EcosystemDatabaseConfig> => {
  const response = await api.get(`/database-providers/ecosystems/${ecosystemId}/config`);
  return response.data;
};

/**
 * Create database configuration for an ecosystem
 */
export const createEcosystemDatabaseConfig = async (
  ecosystemId: number,
  config: EcosystemDatabaseConfigCreate
): Promise<EcosystemDatabaseConfig> => {
  const response = await api.post(
    `/database-providers/ecosystems/${ecosystemId}/config`,
    config
  );
  return response.data;
};

/**
 * Update database configuration for an ecosystem
 */
export const updateEcosystemDatabaseConfig = async (
  ecosystemId: number,
  config: EcosystemDatabaseConfigUpdate
): Promise<EcosystemDatabaseConfig> => {
  const response = await api.put(
    `/database-providers/ecosystems/${ecosystemId}/config`,
    config
  );
  return response.data;
};

/**
 * Delete database configuration for an ecosystem
 */
export const deleteEcosystemDatabaseConfig = async (
  ecosystemId: number
): Promise<{ message: string }> => {
  const response = await api.delete(`/database-providers/ecosystems/${ecosystemId}/config`);
  return response.data;
};

/**
 * Get health status of ecosystem's database
 */
export const getEcosystemDatabaseHealth = async (
  ecosystemId: number
): Promise<DatabaseHealthResponse> => {
  const response = await api.get(`/database-providers/ecosystems/${ecosystemId}/health`);
  return response.data;
};

// ============================================================================
// Data Residency Policy API
// ============================================================================

/**
 * List all available data residency policies
 */
export const listDataResidencyPolicies = async (params?: {
  policy_type?: string;
  is_active?: boolean;
}): Promise<DataResidencyPolicy[]> => {
  const response = await api.get('/database-providers/policies', { params });
  return response.data;
};

/**
 * Get a specific data residency policy by ID
 */
export const getDataResidencyPolicy = async (policyId: number): Promise<DataResidencyPolicy> => {
  const response = await api.get(`/database-providers/policies/${policyId}`);
  return response.data;
};

/**
 * Get data residency configuration for a specific ecosystem
 */
export const getEcosystemDataResidencyConfig = async (
  ecosystemId: number
): Promise<EcosystemDataResidencyConfig> => {
  const response = await api.get(
    `/database-providers/ecosystems/${ecosystemId}/residency-config`
  );
  return response.data;
};

/**
 * Create data residency configuration for an ecosystem
 */
export const createEcosystemDataResidencyConfig = async (
  ecosystemId: number,
  config: EcosystemDataResidencyConfigCreate
): Promise<EcosystemDataResidencyConfig> => {
  const response = await api.post(
    `/database-providers/ecosystems/${ecosystemId}/residency-config`,
    config
  );
  return response.data;
};

// ============================================================================
// Helper Functions
// ============================================================================

/**
 * Get provider type badge color
 */
export const getProviderTypeBadgeColor = (
  providerType: string
): 'primary' | 'secondary' | 'success' | 'warning' | 'error' | 'info' => {
  switch (providerType) {
    case 'relational':
      return 'primary';
    case 'document':
      return 'success';
    case 'key_value':
      return 'warning';
    case 'graph':
      return 'secondary';
    default:
      return 'info';
  }
};

/**
 * Get health status badge color
 */
export const getHealthStatusBadgeColor = (
  status: string
): 'success' | 'warning' | 'error' => {
  switch (status) {
    case 'healthy':
      return 'success';
    case 'degraded':
      return 'warning';
    case 'unhealthy':
    case 'failed':
      return 'error';
    default:
      return 'warning';
  }
};

/**
 * Format uptime seconds to human-readable string
 */
export const formatUptime = (seconds: number): string => {
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  
  if (days > 0) {
    return `${days}d ${hours}h`;
  } else if (hours > 0) {
    return `${hours}h ${minutes}m`;
  } else {
    return `${minutes}m`;
  }
};

/**
 * Format database size to human-readable string
 */
export const formatDatabaseSize = (sizeMb: number): string => {
  if (sizeMb >= 1024) {
    return `${(sizeMb / 1024).toFixed(2)} GB`;
  } else {
    return `${sizeMb.toFixed(2)} MB`;
  }
};

