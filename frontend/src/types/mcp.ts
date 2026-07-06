
/**
 * MCP 2025-11-25 Type Definitions
 *
 * Types for the Model Context Protocol 2025-11-25 specification features:
 * - Streamable HTTP Transport (sessions)
 * - Tasks Primitive (async tool execution)
 * - Elicitation (server-driven input collection)
 * - Tool Annotations (behavior hints)
 * - Resource Subscriptions (real-time updates)
 * - Structured Content (typed responses)
 */

// =============================================================================
// Protocol Constants
// =============================================================================

export const MCP_PROTOCOL_VERSION = '2025-11-25'

// =============================================================================
// Session Management
// =============================================================================

export interface MCPSession {
  sessionId: string
  protocolVersion: string
  serverInfo: {
    name: string
    version: string
  }
  capabilities: MCPCapabilities
  createdAt: string
  expiresAt?: string
}

export interface MCPCapabilities {
  tools?: { listChanged?: boolean }
  resources?: { subscribe?: boolean; listChanged?: boolean }
  tasks?: { requests?: string[] }
  elicitation?: { form?: object; url?: object }
  sampling?: object
  roots?: { listChanged?: boolean }
  logging?: object
}

export interface MCPInitializeRequest {
  protocolVersion: string
  clientInfo: {
    name: string
    version: string
  }
  capabilities?: Partial<MCPCapabilities>
}

export interface MCPInitializeResponse {
  protocolVersion: string
  capabilities: MCPCapabilities
  serverInfo: {
    name: string
    version: string
  }
  sessionId?: string
}

// =============================================================================
// Tasks Primitive (Async Tool Execution)
// =============================================================================

export type MCPTaskState =
  | 'working'
  | 'input_required'
  | 'completed'
  | 'failed'
  | 'cancelled'

export interface MCPTaskOptions {
  ttl: number // seconds
}

export interface MCPTask {
  taskId: string
  status: MCPTaskState
  progress?: number // 0-1
  message?: string
  pollInterval?: number // milliseconds
  result?: MCPTaskResult
  error?: MCPTaskError
  createdAt: string
  updatedAt: string
  expiresAt: string
}

export interface MCPTaskResult {
  content: MCPContent[]
  structuredContent?: Record<string, unknown>
  isError: boolean
}

export interface MCPTaskError {
  code: number
  message: string
  data?: unknown
}

export interface MCPTaskProgress {
  taskId: string
  progress: number
  message?: string
  timestamp: string
}

export interface MCPTaskListResponse {
  tasks: MCPTask[]
  cursor?: string
  hasMore: boolean
}

// =============================================================================
// Tool Annotations
// =============================================================================

export type DurationEstimate = 'instant' | 'fast' | 'moderate' | 'slow' | 'long'

export interface ToolAnnotations {
  progress?: boolean
  confirmationRequired?: boolean
  estimatedDuration?: DurationEstimate
  readOnly?: boolean
  destructive?: boolean
  idempotent?: boolean
  cacheable?: boolean
  rateLimit?: {
    maxRequests: number
    windowSeconds: number
  }
  concurrencyLimit?: number
}

export interface MCPToolDefinition {
  name: string
  title?: string
  description?: string
  inputSchema: Record<string, unknown>
  outputSchema?: Record<string, unknown>
  icons?: string[]
  annotations?: ToolAnnotations
  _meta?: {
    ui?: {
      resourceUri?: string
    }
  }
}

// =============================================================================
// Elicitation (Server-Driven Input Collection)
// =============================================================================

export type ElicitationMode = 'form' | 'url'
export type ElicitationState = 'pending' | 'completed' | 'cancelled' | 'expired'

export interface ElicitationRequest {
  elicitationId: string
  mode: ElicitationMode
  state: ElicitationState
  title?: string
  description?: string
  // Form mode
  schema?: JSONSchema
  // URL mode
  url?: string
  // Optional task association
  taskId?: string
  createdAt: string
  expiresAt: string
  /**
   * Name of the MCP server that issued this elicitation. Used by the host
   * to route complete/cancel calls back to `/api/mcp/{serverName}/...`.
   * Optional for backward compatibility — when absent the host falls back
   * to the active MCPSession's serverInfo.
   */
  serverName?: string
}

export interface ElicitationResult {
  elicitationId: string
  state: 'completed' | 'cancelled'
  data?: Record<string, unknown>
}

// Restricted JSON Schema subset for form mode
export interface JSONSchema {
  type: 'object' | 'string' | 'number' | 'boolean' | 'array'
  title?: string
  description?: string
  properties?: Record<string, JSONSchemaProperty>
  required?: string[]
  additionalProperties?: boolean
}

export interface JSONSchemaProperty {
  type: 'string' | 'number' | 'integer' | 'boolean' | 'array'
  title?: string
  description?: string
  enum?: (string | number)[]
  format?: 'email' | 'uri' | 'date' | 'date-time' | 'password'
  minLength?: number
  maxLength?: number
  minimum?: number
  maximum?: number
  pattern?: string
  default?: unknown
  items?: JSONSchemaProperty
}

