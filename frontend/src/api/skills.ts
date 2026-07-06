import type { PublicEcosystemSkillsResponse, PublicSkillDetail, PublicSkillsCatalogResponse, Skill, SkillCatalogResponse, SkillCreateRequest, SkillExecuteRequest, SkillExecuteResponse, SkillExecution, SkillExecutionListResponse, SkillExecutionSummary, SkillPreviewRequest, SkillPreviewResponse, SkillSummary, SkillUpdateRequest } from '../types/skills'
import { api } from './index'
/**
 * Skills API Client
 *
 * API functions for interacting with the Skills endpoints.
 */



// =============================================================================
// Skill Discovery
// =============================================================================

/**
 * Get the skills catalog with all accessible skills
 */
export const getSkillsCatalog = async (options?: {
  category?: string
  search?: string
  limit?: number
  offset?: number
}): Promise<SkillCatalogResponse> => {
  const params = new URLSearchParams()
  if (options?.category) params.append('category', options.category)
  if (options?.search) params.append('search', options.search)
  if (options?.limit) params.append('limit', options.limit.toString())
  if (options?.offset) params.append('offset', options.offset.toString())

  const response = await api.get<SkillCatalogResponse>(`/api/skills/catalog?${params.toString()}`)
  return response.data
}

/**
 * Get all skill categories
 */
export const getSkillCategories = async (): Promise<string[]> => {
  const response = await api.get<{ categories: string[] }>('/api/skills/categories')
  return response.data.categories
}

/**
 * Get a skill by ID
 */
export const getSkill = async (skillId: number): Promise<Skill> => {
  const response = await api.get<Skill>(`/api/skills/${skillId}`)
  return response.data
}

/**
 * Get a skill by slug
 */
export const getSkillBySlug = async (slug: string): Promise<Skill> => {
  const response = await api.get<Skill>(`/api/skills/by-slug/${slug}`)
  return response.data
}

// =============================================================================
// Skill CRUD
// =============================================================================

/**
 * Create a new skill
 */
export const createSkill = async (skill: SkillCreateRequest): Promise<Skill> => {
  const response = await api.post<Skill>('/api/skills', skill)
  return response.data
}

/**
 * Update an existing skill
 */
export const updateSkill = async (skillId: number, updates: SkillUpdateRequest): Promise<Skill> => {
  const response = await api.put<Skill>(`/api/skills/${skillId}`, updates)
  return response.data
}

/**
 * Delete a skill
 */
export const deleteSkill = async (skillId: number): Promise<void> => {
  await api.delete(`/api/skills/${skillId}`)
}

/**
 * Fork a skill to your ecosystem
 */
export const forkSkill = async (skillId: number): Promise<Skill> => {
  const response = await api.post<Skill>(`/api/skills/${skillId}/fork`)
  return response.data
}

/**
 * Publish a skill to system visibility (superuser only)
 */
export const publishSkill = async (
  skillId: number,
  options?: { visibility?: 'system' | 'public' }
): Promise<{ success: boolean; skill: Skill }> => {
  const response = await api.post<{ success: boolean; skill: Skill }>(
    `/api/skills/${skillId}/publish`,
    options || {}
  )
  return response.data
}

// =============================================================================
// Skill Execution
// =============================================================================

/**
 * Execute a skill with the given parameters
 */
export const executeSkill = async (
  skillId: number,
  request: SkillExecuteRequest
): Promise<SkillExecuteResponse> => {
  const response = await api.post<SkillExecuteResponse>(`/api/skills/${skillId}/execute`, request)
  return response.data
}

/**
 * Preview a skill's resolved prompt without executing
 */
export const previewSkill = async (
  skillId: number,
  request: SkillPreviewRequest
): Promise<SkillPreviewResponse> => {
  const response = await api.post<SkillPreviewResponse>(`/api/skills/${skillId}/preview`, request)
  return response.data
}

