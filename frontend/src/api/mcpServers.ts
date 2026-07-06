import { api } from './index'

export interface MCPServerInstance {
  id: number
  definition_id: number
  ecosystem_id: number | null
  instance_name: string
  container_name?: string | null
  status: string
  connection_config: Record<string, unknown>
  region?: string | null
  cpu_limit?: number | null
  memory_limit_mb?: number | null
  enabled: boolean
  last_health_check?: string | null
  last_error?: string | null
  last_tool_sync?: string | null
  created_at: string
  updated_at: string
  definition_name?: string | null
  discovered_tool_count: number
}

export interface MCPDiscoveredTool {
  tool_name?: string
  name?: string
  description?: string
  enabled?: boolean
  category?: string
  input_schema?: Record<string, unknown>
  inputSchema?: Record<string, unknown>
  [key: string]: unknown
}

export interface MCPToolCallLog {
  id: number
  timestamp: string
  mcp_instance_id: number
  instance_name?: string | null
  definition_name?: string | null
  tool_name: string
  success: boolean
  duration_ms?: number | null
  error_message?: string | null
  agent_id: number
  agent_name?: string | null
  agent_slug?: string | null
  conversation_id?: number | null
  message_id?: number | null
  arguments_keys: string[]
}

export interface MCPToolCallListResponse {
  items: MCPToolCallLog[]
  total: number
}

export interface MCPServerDiagnostics {
  instance: MCPServerInstance
  definition?: {
    id: number
    name: string
    display_name: string
    transport_type: string
    scope: string
    is_internal: boolean
    is_official: boolean
  } | null
  tools: {
    count: number
    sample: Array<{ tool_name: string; enabled: boolean }>
  }
  recent_tool_calls: {
    count: number
    failed_count: number
    items: Array<{
      id: number
      timestamp?: string | null
      ecosystem_id?: number | null
      agent_id?: number | null
      conversation_id?: number | null
      tool_name: string
      success: boolean
      duration_ms?: number | null
      error_message?: string | null
    }>
  }
  recent_logs: {
    count: number
    items: Array<Record<string, unknown>>
  }
}

export const listMCPServers = async (options?: {
  scope?: 'ecosystem' | 'platform'
  includeDisabled?: boolean
}): Promise<MCPServerInstance[]> => {
  const response = await api.get<MCPServerInstance[]>('/api/mcp-servers/', {
    params: {
      scope: options?.scope ?? 'ecosystem',
      include_disabled: options?.includeDisabled ?? true,
    },
  })
  return response.data
}

export const getMCPServerDiagnostics = async (
  instanceId: number
): Promise<MCPServerDiagnostics> => {
  const response = await api.get<MCPServerDiagnostics>(`/api/mcp-servers/${instanceId}/diagnostics`)
  return response.data
}

export const getMCPServerTools = async (
  instanceId: number
): Promise<MCPDiscoveredTool[]> => {
  const response = await api.get<MCPDiscoveredTool[]>(`/api/mcp-servers/${instanceId}/tools`)
  return response.data
}

export const listMCPToolCalls = async (options?: {
  limit?: number
  offset?: number
  success?: boolean
  mcpInstanceId?: number
}): Promise<MCPToolCallListResponse> => {
  const response = await api.get<MCPToolCallListResponse>('/api/mcp-servers/tool-calls', {
    params: {
      limit: options?.limit ?? 200,
      offset: options?.offset ?? 0,
      success: options?.success,
      mcp_instance_id: options?.mcpInstanceId,
    },
  })
  return response.data
}
