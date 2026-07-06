
/**
 * TypeScript types for Structured Output Artifacts
 * 
 * Maps to backend Pydantic models in modules/conversations/response_schemas.py
 * These types enable type-safe rendering of agent response artifacts in the frontend.
 */

// ============================================================================
// DISPLAY TYPE ENUMS
// ============================================================================

export type DisplayType =
  | 'table'
  | 'chart'
  | 'code'
  | 'card_list'
  | 'tool_output'
  | 'system_status'
  | 'video'
  | 'audio'
  | 'image'
  | 'document'
  | 'timeline'
  | 'metrics'
  | 'form'
  | 'map'
  // Live agent view — watchable viewport (browser/computer)
  | 'live_viewport'
  // Contextual artifact types for podcast mode
  | 'definition'
  | 'content_link'
  | 'reference'
  | 'keyword_match'
  | 'related_topic'
  | 'summary_update'
  // App entity artifact types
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
  // Custom field form (dynamic forms for contextual data capture)
  | 'custom_field_form'
  // Approval artifacts (human-in-the-loop)
  | 'approval_request'

export type ChartType = 'bar' | 'line' | 'pie' | 'scatter' | 'area' | 'radar'

// ============================================================================
// BASE ARTIFACT INTERFACE
// ============================================================================

export interface Artifact {
  artifact_id: string
  display_type: DisplayType
  title: string
  description?: string
  data: Record<string, any>
  metadata?: Record<string, any>
  priority?: number
}

// ============================================================================
// SPECIALIZED ARTIFACT TYPES
// ============================================================================

// Table Artifact
export interface TableArtifact extends Artifact {
  display_type: 'table'
  data: {
    headers: string[]
    rows: any[][]
    sortable?: boolean
    filterable?: boolean
    row_actions?: Array<{
      label: string
      action: string
      icon?: string
    }>
  }
}

// Chart Artifact
export interface ChartArtifact extends Artifact {
  display_type: 'chart'
  data: {
    chart_type: ChartType
    labels: string[]
    datasets: Array<{
      label: string
      data: number[]
      backgroundColor?: string | string[]
      borderColor?: string
      borderWidth?: number
      fill?: boolean
    }>
    options?: {
      responsive?: boolean
      maintainAspectRatio?: boolean
      plugins?: Record<string, any>
      scales?: Record<string, any>
    }
  }
}

// Code Artifact
export interface CodeArtifact extends Artifact {
  display_type: 'code'
  data: {
    code: string
    language: string
    filename?: string
    line_numbers?: boolean
    highlight_lines?: number[]
  }
}

// Card List Artifact
export interface CardListArtifact extends Artifact {
  display_type: 'card_list'
  data: {
    cards: Array<{
      title: string
      subtitle?: string
      content: string
      image?: string
      actions?: Array<{
        label: string
        action: string
        icon?: string
      }>
      metadata?: Record<string, any>
    }>
    layout?: 'grid' | 'list'
    columns?: number
  }
}

// Tool Output Artifact
export interface ToolOutputArtifact extends Artifact {
  display_type: 'tool_output'
  data: {
    tool_name: string
    result: any
    execution_time_ms?: number
    success: boolean
    error_message?: string
  }
}

// System Status Artifact
export interface SystemStatusArtifact extends Artifact {
  display_type: 'system_status'
  data: {
    metrics: Record<string, {
      status: 'healthy' | 'warning' | 'error' | 'unknown'
      value: string | number
      unit?: string
      threshold?: number
    }>
    timestamp?: string
    refresh_interval_sec?: number
  }
}

// Video Artifact
export interface VideoArtifact extends Artifact {
  display_type: 'video'
  data: {
    video_url: string
    thumbnail_url?: string
    video_id?: string
    status?: string
    duration_sec?: number
    resolution?: string
  }
}

// Audio Artifact
export interface AudioArtifact extends Artifact {
  display_type: 'audio'
  data: {
    audio_url: string
    waveform_data?: number[]
    duration_sec?: number
    transcript?: string
  }
}

// Image Artifact
export interface ImageArtifact extends Artifact {
  display_type: 'image'
  data: {
    image_url: string
    alt_text?: string
    caption?: string
    width?: number
    height?: number
  }
}

// Document Artifact
export interface DocumentArtifact extends Artifact {
  display_type: 'document'
  data: {
    document_url?: string
    document_text?: string
    format: 'pdf' | 'docx' | 'txt' | 'md'
    page_count?: number
    preview?: string
  }
}

