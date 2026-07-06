import type { AgentRead } from '../types'
import type { AgentJobAssignmentUpsert } from '../types/jobs'
import type { AgentVoiceProfile } from '../types'
// src/utils/agents.ts


/**
 * The exact shape your form component expects.
 */
export type AgentFormValues = {
  id?: number
  name?: string
  email?: string | null // Agent's email address for inbound/outbound correspondence
  persona?: string
  instructions?: string
  system_prompt?: string // Alias for instructions
  model?: string
  provider?: string
  tools?: string[] // Changed from ToolKey[] to string[] for dynamic ecosystem tools
  confidence?: number
  memory_scope?: string
  enabled?: boolean
  is_platform_agent?: boolean
  ecosystem_id?: number
  settings?: Record<string, any> // Agent settings for UI customization
  voice_profile?: AgentVoiceProfile // Convenience alias for settings.voice_profile in forms
  focus_status?: string // Current focus status (max 100 chars)
  // Response format: controls structured output mode.
  //   "json"  — agent MUST return JSON; native schema enforcement when supported
  //   "text"  — agent always returns natural language
  //   "auto"  — check settings.use_structured_output (default)
  //   null    — same as "auto"
  response_format?: string | null
  jobAssignments?: AgentJobAssignmentUpsert[]
}

/**
 * Turn either an AgentRead (from the API) or a fresh AgentCreate
 * into a guaranteed AgentFormValues object.
 */
export function normalizeAgent(a: any): AgentFormValues {
  return {
    id: a.id,
    name: a.name,
    email: a.email,
    persona: a.persona,
    instructions: a.instructions,
    system_prompt: a.instructions || a.system_prompt, // Map instructions to system_prompt
    model: a.model,
    provider: a.provider,
    tools: (a.tools ?? []) as string[],
    confidence: a.confidence,
    memory_scope: a.memory_scope,
    enabled: a.enabled,
    is_platform_agent: a.is_platform_agent,
    ecosystem_id: a.ecosystem_id,
    settings: a.settings,
    focus_status: a.focus_status,
    response_format: a.response_format,
  }
}

/**
 * Agent slugs that should be excluded from direct chat invocation.
 * These agents run as background listeners or perform specialized tasks
 * that don't involve interactive conversation.
 */
export const NON_CHAT_AGENT_SLUGS = ['curator'] as const

/**
 * Check if an agent is eligible for direct chat invocation.
 * Filters out background/silent-mode agents like Curator.
 */
export function isChatInvokableAgent(agent: { slug?: string; enabled?: boolean } | null | undefined): boolean {
  if (!agent) return false
  if (!agent.enabled) return false
  if (agent.slug && NON_CHAT_AGENT_SLUGS.includes(agent.slug as any)) return false
  return true
}

/**
 * Filter a list of agents to only those eligible for chat invocation.
 */
export function filterChatInvokableAgents<T extends { slug?: string; enabled?: boolean }>(agents: T[]): T[] {
  return agents.filter(isChatInvokableAgent)
}
  