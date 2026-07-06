
/**
 * Skills Type Definitions
 *
 * Skills are reusable, parameterized prompt templates that agents can discover and execute.
 * They bridge the gap between atomic tools and complex workflows.
 */

// =============================================================================
// Core Skill Types
// =============================================================================

export interface Skill {
  id: number
  slug: string
  name: string
  description: string | null
  category: string | null
  prompt_template: string
  input_schema: Record<string, any>
  output_format: string | null
  required_tools: string[]
  required_capabilities: string[]
  ecosystem_id: number | null
  visibility: 'ecosystem' | 'system' | 'public'
  is_system: boolean
  source_skill_id: number | null
  version: string
  author: string | null
  tags: string[]
  icon: string | null
  is_active: boolean
  // Publishing & Discovery
  is_published: boolean
  published_at: string | null
  listed: boolean
  indexable: boolean
  featured: boolean
  verified: boolean
  // Fork Policy
  fork_policy: 'disabled' | 'with_attribution' | 'open'
  attribution_required: boolean
  // Usage tracking
  execution_count: number
  fork_count: number
  last_executed_at: string | null
  created_at: string
  updated_at: string
}

export interface SkillSummary {
  id: number
  slug: string
  name: string
  description: string | null
  category: string | null
  visibility: 'ecosystem' | 'system' | 'public'
  is_system: boolean
  required_tools: string[]
  tags: string[]
  icon: string | null
  featured: boolean
  verified: boolean
  execution_count: number
  fork_count: number
}

// =============================================================================
// Public Discovery Types
// =============================================================================

export interface SkillAISummary {
  title: string
  summary: string
  key_points?: string[]
  tags?: string[]
  use_cases?: string[]
  prerequisites?: string[]
}

export interface PublicSkill {
  id: number
  slug: string
  name: string
  description: string | null
  category: string | null
  visibility: 'ecosystem' | 'system' | 'public'
  is_system: boolean
  verified: boolean
  featured: boolean
  icon: string | null
  tags: string[]
  author: string | null
  version: string
  param_count: number
  required_param_count: number
  required_tools: string[]
  execution_count: number
  fork_count: number
  summary: SkillAISummary | null
}

export interface PublicSkillDetail extends PublicSkill {
  parameters: SkillParameter[]
  /** Published prompt body; `{{name}}` placeholders match input schema properties. */
  prompt_template?: string
  input_schema: Record<string, any>
  output_format: string | null
  required_capabilities: string[]
  fork_policy: string
  attribution_required: boolean
  last_executed_at: string | null
  published_at: string | null
  created_at: string | null
  ecosystem: {
    id: number
    slug: string
    name: string
  } | null
  source_skill: {
    id: number
    slug: string
    name: string
  } | null
}

export interface PublicSkillsCatalogResponse {
  total: number
  skip: number
  limit: number
  categories: string[]
  results: PublicSkill[]
}

export interface PublicEcosystemSkillsResponse {
  ecosystem_id: number
  ecosystem_slug: string
  total: number
  results: Array<PublicSkill & { is_ecosystem_skill: boolean }>
}

export interface SkillParameter {
  name: string
  type: string
  description: string
  required: boolean
  enum?: string[]
  default?: any
}

// =============================================================================
// Skill Execution Types
// =============================================================================

export interface SkillExecution {
  id: number
  skill_id: number
  skill_version: string
  ecosystem_id: number
  agent_id: number | null
  conversation_id: number | null
  user_id: number | null
  input_parameters: Record<string, any>
  resolved_prompt: string | null
  status: 'pending' | 'running' | 'completed' | 'failed'
  output: string | null
  error_message: string | null
  started_at: string | null
  completed_at: string | null
  duration_ms: number | null
  input_tokens: number
  output_tokens: number
  total_cost_usd: number
}

export interface SkillExecutionSummary {
  id: number
  skill_id: number
  status: 'pending' | 'running' | 'completed' | 'failed'
  output_preview: string | null
  duration_ms: number | null
  input_tokens: number
  output_tokens: number
  total_cost_usd: number
  started_at: string | null
  completed_at: string | null
}

// =============================================================================
// API Request/Response Types
// =============================================================================

export interface SkillCreateRequest {
  slug?: string
  name: string
  description?: string | null
  category?: string | null
  prompt_template: string
  input_schema?: Record<string, any>
  output_format?: string | null
  required_tools?: string[]
  required_capabilities?: string[]
  visibility?: 'ecosystem' | 'system' | 'public'
  tags?: string[]
  icon?: string | null
}

export interface SkillUpdateRequest {
  name?: string
  description?: string | null
  category?: string | null
  prompt_template?: string
  input_schema?: Record<string, any>
  output_format?: string | null
  required_tools?: string[]
  required_capabilities?: string[]
  visibility?: 'ecosystem' | 'system' | 'public'
  tags?: string[]
  icon?: string | null
  is_active?: boolean
}

export interface SkillExecuteRequest {
  parameters: Record<string, any>
  agent_id?: number | null
  conversation_id?: number | null
}

export interface SkillExecuteResponse {
  execution_id: number
  status: string
  output: string | null
  resolved_prompt: string
  duration_ms: number | null
  input_tokens: number
  output_tokens: number
  total_cost_usd: number
  error_message: string | null
}

export interface SkillPreviewRequest {
  parameters: Record<string, any>
}

export interface SkillPreviewResponse {
  skill_slug: string
  skill_name: string
  resolved_prompt: string
  parameters_used: Record<string, any>
}

export interface SkillCatalogResponse {
  skills: SkillSummary[]
  categories: string[]
  total: number
}

export interface SkillExecutionListResponse {
  executions: SkillExecutionSummary[]
  total: number
}

// =============================================================================
// Category Colors - Re-exported from centralized entityStyles
// =============================================================================

// Re-export from the centralized styling system for backward compatibility
export {
  CATEGORY_COLORS as SKILL_CATEGORY_COLORS,
  getCategoryColor as getSkillCategoryColor,
} from '../components/common/entityStyles'

// =============================================================================
// Visibility Types
// =============================================================================

export type SkillVisibility = 'ecosystem' | 'system' | 'public'

export const SKILL_VISIBILITY_LABELS: Record<SkillVisibility, string> = {
  ecosystem: 'Ecosystem Only',
  system: 'System-Wide',
  public: 'Public',
}

export const SKILL_VISIBILITY_DESCRIPTIONS: Record<SkillVisibility, string> = {
  ecosystem: 'Only available within your ecosystem',
  system: 'Available to all ecosystems on the platform',
  public: 'Discoverable and usable by all',
}