// Timeline Artifact
export interface TimelineArtifact extends Artifact {
  display_type: 'timeline'
  data: {
    events: Array<{
      timestamp: string
      title: string
      description?: string
      type?: 'milestone' | 'event' | 'task'
      status?: 'completed' | 'in_progress' | 'pending'
    }>
    orientation?: 'vertical' | 'horizontal'
  }
}

// Metrics Artifact
export interface MetricsArtifact extends Artifact {
  display_type: 'metrics'
  data: {
    metrics: Array<{
      label: string
      value: number | string
      unit?: string
      change?: number
      change_type?: 'increase' | 'decrease' | 'neutral'
      target?: number
    }>
    layout?: 'cards' | 'compact' | 'detailed'
  }
}

// Form Artifact
export interface FormArtifact extends Artifact {
  display_type: 'form'
  data: {
    fields: Array<{
      id: string
      label: string
      type: 'text' | 'number' | 'email' | 'password' | 'textarea' | 'select' | 'checkbox' | 'radio'
      placeholder?: string
      options?: string[]
      required?: boolean
      default_value?: any
    }>
    submit_action: string
    submit_label?: string
  }
}

// Map Artifact
export interface MapArtifact extends Artifact {
  display_type: 'map'
  data: {
    center: {
      lat: number
      lng: number
    }
    zoom?: number
    markers?: Array<{
      lat: number
      lng: number
      label?: string
      popup?: string
    }>
    polygons?: Array<{
      coordinates: Array<{ lat: number; lng: number }>
      color?: string
      label?: string
    }>
  }
}

// Live Agent View Artifact - a watchable viewport (browser/computer) for an
// agent session. Frames arrive separately as `viewport_frame` stream events
// keyed by data.session_id (ingested into stores/viewportStore). See
// docs/architecture/LIVE_AGENT_VIEW_AND_PRODUCER.md.
export interface LiveViewportArtifact extends Artifact {
  display_type: 'live_viewport'
  data: {
    session_id: string
    source?: 'browser' | 'computer' | string
    width?: number
    height?: number
  }
}

// ============================================================================
// CONTEXTUAL ARTIFACT TYPES (Podcast Mode)
// ============================================================================

// Artifact interaction types - how users can interact with artifacts
export type ArtifactActionType = 'open_tab' | 'open_modal' | 'fill_panel' | 'navigate' | 'copy' | 'bookmark'

export interface ArtifactAction {
  type: ArtifactActionType
  label: string
  icon?: string
  url?: string
  primary?: boolean
}

// Access level for artifact visibility
export type ArtifactAccessLevel = 'public' | 'authenticated' | 'ecosystem' | 'private'

// Base interface for all contextual artifacts with enhanced interactivity
export interface BaseContextualArtifact extends Artifact {
  // Source entity info
  source_type?: 'agent' | 'ecosystem' | 'content' | 'conversation' | 'document' | 'summary' | 'memory' | 'task' | 'workflow' | 'external'
  source_id?: number | string
  source_url?: string
  
  // Access control
  access_level?: ArtifactAccessLevel
  
  // Interactivity
  actions?: ArtifactAction[]
  expandable?: boolean
  
  // Styling hints
  accent_color?: string
  icon?: string
  
  // Relevance
  relevance_score?: number
  timestamp?: string
}

// Definition Artifact - Term definitions with source
export interface DefinitionArtifact extends BaseContextualArtifact {
  display_type: 'definition'
  data: {
    term: string
    definition: string
    source?: string
    source_url?: string
    pronunciation?: string
    etymology?: string
    examples?: string[]
  }
}

// Content Link Artifact - Links to ecosystem content
export interface ContentLinkArtifact extends BaseContextualArtifact {
  display_type: 'content_link'
  data: {
    content_id?: number
    content_title: string
    content_preview: string
    content_type?: 'document' | 'article' | 'video' | 'audio' | 'image' | 'file'
    url: string
    category?: string
    thumbnail_url?: string
    file_size?: string
    updated_at?: string
  }
}

// Reference Artifact - Academic or technical references
export interface ReferenceArtifact extends BaseContextualArtifact {
  display_type: 'reference'
  data: {
    citation: string
    source_title: string
    source_url?: string
    author?: string
    date?: string
    publication?: string
    doi?: string
  }
}

// Keyword Match Artifact - Semantic matches from vector search
export interface KeywordMatchArtifact extends BaseContextualArtifact {
  display_type: 'keyword_match'
  data: {
    matched_keywords: string[]
    content_preview: string
    document_title: string
    document_id?: number
    chunk_id?: number
    similarity_score: number
  }
}

