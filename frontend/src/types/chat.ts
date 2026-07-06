
/**
 * Structured sender info from the backend. Present on conversation messages
 * when we have a stable actor identity (user row or agent row). Preferred over
 * the freeform `sender` string because the backend classifies system-origin
 * messages correctly here even when `role` is ambiguous.
 */
export interface MessageSenderInfo {
  type: 'user' | 'agent' | 'system'
  id?: number
  name?: string
  display_name?: string
  avatar_url?: string | null
  /** Persona label / blurb shown alongside the name in some views. */
  persona?: string
  /** Role within the conversation (e.g., 'moderator', 'expert'). */
  role?: string
}

export interface Message {
  /** Message row id (when sourced from API); used for keys and feedback eligibility */
  id?: number
  sender: string
  text: string
  timestamp?: Date
  content_type?: 'text' | 'voice' | 'image' | 'audio' | 'file_upload'
  metadata?: Record<string, any>
  /** Raw role from the API DTO: 'user' | 'assistant' | 'system' | etc. */
  role?: string
  /** Canonical sender identity (preferred over the `sender` string). */
  sender_info?: MessageSenderInfo
  /** API actor-type ('user' | 'agent' | 'system') when not yet resolved into sender_info. */
  sender_type?: 'user' | 'agent' | 'system'
  /** API actor id matching sender_type. */
  sender_id?: number
  reasoning?: string
  hasReasoning?: boolean
  // UI state flags for better feedback in chat
  isAudioPending?: boolean
  isAudioPlaying?: boolean
  toolUsage?: {
    tool: string
    status: 'starting' | 'running' | 'completed' | 'error'
    result?: string
    meta?: {
      tool_name?: string
      tool_input?: string
      tool_output?: string
      log?: string
    }
  }
  // Enhanced metadata for debugging and tool usage
  raw_response?: string  // Raw LLM response (superadmin only)
  tool_usage_details?: Array<{
    tool_name: string
    tool_input: string
    tool_output: string
    status: string
    meta: any
  }>  // Detailed tool usage info
  // Pay-gate cards surfaced inline with this message. Each entry is
  // the structured payload from a backend ``payment_gate`` SSE event.
  // In v1's placeholder_only mode these render purely informational
  // cards ("this action would have cost X based on Y"); in Phase 2
  // the same payload supports Continue/Cancel buttons that hit the
  // acknowledge / cancel REST endpoints.
  payment_gates?: Array<{
    type?: string  // always "payment_gate"
    request_id: string
    amount_cents: number
    currency_code: string
    description?: string | null
    basis?: string | null
    basis_detail?: string | null
    placeholder_only?: boolean
    status?: string
    tool_name?: string | null
    server_name?: string | null
    output_key?: string | null
    expires_at_iso?: string | null
    tags?: string[]
    tool_call_id?: string
    conversation_id?: number
  }>
  reasoning_details?: string  // Chain of thought reasoning
  has_tool_usage?: boolean  // Flag for tool usage
  debug_context?: {
    full_prompt?: string
    conversation_history?: any[]
    available_tools?: any[]
    user_input?: string
    // Cache-eligible stable memory slice (institutional + high-importance
    // about-entity facts). Query-independent. See memory launch Phase 3.
    memory_stable?: string
    // Turn-dynamic query-relevant memories retrieved for this user message.
    memory_context?: string
    input_timestamp?: string
  }
  // Per-message dollar cost (populated on read paths; agent turns only).
  cost_usd?: number | null
  cost_status?: 'known' | 'estimated' | 'unknown' | null
  // Structured output fields (Phase 2 - v0.10.1)
  response_type?: string  // "AgentResponse", "plain_text", etc.
  artifacts?: any[]  // Structured data artifacts (imported from artifacts.ts in components)
  display_hints?: Record<string, any>  // Frontend rendering preferences
  suggested_actions?: Array<{
    label: string
    action: string
    icon?: string
    type?: 'button' | 'chip' | 'link'
  }>  // User action suggestions
  needs_followup?: boolean  // Whether agent needs followup
}

export interface AuditResourceReference {
  type?: 'agent'
  id?: string | number
  slug?: string
  displayName?: string
  urlPath?: string
  profile_url?: string
}

export interface ConversationAuditStatus {
  enabled: boolean
  status?: 'active' | 'monitoring' | 'restricted' | 'disabled' | string
  mode?: string
  trigger_source?: string
  flag_count_total?: number
  last_flagged_at?: string | null
  last_flag_summary?: {
    tier?: string
    issue_types?: string[]
    severity?: string
    confidence?: number
  } | null
  restriction?: {
    active?: boolean
    reason?: string
    type?: string
    applied_at?: string
  } | null
  resource_refs?: {
    auditor?: AuditResourceReference
    guard?: AuditResourceReference
    ethicist?: AuditResourceReference
  }
  escalations?: Array<{
    agent_slug?: string
    task_id?: string | null
    reason?: string
    created_at?: string
  }>
  updated_at?: string
}

export interface AuditStatusEvent {
  type: 'audit_status'
  conversation_id: number
  audit: ConversationAuditStatus
  changed?: boolean
  reason?: string
  action_taken?: string
}

export interface ChatWindowProps {
  // Agent-based chat (primary use case)
  agentId?: number
  agentName?: string
  agentJobs?: string[]
  
