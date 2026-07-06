
/**
 * Types for platform setup wizard
 */

export type PlatformState = 'fresh' | 'bootstrapped' | 'configured' | 'operational'

export interface SetupCheckResult {
  name: string
  passed: boolean
  details?: string
}

export interface PlatformSetupStatus {
  state: PlatformState
  needs_setup: boolean
  checks: SetupCheckResult[]
  recommendations: string[]
  details: {
    table_count?: number
    ecosystem_count?: number
    agent_count?: number
    llm_providers?: string[]
    admin?: {
      ecosystem_id: number
      ecosystem_name: string
      admin_agent_exists: boolean
      admin_agent_id: number | null
    }
  }
}

export interface NeedsSetupResponse {
  needs_setup: boolean
  state: PlatformState
}

export interface BootstrapRequest {
  platform_name: string
  admin_email: string
  admin_name?: string
  llm_provider: 'openai' | 'anthropic' | 'openrouter' | 'google' | 'ollama'
  api_key: string
  text_generation_model: string
  purpose?: string
}

export interface BootstrapModelListRequest {
  api_key?: string
  custom_endpoint?: string
  capability?: string
}

export interface BootstrapModelListResponse {
  provider: string
  models: Array<Record<string, any>>
  error?: string
}

export interface BootstrapResponse {
  success: boolean
  state: string
  message: string
  admin_agent_id?: number
  redirect_url?: string
  error?: string
}

export interface BootstrapStartResponse {
  success: boolean
  operation_id?: string
  state: string
  message: string
  status_url?: string
  error?: string
}

export interface BootstrapOperationStep {
  step: string
  success: boolean
  message?: string
  error?: string
}

export interface BootstrapOperationStatusResponse {
  operation_id: string
  status: string
  state: string
  progress: number
  current_step?: string
  steps: BootstrapOperationStep[]
  redirect_url?: string
  error?: string
}

export const LLM_PROVIDERS = [
  { value: 'openai', label: 'OpenAI', placeholder: 'sk-...' },
  { value: 'anthropic', label: 'Anthropic', placeholder: 'sk-ant-...' },
  { value: 'openrouter', label: 'OpenRouter', placeholder: 'sk-or-...' },
  { value: 'google', label: 'Google AI', placeholder: 'AI...' },
  { value: 'ollama', label: 'Ollama (Local)', placeholder: '(no key needed)' },
] as const

export type LLMProvider = typeof LLM_PROVIDERS[number]['value']