// Related Topic Artifact - Suggested related topics
export interface RelatedTopicArtifact extends BaseContextualArtifact {
  display_type: 'related_topic'
  data: {
    topic: string
    description: string
    explore_url?: string
    related_terms?: string[]
  }
}

// ============================================================================
// APP ENTITY ARTIFACTS (New entity types for podcast mode)
// ============================================================================

// Agent Artifact - Reference to an agent
export interface AgentArtifact extends BaseContextualArtifact {
  display_type: 'agent'
  data: {
    agent_id: number
    agent_name: string
    agent_slug: string
    persona?: string
    avatar_url?: string
    capabilities?: string[]
    ecosystem_name?: string
    is_platform_agent?: boolean
    is_available?: boolean
  }
}

// Ecosystem Artifact - Reference to an ecosystem
export interface EcosystemArtifact extends BaseContextualArtifact {
  display_type: 'ecosystem'
  data: {
    ecosystem_id: number
    ecosystem_name: string
    ecosystem_slug: string
    description?: string
    logo_url?: string
    member_count?: number
    agent_count?: number
    is_public?: boolean
  }
}

// Conversation Artifact - Reference to a conversation
export interface ConversationArtifact extends BaseContextualArtifact {
  display_type: 'conversation'
  data: {
    conversation_id: number
    title?: string
    agent_name: string
    agent_avatar_url?: string
    message_count: number
    last_message_preview?: string
    created_at: string
    status: 'active' | 'archived'
  }
}

// Document Artifact - Enhanced document reference
export interface DocumentContextArtifact extends BaseContextualArtifact {
  display_type: 'document_ref'
  data: {
    document_id: number
    title: string
    content_preview: string
    document_type: string
    file_size?: string
    page_count?: number
    thumbnail_url?: string
    download_url?: string
    vectorized?: boolean
    chunk_count?: number
  }
}

// Summary Artifact - Reference to a summary
export interface SummaryArtifact extends BaseContextualArtifact {
  display_type: 'summary'
  data: {
    summary_id: number
    title: string
    summary_text: string
    subject_type: string
    subject_id?: number
    tags?: string[]
    quality_score?: number
    created_at: string
  }
}

// Memory Artifact - Agent memory reference
export interface MemoryArtifact extends BaseContextualArtifact {
  display_type: 'memory'
  data: {
    memory_id: number
    memory_content: string
    memory_category: string
    agent_name: string
    importance?: number
    created_at: string
  }
}

// Task Artifact - Task reference
export interface TaskArtifact extends BaseContextualArtifact {
  display_type: 'task'
  data: {
    task_id: string
    title: string
    description?: string
    status: 'pending' | 'in_progress' | 'completed' | 'failed' | 'cancelled'
    priority: 'low' | 'medium' | 'high' | 'critical'
    agent_name?: string
    due_date?: string
    progress?: number
  }
}

// Workflow Artifact - Workflow reference
export interface WorkflowArtifact extends BaseContextualArtifact {
  display_type: 'workflow'
  data: {
    workflow_id: number
    name: string
    description?: string
    node_count: number
    status: 'active' | 'draft' | 'archived'
    execution_count?: number
    last_run?: string
  }
}

// Social Post Artifact - Social room post reference
export interface SocialPostArtifact extends BaseContextualArtifact {
  display_type: 'social_post'
  data: {
    post_id: number
    content: string
    author_name: string
    author_avatar_url?: string
    room_name: string
    reaction_count: number
    comment_count: number
    created_at: string
  }
}

// Analytics Artifact - Analytics/metrics snapshot
export interface AnalyticsArtifact extends BaseContextualArtifact {
  display_type: 'analytics'
  data: {
    metric_name: string
    current_value: number | string
    previous_value?: number | string
    change_percent?: number
    trend: 'up' | 'down' | 'stable'
    timeframe?: string
    chart_data?: { label: string; value: number }[]
  }
}

// Quick Action Artifact - Suggested action
export interface QuickActionArtifact extends BaseContextualArtifact {
  display_type: 'quick_action'
  data: {
    action_label: string
    action_description: string
    action_type: 'navigate' | 'execute' | 'create' | 'search'
    action_url?: string
    action_params?: Record<string, unknown>
    icon?: string
    confirmation_required?: boolean
  }
}