  // Direct model testing (settings page)
  provider?: string
  model?: string
  onSendMessage?: (message: string) => Promise<any>
  
  // Common props
  title?: string
  interaction_type?: string
  streamingMode?: boolean
  conversationSlug?: string
  useConversations?: boolean
  
  // New: Chat mode to determine behavior
  chatMode?: 'agent' | 'direct' | 'auto'
  
  /**
   * Multi-agent conversation support.
   *
   * EXTENSION POINTS FOR MULTI-AGENT ROUTING:
   *
   * 1. conversationType - Determines the conversation structure:
   *    - 'user-agent': Standard 1:1 chat (default, fully implemented)
   *    - 'agent-agent': Two agents conversing (requires backend orchestration)
   *    - 'supervised-group': User supervises multiple agents (requires UI for agent selection)
   *    - 'network-group': Agents collaborate peer-to-peer (requires message routing)
   *    - 'mixed-group': Multiple users and agents (requires presence system)
   *
   * 2. orchestrationMode - How messages are routed:
   *    - 'supervised': User explicitly selects which agent responds
   *    - 'network': Agents self-organize based on capabilities
   *    - 'broadcast': Message sent to all participants
   *
   * 3. Implementation steps for multi-agent:
   *    a. Backend: Add routing logic in graph_executor.py
   *    b. Backend: Create multi-agent conversation endpoint
   *    c. Frontend: Add agent picker UI in ChatWindow
   *    d. Frontend: Handle multiple agent responses in MessageRenderer
   *    e. Frontend: Add participant presence indicators
   *
   * 4. Current status:
   *    - Types defined ✓
   *    - ConversationParticipants component exists ✓
   *    - Backend routing: NOT IMPLEMENTED
   *    - Frontend agent selection: NOT IMPLEMENTED
   */
  conversationType?: 'user-agent' | 'agent-agent' | 'supervised-group' | 'network-group' | 'mixed-group'

  /**
   * Participants in a multi-agent conversation.
   * Each participant has a type, ID, and display information.
   */
  participants?: Array<{
    type: 'user' | 'agent' | 'system'
    id: number
    name: string
    display_name?: string
    persona?: string
    /** Role in the conversation (e.g., 'moderator', 'expert', 'assistant') */
    role?: string
  }>

  /**
   * How messages are routed in multi-agent conversations.
   * See conversationType documentation for details.
   */
  orchestrationMode?: 'supervised' | 'network' | 'broadcast'
  
  // Debugging and ecosystem context
  ecosystemId?: number

  // Public chat mode (no auth required). When true, ChatWindow should use the public
  // conversation stream endpoint and avoid authenticated-only lookups.
  usePublicEndpoint?: boolean

  // Optional user display name override (useful for guest sessions)
  userDisplayName?: string

  /**
   * Optional callback to notify parent components when the active conversation slug changes.
   * Useful for embedding ChatWindow in alternate containers (e.g., moving an active /chat session into sidebar chat).
   */
  onConversationSlugChange?: (conversationSlug: string | null) => void
  
  // Callback to expose audio element for wireframe animation
  onAudioElementChange?: (element: HTMLAudioElement | null) => void
  
  // Force voice to be enabled (for wireframe mode)
  forceVoiceEnabled?: boolean

  // Surface hint for persistent voice session opening behavior.
  voiceSurface?: 'full-chat' | 'sidebar-chat' | 'inline-footer' | 'landing' | 'other'
  
  // Callback for podcast mode - notify when new message content arrives for contextual analysis
  onMessageForAnalysis?: (messageContent: string, sender: 'user' | 'agent') => void

  /**
   * When enabled, ChatWindow will aggregate persisted Curator context artifacts from
   * conversation messages and surface them as a context panel (full chat) or a
   * post-message panel (sidebar chat).
   */
  enableCuratorContext?: boolean

  /**
   * When true, ChatWindow will NOT auto-create conversations via `useConversationHandler`.
   * The parent container is responsible for setting `conversationId` (e.g. sidebar chat).
   */
  disableAutoConversationCreation?: boolean

  /**
   * Scroll behavior:
   * - 'internal' (default): ChatWindow owns the scroll container (messages list scrolls).
   * - 'page': ChatWindow renders naturally and relies on the parent/page scroll container.
   *   This is more robust across browsers and avoids "scroll locked" failure modes.
   */
  scrollMode?: 'internal' | 'page'

  /**
   * Override whether the user has superadmin privileges.
   * When true, debug info like raw responses and tool details will be shown.
   * Defaults to false for security (should be set based on actual user role).
   */
  isSuperadmin?: boolean

  /**
   * Extended configuration for future features.
   * Use this to add new options without breaking changes.
   */
  extendedConfig?: {
    /** Custom typing indicator style */
    typingIndicatorStyle?: 'dots' | 'text' | 'wave' | 'ellipsis'
    /** Maximum messages to display before virtualization kicks in */
    maxVisibleMessages?: number
    /** Enable experimental features */
    experimentalFeatures?: {
      /** Enable realtime voice mode (lower latency) */
      realtimeVoice?: boolean
      /** Enable multi-agent routing */
      multiAgentRouting?: boolean
    }
  }
} 