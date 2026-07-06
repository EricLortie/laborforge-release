import { api } from './index'

export interface PublicMCPUsage {
  window_days: number
  call_count: number
  success_count: number
  failure_count: number
  success_rate: number | null
  avg_latency_ms: number | null
  last_used_at: string | null
}

export interface PublicMCPServer {
  id: number
  name: string
  display_name: string
  description?: string | null
  status: string
  enabled: boolean
  transport_type: string
  scope: string
  is_internal: boolean
  is_official: boolean
  tool_count: number
  capabilities: string[]
  last_tool_sync?: string | null
  analytics: PublicMCPUsage
}

export interface PublicMCPTool {
  name: string
  title: string
  description?: string | null
  capabilities: string[]
  annotations: {
    readOnlyHint?: boolean
    destructiveHint?: boolean
    idempotentHint?: boolean
    openWorldHint?: boolean
    title?: string
  }
  input_properties: Array<{
    name: string
    type: string
    description?: string | null
    required: boolean
  }>
  usage: PublicMCPUsage
}

export interface PublicMCPServerListResponse {
  servers: PublicMCPServer[]
  total: number
  summary: {
    server_count: number
    tool_count: number
    recent_call_count: number
    success_rate: number | null
    window_days: number
  }
}

export interface PublicMCPServerDetailResponse {
  server: PublicMCPServer
  tools: PublicMCPTool[]
  summary: {
    tool_count: number
    recent_call_count: number
    success_rate: number | null
    window_days: number
  }
}

export const listPublicMCPServers = async (options?: {
  search?: string
  scope?: string
}): Promise<PublicMCPServerListResponse> => {
  const response = await api.get<PublicMCPServerListResponse>('/api/public/mcp-servers', {
    params: {
      search: options?.search || undefined,
      scope: options?.scope || undefined,
    },
  })
  return response.data
}

export const getPublicMCPServer = async (
  instanceId: number
): Promise<PublicMCPServerDetailResponse> => {
  const response = await api.get<PublicMCPServerDetailResponse>(`/api/public/mcp-servers/${instanceId}`)
  return response.data
}