// Status Brief Artifact - Reusable operational summary for status/dashboard/Curator
export interface StatusBriefArtifact extends BaseContextualArtifact {
  display_type: 'status_brief'
  data: {
    scope: 'platform' | 'ecosystem'
    scope_label: string
    status: 'ok' | 'warn' | 'fail'
    summary: string
    generated_at?: string
    cache_ttl_seconds?: number
    capability_hints?: string[]
    key_metrics?: Array<{
      label: string
      value: number | string
      tone?: 'default' | 'success' | 'warning' | 'error'
    }>
    highlights?: string[]
    notices?: Array<{
      id?: number
      severity: 'info' | 'warning' | 'error' | 'critical'
      title: string
      message?: string
    }>
    actions?: Array<{
      label: string
      url: string
      variant?: 'primary' | 'secondary' | 'text'
    }>
    awareness_label?: string
  }
}

// Custom Field Form Artifact - Interactive form for contextual data capture
export interface CustomFieldFormArtifact extends BaseContextualArtifact {
  display_type: 'custom_field_form'
  data: {
    entity_type: string
    entity_id?: number
    title?: string
    context_message?: string
    fields: Array<{
      name: string
      label: string
      field_type: 'text' | 'textarea' | 'number' | 'select' | 'multi_select' | 'boolean' | 'date' | 'datetime'
      description?: string
      required?: boolean
      default_value?: unknown
      options?: Array<{ value: string; label: string; color?: string }>
      validation?: {
        min?: number
        max?: number
        pattern?: string
        min_length?: number
        max_length?: number
      }
    }>
    current_values?: Record<string, unknown>
    suggested_values?: Record<string, unknown>
    _ui_component?: string
  }
}

// Approval Request Artifact - Human-in-the-loop approval
export interface ApprovalRequestArtifact extends BaseContextualArtifact {
  display_type: 'approval_request'
  data: {
    // Approval identity
    approval_id: number | string
    thread_id?: string
    conversation_id?: number

    // Content
    action_description: string
    context_summary?: string
    requested_by_agent?: string
    requested_by_agent_id?: number

    // Urgency
    urgency: 'low' | 'normal' | 'high' | 'critical'
    expires_at?: string

    // Status
    status: 'pending' | 'approved' | 'rejected' | 'expired'
    decided_by?: string
    decided_at?: string
    decision_reason?: string

    // Actions
    actions: Array<{
      label: string
      action: 'approve' | 'deny' | 'view_details'
      style?: 'primary' | 'danger' | 'secondary'
    }>
  }
}

// Contextual Artifact - Union type for all contextual artifacts
export type ContextualArtifact =
  | DefinitionArtifact
  | ContentLinkArtifact
  | ReferenceArtifact
  | KeywordMatchArtifact
  | RelatedTopicArtifact
  // App entity artifacts
  | AgentArtifact
  | EcosystemArtifact
  | ConversationArtifact
  | DocumentContextArtifact
  | SummaryArtifact
  | MemoryArtifact
  | TaskArtifact
  | WorkflowArtifact
  | SocialPostArtifact
  | AnalyticsArtifact
  | QuickActionArtifact
  | StatusBriefArtifact
  // Custom field forms
  | CustomFieldFormArtifact
  // Human-in-the-loop
  | ApprovalRequestArtifact

// Contextual Artifacts Response from API
export interface ContextualArtifactsResponse {
  success: boolean
  artifacts: ContextualArtifact[]
  keywords_extracted: string[]
  message?: string
}

// Contextual artifact display types
export const CONTEXTUAL_DISPLAY_TYPES = [
  'definition',
  'glossary_definition',
  'content_link',
  'reference',
  'keyword_match',
  'related_topic',
  'agent',
  'ecosystem',
  'conversation',
  'document_ref',
  'summary',
  'memory',
  'task',
  'workflow',
  'social_post',
  'analytics',
  'quick_action',
  'status_brief',
  'custom_field_form',
  'approval_request'
] as const

export type ContextualDisplayType = typeof CONTEXTUAL_DISPLAY_TYPES[number]

// ============================================================================
// AGENT RESPONSE TYPE
// ============================================================================

export interface AgentResponse {
  message: string
  artifacts: Artifact[]
  tools_used: string[]
  confidence?: number
  needs_followup?: boolean
  suggested_actions?: Array<{
    label: string
    action: string
    icon?: string
    type?: 'button' | 'chip' | 'link'
  }>
  metadata?: Record<string, any>
}

// ============================================================================
// TYPE GUARDS
// ============================================================================

export function isTableArtifact(artifact: Artifact): artifact is TableArtifact {
  return artifact.display_type === 'table'
}

export function isChartArtifact(artifact: Artifact): artifact is ChartArtifact {
  return artifact.display_type === 'chart'
}

export function isCodeArtifact(artifact: Artifact): artifact is CodeArtifact {
  return artifact.display_type === 'code'
}