/**
 * Get execution history for a skill
 */
export const getSkillExecutions = async (
  skillId: number,
  options?: { limit?: number; offset?: number }
): Promise<SkillExecutionListResponse> => {
  const params = new URLSearchParams()
  if (options?.limit) params.append('limit', options.limit.toString())
  if (options?.offset) params.append('offset', options.offset.toString())

  const response = await api.get<SkillExecutionListResponse>(
    `/api/skills/${skillId}/executions?${params.toString()}`
  )
  return response.data
}

/**
 * Get recent executions across all skills
 */
export const getRecentExecutions = async (options?: {
  limit?: number
}): Promise<SkillExecutionListResponse> => {
  const params = new URLSearchParams()
  if (options?.limit) params.append('limit', options.limit.toString())

  const response = await api.get<SkillExecutionListResponse>(
    `/api/skills/executions/recent?${params.toString()}`
  )
  return response.data
}

/**
 * Get a specific execution by ID
 */
export const getSkillExecution = async (executionId: number): Promise<SkillExecution> => {
  const response = await api.get<SkillExecution>(`/api/skills/executions/${executionId}`)
  return response.data
}

// =============================================================================
// Utility Functions
// =============================================================================

/**
 * Build a skill execution request with defaults
 */
export const buildExecuteRequest = (
  parameters: Record<string, any>,
  options?: { agentId?: number; conversationId?: number }
): SkillExecuteRequest => {
  return {
    parameters,
    agent_id: options?.agentId || null,
    conversation_id: options?.conversationId || null,
  }
}

/**
 * Check if a skill has all required parameters filled
 */
export const validateSkillParameters = (
  skill: Skill,
  parameters: Record<string, any>
): { valid: boolean; missing: string[] } => {
  const schema = skill.input_schema || {}
  const required = (schema.required || []) as string[]
  const missing: string[] = []

  for (const key of required) {
    if (parameters[key] === undefined || parameters[key] === null || parameters[key] === '') {
      missing.push(key)
    }
  }

  return {
    valid: missing.length === 0,
    missing,
  }
}

// =============================================================================
// Public Discovery API (No Auth Required)
// =============================================================================

/**
 * Get the public skills catalog (no authentication required)
 */
export const getPublicSkillsCatalog = async (options?: {
  search?: string
  category?: string
  sort_by?: 'popular' | 'featured' | 'recent' | 'alphabetical'
  skip?: number
  limit?: number
}): Promise<PublicSkillsCatalogResponse> => {
  const params = new URLSearchParams()
  if (options?.search) params.append('search', options.search)
  if (options?.category) params.append('category', options.category)
  if (options?.sort_by) params.append('sort_by', options.sort_by)
  if (options?.skip !== undefined) params.append('skip', options.skip.toString())
  if (options?.limit !== undefined) params.append('limit', options.limit.toString())

  const response = await api.get<PublicSkillsCatalogResponse>(
    `/api/public/skills?${params.toString()}`
  )
  return response.data
}

/**
 * Get a public skill by slug (no authentication required)
 */
export const getPublicSkillDetail = async (slug: string): Promise<PublicSkillDetail> => {
  const response = await api.get<PublicSkillDetail>(`/api/public/skills/${slug}`)
  return response.data
}

/**
 * Get public skills for a specific ecosystem (no authentication required)
 */
export const getPublicEcosystemSkills = async (
  ecosystemSlug: string,
  options?: {
    skip?: number
    limit?: number
  }
): Promise<PublicEcosystemSkillsResponse> => {
  const params = new URLSearchParams()
  if (options?.skip !== undefined) params.append('skip', options.skip.toString())
  if (options?.limit !== undefined) params.append('limit', options.limit.toString())

  const response = await api.get<PublicEcosystemSkillsResponse>(
    `/api/public/ecosystems/${ecosystemSlug}/skills?${params.toString()}`
  )
  return response.data
}