// =============================================================================
// Resource Subscriptions
// =============================================================================

export interface ResourceSubscription {
  uri: string
  sessionId: string
  pattern?: boolean
  createdAt: string
}

export interface ResourceNotification {
  uri: string
  changeType: 'created' | 'updated' | 'deleted'
  timestamp: string
  data?: unknown
}

// =============================================================================
// Content Types
// =============================================================================

export interface MCPContent {
  type: 'text' | 'image' | 'resource'
  text?: string
  data?: string // base64 for images
  mimeType?: string
  uri?: string
}

export interface MCPResource {
  uri: string
  name: string
  description?: string
  mimeType?: string
  size?: number
  annotations?: ResourceAnnotations
}

export interface ResourceAnnotations {
  audience?: ('user' | 'assistant')[]
  priority?: number
  lastModified?: string
}

// =============================================================================
// Tool Call Request/Response
// =============================================================================

export interface MCPToolCallRequest {
  name: string
  arguments: Record<string, unknown>
  task?: MCPTaskOptions
}

export interface MCPToolCallResponse {
  content: MCPContent[]
  structuredContent?: Record<string, unknown>
  isError: boolean
  task?: {
    taskId: string
    status: MCPTaskState
    pollInterval?: number
  }
}

// =============================================================================
// Sampling (Server-Initiated LLM Requests)
// =============================================================================

export interface SamplingMessage {
  role: 'user' | 'assistant'
  content: string | MCPContent[]
}

export interface ModelPreferences {
  costPriority?: number // 0-1
  speedPriority?: number // 0-1
  intelligencePriority?: number // 0-1
  hints?: string[]
}

export interface SamplingRequest {
  messages: SamplingMessage[]
  modelPreferences?: ModelPreferences
  systemPrompt?: string
  maxTokens?: number
  temperature?: number
  stopSequences?: string[]
}

export interface SamplingResult {
  role: 'assistant'
  content: string
  model?: string
  stopReason?: 'end_turn' | 'stop_sequence' | 'max_tokens'
}

// =============================================================================
// Roots (Filesystem Boundaries)
// =============================================================================

export interface MCPRoot {
  uri: string
  name: string
  description?: string
  readOnly?: boolean
}

// =============================================================================
// Curator Integration Types
// =============================================================================

/**
 * Extended artifact types for Curator-generated content.
 * Maps to the Curator agent's output format.
 */
export interface CuratorArtifact {
  artifact_id: string
  display_type: CuratorDisplayType
  title: string
  content: string
  relevance_score: number
  data: Record<string, unknown>
  source?: string
  timestamp?: string
  actions?: CuratorArtifactAction[]
}

export type CuratorDisplayType =
  | 'glossary_definition'
  | 'definition'
  | 'content_link'
  | 'reference'
  | 'keyword_match'
  | 'related_topic'
  | 'agent'
  | 'ecosystem'
  | 'conversation'
  | 'document_ref'
  | 'summary'
  | 'memory'
  | 'task'
  | 'workflow'
  | 'social_post'
  | 'analytics'
  | 'quick_action'
  | 'status_brief'
  | 'custom_field_form'

export interface CuratorArtifactAction {
  type: 'open_tab' | 'open_modal' | 'fill_panel' | 'navigate' | 'copy' | 'bookmark'
  label: string
  url?: string
  icon?: string
}

export interface CuratorAnalysisResponse {
  success: boolean
  artifacts: CuratorArtifact[]
  keywords_extracted: string[]
  analysis_time_ms?: number
}

// =============================================================================
// Type Guards
// =============================================================================

export function isMCPTaskTerminal(state: MCPTaskState): boolean {
  return ['completed', 'failed', 'cancelled'].includes(state)
}

export function isMCPTaskWorking(state: MCPTaskState): boolean {
  return state === 'working' || state === 'input_required'
}

export function hasTaskResponse(response: MCPToolCallResponse): boolean {
  return response.task !== undefined && response.task.taskId !== undefined
}

export function isElicitationPending(elicitation: ElicitationRequest): boolean {
  return elicitation.state === 'pending'
}

// =============================================================================
// Duration Estimate Helpers
// =============================================================================

export const DURATION_LABELS: Record<DurationEstimate, string> = {
  instant: 'Instant',
  fast: '< 5s',
  moderate: '~30s',
  slow: '~1-2 min',
  long: '> 2 min',
}

export const DURATION_COLORS: Record<DurationEstimate, string> = {
  instant: 'var(--game-success)',
  fast: 'var(--game-success)',
  moderate: 'var(--game-primary)',
  slow: 'var(--game-warning)',
  long: 'var(--game-error)',
}

export function getDurationLabel(estimate?: DurationEstimate): string {
  return estimate ? DURATION_LABELS[estimate] : ''
}

export function getDurationColor(estimate?: DurationEstimate): string {
  return estimate ? DURATION_COLORS[estimate] : 'var(--game-text-secondary)'
}