export function isCardListArtifact(artifact: Artifact): artifact is CardListArtifact {
  return artifact.display_type === 'card_list'
}

export function isToolOutputArtifact(artifact: Artifact): artifact is ToolOutputArtifact {
  return artifact.display_type === 'tool_output'
}

export function isSystemStatusArtifact(artifact: Artifact): artifact is SystemStatusArtifact {
  return artifact.display_type === 'system_status'
}

export function isVideoArtifact(artifact: Artifact): artifact is VideoArtifact {
  return artifact.display_type === 'video'
}

export function isAudioArtifact(artifact: Artifact): artifact is AudioArtifact {
  return artifact.display_type === 'audio'
}

export function isImageArtifact(artifact: Artifact): artifact is ImageArtifact {
  return artifact.display_type === 'image'
}

export function isDocumentArtifact(artifact: Artifact): artifact is DocumentArtifact {
  return artifact.display_type === 'document'
}

export function isTimelineArtifact(artifact: Artifact): artifact is TimelineArtifact {
  return artifact.display_type === 'timeline'
}

export function isMetricsArtifact(artifact: Artifact): artifact is MetricsArtifact {
  return artifact.display_type === 'metrics'
}

export function isFormArtifact(artifact: Artifact): artifact is FormArtifact {
  return artifact.display_type === 'form'
}

export function isMapArtifact(artifact: Artifact): artifact is MapArtifact {
  return artifact.display_type === 'map'
}

export function isLiveViewportArtifact(artifact: Artifact): artifact is LiveViewportArtifact {
  return artifact.display_type === 'live_viewport'
}

// Contextual artifact type guards
export function isDefinitionArtifact(artifact: Artifact): artifact is DefinitionArtifact {
  return artifact.display_type === 'definition'
}

export function isContentLinkArtifact(artifact: Artifact): artifact is ContentLinkArtifact {
  return artifact.display_type === 'content_link'
}

export function isReferenceArtifact(artifact: Artifact): artifact is ReferenceArtifact {
  return artifact.display_type === 'reference'
}

export function isKeywordMatchArtifact(artifact: Artifact): artifact is KeywordMatchArtifact {
  return artifact.display_type === 'keyword_match'
}

export function isRelatedTopicArtifact(artifact: Artifact): artifact is RelatedTopicArtifact {
  return artifact.display_type === 'related_topic'
}

// App entity artifact type guards
export function isAgentArtifact(artifact: Artifact): artifact is AgentArtifact {
  return artifact.display_type === 'agent'
}

export function isEcosystemArtifact(artifact: Artifact): artifact is EcosystemArtifact {
  return artifact.display_type === 'ecosystem'
}

export function isConversationArtifact(artifact: Artifact): artifact is ConversationArtifact {
  return artifact.display_type === 'conversation'
}

export function isDocumentContextArtifact(artifact: Artifact): artifact is DocumentContextArtifact {
  return artifact.display_type === 'document_ref'
}

export function isSummaryArtifact(artifact: Artifact): artifact is SummaryArtifact {
  return artifact.display_type === 'summary'
}

export function isMemoryArtifact(artifact: Artifact): artifact is MemoryArtifact {
  return artifact.display_type === 'memory'
}

export function isTaskArtifact(artifact: Artifact): artifact is TaskArtifact {
  return artifact.display_type === 'task'
}

export function isWorkflowArtifact(artifact: Artifact): artifact is WorkflowArtifact {
  return artifact.display_type === 'workflow'
}

export function isSocialPostArtifact(artifact: Artifact): artifact is SocialPostArtifact {
  return artifact.display_type === 'social_post'
}

export function isAnalyticsArtifact(artifact: Artifact): artifact is AnalyticsArtifact {
  return artifact.display_type === 'analytics'
}

export function isQuickActionArtifact(artifact: Artifact): artifact is QuickActionArtifact {
  return artifact.display_type === 'quick_action'
}

export function isStatusBriefArtifact(artifact: Artifact): artifact is StatusBriefArtifact {
  return artifact.display_type === 'status_brief'
}

export function isCustomFieldFormArtifact(artifact: Artifact): artifact is CustomFieldFormArtifact {
  return artifact.display_type === 'custom_field_form'
}

export function isApprovalRequestArtifact(artifact: Artifact): artifact is ApprovalRequestArtifact {
  return artifact.display_type === 'approval_request'
}

export function isContextualArtifact(artifact: Artifact): artifact is ContextualArtifact {
  return CONTEXTUAL_DISPLAY_TYPES.includes(artifact.display_type as ContextualDisplayType)
}


