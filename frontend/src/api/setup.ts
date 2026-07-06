import type {
  BootstrapModelListRequest,
  BootstrapModelListResponse,
  BootstrapOperationStatusResponse,
  BootstrapRequest,
  BootstrapResponse,
  BootstrapStartResponse,
  NeedsSetupResponse,
  PlatformSetupStatus
} from '../types/setup'
import { api } from './index'
/**
 * Platform Setup API
 *
 * API functions for platform installation and setup wizard.
 * These endpoints are accessible without authentication.
 */



/**
 * Get full platform setup status with all checks.
 */
export async function getSetupStatus(): Promise<PlatformSetupStatus> {
  const response = await api.get<PlatformSetupStatus>('/api/setup/status')
  return response.data
}

/**
 * Quick check if platform needs setup.
 * Lightweight endpoint for initial page load.
 */
export async function checkNeedsSetup(): Promise<NeedsSetupResponse> {
  const response = await api.get<NeedsSetupResponse>('/api/setup/needs-setup')
  return response.data
}

/**
 * Bootstrap the platform with initial configuration.
 */
export async function bootstrapPlatform(
  request: BootstrapRequest
): Promise<BootstrapResponse> {
  const response = await api.post<BootstrapResponse>('/api/setup/bootstrap', request)
  return response.data
}

/**
 * Start async platform bootstrap operation.
 */
export async function startBootstrapPlatform(
  request: BootstrapRequest
): Promise<BootstrapStartResponse> {
  const response = await api.post<BootstrapStartResponse>('/api/setup/bootstrap/start', request)
  return response.data
}

/**
 * Poll async bootstrap operation status.
 */
export async function getBootstrapOperationStatus(
  operationId: string
): Promise<BootstrapOperationStatusResponse> {
  const response = await api.get<BootstrapOperationStatusResponse>(`/api/setup/bootstrap/${operationId}`)
  return response.data
}

/**
 * List available models for a provider during setup.
 */
export async function listSetupProviderModels(
  provider: string,
  request: BootstrapModelListRequest,
  options?: { preview?: boolean }
): Promise<BootstrapModelListResponse> {
  const response = await api.post<BootstrapModelListResponse>(
    `/api/setup/providers/${provider}/models`,
    request,
    {
      params: options?.preview ? { preview: 'true' } : undefined
    }
  )
  return response.data
}

/**
 * Validate an LLM API key (optional endpoint for UX).
 * Currently validates client-side only.
 */
export function validateApiKey(provider: string, apiKey: string): { valid: boolean; error?: string } {
  if (!apiKey || apiKey.trim().length === 0) {
    return { valid: false, error: 'API key is required' }
  }

  if (apiKey.length < 10) {
    return { valid: false, error: 'API key is too short' }
  }

  const placeholders = ['placeholder', 'your-api-key-here', 'sk-xxx', 'your_api_key']
  if (placeholders.some(p => apiKey.toLowerCase().includes(p))) {
    return { valid: false, error: 'Please enter a real API key' }
  }

  // Provider-specific validation
  if (provider === 'openai' && !apiKey.startsWith('sk-')) {
    return { valid: false, error: 'OpenAI keys should start with sk-' }
  }

  if (provider === 'anthropic' && !apiKey.startsWith('sk-ant-')) {
    return { valid: false, error: 'Anthropic keys should start with sk-ant-' }
  }

  // Ollama doesn't need a key
  if (provider === 'ollama') {
    return { valid: true }
  }

  return { valid: true }
}
