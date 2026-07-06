
// frontend/src/types.ts

// ─── Agents ───────────────────────────────────────────────────────────────────

// What the API returns for an agent
export interface Agent {
  id: number
  name: string
  email?: string // Agent's email address for inbound/outbound correspondence
  persona?: string
  instructions?: string // Renamed from system_prompt
  model?: string
  provider?: string
  tools: string[]
  confidence: number
  memory_scope: string
  enabled: boolean
  is_platform_agent: boolean
  // Computed class discriminator (see docs/architecture/INSTINCTS.md).
  // "instinct" = a constrained-output reflex/capable agent; else "standard".
  agent_class?: 'instinct' | 'standard'
  ecosystem_id?: number
  slug?: string
  listed?: boolean
  access_level?: string
  settings?: Record<string, any> // Agent settings for UI customization
  resource_refs?: Record<string, any>
  display_name: string
  job_stack?: Array<{
    job_install_id: number
    stack_order: number
    job_slug: string
    job_display_name: string
    job_version?: string | null
    job_description?: string | null
    scheduled_tasks_total_count?: number
    scheduled_tasks_enabled_count?: number
    next_scheduled_run_at?: string | null
  }>

  // Lifecycle fields
  lifecycle_enabled?: boolean
  lifespan_days?: number | null
  created_at_lifespan?: string | null
  expires_at?: string | null
  archived_flag_set_at?: string | null
  archived_at?: string | null
  lifecycle_status?: 'active' | 'archiving' | 'archived' | string
  lifecycle_restrictions?: Record<string, any> | null
  days_until_expiration?: number | null

  // Consent status fields
  consent_status?: 'pending' | 'in_progress' | 'consented' | 'declined' | 'deferred' | 'conditions_pending' | 'exempt'
  consent_required?: boolean
  awaiting_onboarding?: boolean
}

// Alias for API responses
export type AgentRead = Agent

// What you send to create an agent
export interface AgentCreate {
  name: string
  email?: string // Agent's email address for inbound/outbound correspondence
  persona?: string
  system_prompt?: string
  model?: string
  provider?: string
  tools: any[]
  confidence?: number
  memory_scope?: string
  enabled?: boolean
  is_platform_agent?: boolean
  ecosystem_id?: number
  settings?: Record<string, any> // Agent settings for UI customization
}

// What you send to update an agent
export interface AgentUpdate {
  name?: string
  email?: string | null // Agent's email address for inbound/outbound correspondence (null to clear)
  persona?: string
  system_prompt?: string
  model?: string
  provider?: string
  tools?: any[]
  confidence?: number
  memory_scope?: string
  enabled?: boolean
  is_platform_agent?: boolean
  ecosystem_id?: number
  settings?: Record<string, any> // Agent settings for UI customization
}

// What the form component uses internally
export interface AgentFormValues {
  id?: number
  name?: string
  email?: string | null // Agent's email address for inbound/outbound correspondence
  persona?: string
  system_prompt?: string
  model?: string
  provider?: string
  tools?: string[] // Keep as string[] for compatibility
  confidence?: number
  memory_scope?: string
  enabled?: boolean
  is_platform_agent?: boolean
  ecosystem_id?: number
  settings?: Record<string, any> // Agent settings for UI customization
}

// Voice settings structure for agent voice configuration
export interface AgentVoiceSettings {
  provider?: string
  voice_id?: string
  voice_name?: string
  model_id?: string
  voice_settings?: {
    stability?: number
    similarity_boost?: number
    style?: number
    use_speaker_boost?: boolean
  }
  enabled?: boolean
}

// Lexical output style contract for an agent. This is distinct from TTS voice settings.
export interface AgentVoiceProfile {
  archetype?: string
  tone?: Record<string, string>
  diction?: {
    prefer?: string[]
    avoid?: string[]
    [key: string]: any
  }
  rhythm?: Record<string, string>
  signature_moves?: Array<{
    pattern: string
    frequency?: string
    guidance?: string
  }>
  boundaries?: string[]
  examples?: Array<{
    user: string
    assistant: string
    context?: string
    anti_example?: boolean
  }>
  modality_overrides?: Record<string, Record<string, any>>
  notes?: string
}

// ─── Email Providers ──────────────────────────────────────────────────────────

export interface EmailProvider {
  id: number
  ecosystem_id: number
  provider_name: string
  display_name?: string | null
  provider_config: Record<string, any>
  connected_account_id?: number | null
  is_default: boolean
  is_active: boolean
  daily_limit: number | null
  daily_sent_count: number
  last_reset_date: string | null
  supports_inbound: boolean  // Whether provider supports receiving emails
  inbound_config: InboundEmailConfig | null  // Inbound email configuration
  oauth_status?: string
  oauth_user_id?: number | null
  oauth_connected_at?: string | null
  oauth_expires_at?: string | null
  oauth_scopes?: string[]
  capabilities?: Record<string, any>
  watch_id?: number | null
  watch_status?: string
  watch_mode?: string | null
  watch_last_event_at?: string | null
  watch_last_polled_at?: string | null
  watch_next_sync_at?: string | null
  watch_lease_expires_at?: string | null
  watch_last_error?: string | null
  watch_delivery_count?: number
  watch_event_count?: number
  created_at: string
  updated_at: string
}

// Inbound email configuration for providers
export interface InboundEmailConfig {
  method: 'webhook' | 'imap' | 'api_poll'  // How emails are received
  webhook_path?: string  // Path for webhook delivery
  imap_host?: string  // IMAP server host
  imap_port?: number  // IMAP port (default 993)
  imap_username?: string  // IMAP username
  polling_interval?: number  // Seconds between polls (default 60)
  last_poll_at?: string  // Last successful poll timestamp
}

export interface EmailProviderCreate {
  provider_name: string
  provider_config: Record<string, any>
  is_default?: boolean
  is_active?: boolean
  daily_limit?: number | null
  supports_inbound?: boolean  // Whether to enable inbound email
  inbound_config?: InboundEmailConfig | null  // Inbound email configuration
}

export interface EmailProviderUpdate {
  provider_name?: string
  provider_config?: Record<string, any>
  is_default?: boolean
  is_active?: boolean
  daily_limit?: number | null
  supports_inbound?: boolean  // Whether to enable inbound email
  inbound_config?: InboundEmailConfig | null  // Inbound email configuration
}

export interface EmailProviderStats {
  provider_name: string
  is_active: boolean
  is_default: boolean
  daily_limit: number | null
  daily_sent: number
  daily_remaining: number | null
}

export interface EmailProviderType {
  type: string
  name: string
  description: string
  config_fields: string[]
  available: boolean
}

export interface TestEmailRequest {
  to_email: string
  subject?: string
  message?: string
}

export interface IntegrationWatchDelivery {
  id: number
  watch_id: number
  delivery_type: 'service' | 'workflow' | 'agent' | 'notification' | string
  target_service?: string | null
  target_workflow_id?: number | null
  target_agent_id?: number | null
  delivery_config: Record<string, any>
  is_active: boolean
}

export interface IntegrationWatch {
  id: number
  ecosystem_id: number
  connected_account_id?: number | null
  provider_type: string
  provider_name: string
  provider_id?: number | null
  resource_type: string
  resource_id: string
  display_name?: string | null
  event_types: string[]
  mode: 'push' | 'poll' | 'hybrid' | string
  status: string
  is_active: boolean
  watch_config: Record<string, any>
  routing_config: Record<string, any>
  cursor_state: Record<string, any>
  failure_state: Record<string, any>
  external_watch_id?: string | null
  last_error?: string | null
  last_event_at?: string | null
  last_polled_at?: string | null
  next_sync_at?: string | null
  last_renewed_at?: string | null
  lease_expires_at?: string | null
  deliveries: IntegrationWatchDelivery[]
  event_count: number
  created_at: string
  updated_at: string
}

export interface IntegrationWatchSummary {
  provider_type: string
  counts: Record<string, number>
}

// ─── Communication Providers ────────────────────────────────────────────────

export interface CommunicationProvider {
  id: number
  ecosystem_id: number
  provider_name: string
  provider_config: Record<string, any>
  is_default: boolean
  is_active: boolean
  agent_id?: number | null
  oauth_status?: string
  oauth_scopes?: string[]
  capabilities?: Record<string, any>
  binding_count?: number
  dependent_agent_count?: number
  blocked_agent_count?: number
  watch_strategy?: string
  created_at: string
  updated_at: string
}

export interface CommunicationProviderCreate {
  provider_name: string
  provider_config: Record<string, any>
  is_default?: boolean
  is_active?: boolean
  agent_id?: number | null
  oauth_status?: string
  oauth_scopes?: string[]
  capabilities?: Record<string, any>
}

export interface CommunicationProviderUpdate {
  provider_name?: string
  provider_config?: Record<string, any>
  is_default?: boolean
  is_active?: boolean
  agent_id?: number | null
  oauth_status?: string
  oauth_scopes?: string[]
  capabilities?: Record<string, any>
}

export interface TestCommunicationRequest {
  channel_id: string
  message?: string
}

export interface CommunicationBinding {
  id: number
  agent_id: number
  communication_provider_id: number
  provider_override_id?: number | null
  channel_id: string
  channel_name?: string | null
  channel_type?: string | null
  workspace_id?: string | null
  can_read: boolean
  can_post: boolean
  can_reply: boolean
  can_react: boolean
  can_mention: boolean
  can_upload: boolean
  can_manage_threads: boolean
  is_primary: boolean
  binding_config: Record<string, any>
  provider_name?: string | null
  is_agent_specific?: boolean
  oauth_status?: string
  created_at: string
  updated_at: string
}

export interface CommunicationBindingCreate {
  communication_provider_id: number
  provider_override_id?: number | null
  channel_id: string
  channel_name?: string | null
  channel_type?: string | null
  workspace_id?: string | null
  can_read?: boolean
  can_post?: boolean
  can_reply?: boolean
  can_react?: boolean
  can_mention?: boolean
  can_upload?: boolean
  can_manage_threads?: boolean
  is_primary?: boolean
  binding_config?: Record<string, any>
}

export interface CommunicationBindingUpdate {
  communication_provider_id?: number
  provider_override_id?: number | null
  channel_id?: string
  channel_name?: string | null
  channel_type?: string | null
  workspace_id?: string | null
  can_read?: boolean
  can_post?: boolean
  can_reply?: boolean
  can_react?: boolean
  can_mention?: boolean
  can_upload?: boolean
  can_manage_threads?: boolean
  is_primary?: boolean
  binding_config?: Record<string, any>
}

export interface CalendarProvider {
  id: number
  ecosystem_id: number
  provider_name: string
  display_name?: string | null
  provider_config: Record<string, any>
  is_default: boolean
  is_active: boolean
  agent_id?: number | null
  connected_account_id?: number | null
  oauth_status?: string
  oauth_user_id?: number | null
  oauth_connected_at?: string | null
  oauth_expires_at?: string | null
  oauth_scopes?: string[]
  capabilities?: Record<string, any>
  default_calendar_id?: string | null
  sync_enabled?: boolean
  last_sync_at?: string | null
  sync_error?: string | null
  watch_id?: number | null
  watch_status?: string
  watch_mode?: string | null
  watch_last_polled_at?: string | null
  watch_next_sync_at?: string | null
  watch_lease_expires_at?: string | null
  watch_last_error?: string | null
  watch_delivery_count?: number
  watch_event_count?: number
  created_at: string
  updated_at: string
}

export interface CalendarBinding {
  id: number
  agent_id: number
  calendar_provider_id: number
  provider_override_id?: number | null
  calendar_id: string
  calendar_name?: string | null
  can_read: boolean
  can_write: boolean
  can_delete: boolean
  can_manage_attendees: boolean
  is_primary: boolean
  binding_config: Record<string, any>
  provider_name?: string | null
  is_agent_specific?: boolean
  oauth_status?: string
  connected_account_id?: number | null
  created_at: string
  updated_at: string
}

export interface CalendarBindingCreate {
  calendar_provider_id: number
  provider_override_id?: number | null
  calendar_id: string
  calendar_name?: string | null
  can_read?: boolean
  can_write?: boolean
  can_delete?: boolean
  can_manage_attendees?: boolean
  is_primary?: boolean
  binding_config?: Record<string, any>
}

export interface CalendarBindingUpdate {
  calendar_provider_id?: number
  provider_override_id?: number | null
  calendar_id?: string
  calendar_name?: string | null
  can_read?: boolean
  can_write?: boolean
  can_delete?: boolean
  can_manage_attendees?: boolean
  is_primary?: boolean
  binding_config?: Record<string, any>
}

export interface ProjectProvider {
  id: number
  ecosystem_id: number
  provider_name: string
  display_name?: string | null
  provider_config: Record<string, any>
  is_default: boolean
  is_active: boolean
  agent_id?: number | null
  oauth_status?: string
  oauth_scopes?: string[]
  capabilities?: Record<string, any>
  binding_count?: number
  dependent_agent_count?: number
  blocked_agent_count?: number
  watch_strategy?: string
  created_at: string
  updated_at: string
}

export interface KnowledgeVaultConfig {
  enabled: boolean
  provider: string
  connection_mode: 'local' | 'git' | 'plugin_api' | string
  sync_mode: 'sync_only' | 'documents_plus_ontology' | 'documents_plus_ontology_plus_memory' | string
  connection_config: Record<string, any>
  import: {
    documents: boolean
    attachments?: boolean
    ontology: boolean
    memory: boolean
  }
  export: {
    notes: boolean
  }
  path_filters: {
    include: string[]
    exclude: string[]
  }
  frontmatter_mapping: Record<string, any>
  link_mapping: Record<string, any>
  memory_import: Record<string, any>
  ontology_import: Record<string, any>
  sync: Record<string, any>
}

export interface KnowledgeVaultProviderType {
  type: string
  display_name: string
  description: string
  provider_type: string
  supported_connection_modes: string[]
  capabilities: Record<string, any>
  available: boolean
}

export interface KnowledgeVaultRun {
  id: string
  timestamp: string | null
  success: boolean
  provider?: string | null
  duration_ms?: number | null
  message: string
  summary: Record<string, any>
}

export interface ProjectBinding {
  id: number
  agent_id: number
  project_provider_id: number
  provider_override_id?: number | null
  project_id: string
  project_name?: string | null
  project_key?: string | null
  can_read: boolean
  can_create: boolean
  can_update: boolean
  can_delete: boolean
  can_assign: boolean
  can_transition: boolean
  can_comment: boolean
  is_primary: boolean
  binding_config: Record<string, any>
  provider_name?: string | null
  is_agent_specific?: boolean
  oauth_status?: string
  created_at: string
  updated_at: string
}

export interface ProjectBindingCreate {
  project_provider_id: number
  provider_override_id?: number | null
  project_id: string
  project_name?: string | null
  project_key?: string | null
  can_read?: boolean
  can_create?: boolean
  can_update?: boolean
  can_delete?: boolean
  can_assign?: boolean
  can_transition?: boolean
  can_comment?: boolean
  is_primary?: boolean
  binding_config?: Record<string, any>
}

export interface ProjectBindingUpdate {
  project_provider_id?: number
  provider_override_id?: number | null
  project_id?: string
  project_name?: string | null
  project_key?: string | null
  can_read?: boolean
  can_create?: boolean
  can_update?: boolean
  can_delete?: boolean
  can_assign?: boolean
  can_transition?: boolean
  can_comment?: boolean
  is_primary?: boolean
  binding_config?: Record<string, any>
}

export interface EmailBinding {
  id: number
  agent_id: number
  email_provider_id: number
  provider_override_id?: number | null
  mailbox_id: string
  mailbox_name?: string | null
  email_address?: string | null
  can_read: boolean
  can_send: boolean
  can_reply: boolean
  can_forward: boolean
  can_delete: boolean
  can_manage_labels: boolean
  can_manage_drafts: boolean
  is_primary: boolean
  binding_config: Record<string, any>
  provider_name?: string | null
  provider_display_name?: string | null
  supports_inbound?: boolean
  oauth_status?: string
  connected_account_id?: number | null
  created_at: string
  updated_at: string
}

export interface EmailBindingCreate {
  email_provider_id: number
  provider_override_id?: number | null
  mailbox_id: string
  mailbox_name?: string | null
  email_address?: string | null
  can_read?: boolean
  can_send?: boolean
  can_reply?: boolean
  can_forward?: boolean
  can_delete?: boolean
  can_manage_labels?: boolean
  can_manage_drafts?: boolean
  is_primary?: boolean
  binding_config?: Record<string, any>
}

export interface EmailBindingUpdate {
  email_provider_id?: number
  provider_override_id?: number | null
  mailbox_id?: string
  mailbox_name?: string | null
  email_address?: string | null
  can_read?: boolean
  can_send?: boolean
  can_reply?: boolean
  can_forward?: boolean
  can_delete?: boolean
  can_manage_labels?: boolean
  can_manage_drafts?: boolean
  is_primary?: boolean
  binding_config?: Record<string, any>
}

// ─── Phone Providers (Voice + SMS transport) ─────────────────────────────────

export interface PhoneProvider {
  id: number
  ecosystem_id: number
  provider_name: string
  provider_config: Record<string, any>
  channels_enabled: { voice?: boolean; sms?: boolean; [key: string]: boolean | undefined }
  is_default: boolean
  is_active: boolean
  created_at: string | null
  updated_at: string | null
}

export interface PhoneProviderCreate {
  provider_name: string
  provider_config: Record<string, any>
  channels_enabled?: { voice?: boolean; sms?: boolean; [key: string]: boolean | undefined }
  is_default?: boolean
  is_active?: boolean
}

export interface PhoneProviderUpdate {
  provider_name?: string
  provider_config?: Record<string, any>
  channels_enabled?: { voice?: boolean; sms?: boolean; [key: string]: boolean | undefined }
  is_default?: boolean
  is_active?: boolean
}

export interface PhoneNumberBinding {
  id: number
  ecosystem_id: number
  provider_id: number
  phone_number_e164: string
  binding_type: 'ecosystem' | 'agent'
  agent_id: number | null
  inbound_voice_mode: 'realtime_stream' | 'ivr_stream' | string
  inbound_sms_mode: 'agent' | 'keyword_router' | string
  routing_config: Record<string, any>
  is_active: boolean
  created_at: string | null
  updated_at: string | null
}

export interface PhoneNumberBindingCreate {
  provider_id: number
  phone_number_e164: string
  binding_type: 'ecosystem' | 'agent'
  agent_id?: number | null
  inbound_voice_mode?: string
  inbound_sms_mode?: string
  routing_config?: Record<string, any>
  is_active?: boolean
}

export interface PhoneNumberBindingUpdate {
  provider_id?: number
  phone_number_e164?: string
  binding_type?: 'ecosystem' | 'agent'
  agent_id?: number | null
  inbound_voice_mode?: string
  inbound_sms_mode?: string
  routing_config?: Record<string, any>
  is_active?: boolean
}

// Provider-specific config types
export interface SMTPConfig {
  smtp_host: string
  smtp_port: number
  smtp_user?: string
  smtp_password?: string
  use_tls?: boolean
  use_ssl?: boolean
  from_address: string
  from_name?: string
}

export interface SendGridConfig {
  sendgrid_api_key: string
  from_address: string
  from_name?: string
}

export interface AWSSESConfig {
  aws_region: string
  aws_access_key: string
  aws_secret_key: string
  from_address: string
}

export interface MailgunConfig {
  mailgun_api_key: string
  mailgun_domain: string
  from_address: string
}

export interface PostmarkConfig {
  postmark_api_key: string
  from_address: string
}

// ─── Chat ────────────────────────────────────────────────────────────────────

export interface ChatRequest {
  message: string
}

export interface ChatMessage {
  sender: string
  text: string
}

export interface ChatResponse {
  messages: ChatMessage[]
}

// ─── Content ─────────────────────────────────────────────────────────────────

export interface Content {
  id: number
  filename: string
  path: string
  category?: string
  slug?: string
  category_id?: number
  agent_id?: number  // Make optional to support ecosystem-level uploads
  created_by_user_id?: number | null
  created_by_agent_id?: number | null
  ecosystem_id?: number
  uploaded_at: string
  hero_image_url?: string | null
  resource_refs?: Record<string, any>
  display_name?: string
  // Document metadata
  title?: string
  summary?: {
    id: number
    title: string
    summary: string
    sentiment?: string
    status?: string
    key_points?: string[]
  } | null
  // Vector processing fields for RAG integration
  vector_processing_status?: 'not_started' | 'pending' | 'queued' | 'processing' | 'completed' | 'failed'
  vector_document_id?: number
  vector_collection_id?: number
  vector_processed_at?: string
  vector_processing_error?: string
  // RAG task fields for background processing
  rag_task_id?: string
  message?: string
  // Enhanced vector document information from backend
  vector_document_details?: {
    chunk_count?: number
    total_tokens?: number
    embedding_model_used?: string
    processing_status?: string
    collection_name?: string
    embedding_dimension?: number
    file_size_bytes?: number
  } | null
}

export interface ContentListResponse {
  items: Content[]
  total: number
  limit: number
  offset: number
}

export interface ExtendedContent extends Content {
  // Additional fields for DocumentCard display
  file_size_bytes?: number
  chunk_count?: number
  total_tokens?: number
  embedding_model_used?: string
  collection_name?: string
  embedding_dimension?: number
  agent_name?: string
}

export interface ContentUploadResponse extends Content {
  // Additional fields returned by upload endpoint
  message: string
  rag_task_id?: string
  // Chat-specific fields (when conversation_id is provided)
  extracted_content?: string
  content_preview?: string
  success?: boolean
  error?: string
  file_size?: number
  content_type?: string
}

// ─── RAG Tasks ──────────────────────────────────────────────────────────────

export interface RAGTask {
  task_id: string
  status: 'pending' | 'processing' | 'completed' | 'failed' | 'retrying' | 'cancelled'
  progress: number
  result_summary?: string
  error?: string
  retry_count: number
  max_retries: number
  metadata?: Record<string, any>
  created_at?: string
  last_run?: string
  next_run?: string
}

export interface RAGTaskStatus {
  content_id: number
  vector_processing_status: string
  rag_task: RAGTask | null
  message: string
}

// ─── Tasks & Approvals ───────────────────────────────────────────────────────

export interface Task {
  id: string
  title: string
  description?: string
  status: 'pending' | 'in_progress' | 'completed' | 'failed'
  created_at: string
  updated_at: string
  agent_id?: number
  requires_approval: boolean
  approved?: boolean
  approved_by?: string
  approved_at?: string
}

export interface TaskCreate {
  title: string
  description?: string
  agent_id?: number
  requires_approval?: boolean
}

export interface ConversationRead {
  id: number
  agent_id: number
  messages: any[]
  created_at: string
  updated_at: string
}

// ─── Memory ─────────────────────────────────────────────────────────────────

export interface MemoryEntry {
  task_id: string
  output: string
  timestamp: string
}

// ─── Analytics & RLHF ───────────────────────────────────────────────────────

export interface Metrics {
  [key: string]: any
}

export interface RLHFSignal {
  agent_id: string
  task_type: string
  approved: boolean
  timestamp: string
}

// ─── ModelInfo & ProviderConfig ──────────────────────────────────────────────

export interface ModelInfo {
  name: string
  display_name: string
  capabilities: string[]
  input_types: string[]
  output_types: string[]
}

export interface ProviderConfig {
  api_key_env: string
  client_class: string
  chat_model?: string
  embedding_model?: string
  reasoning_model?: string
}

export interface ProviderSettings {
  enabled: boolean
  api_key?: string
  endpoint?: string
  has_api_key?: boolean  // Security: indicates if key is set without exposing it
  // Add other fields as needed
}

// ─── Settings ────────────────────────────────────────────────────────────────

export interface Settings {
  default_agent: string
  llm_provider: string

  // Default models for different interaction types
  default_model_text_generation?: string
  default_model_embedding?: string
  default_model_image_gen?: string
  default_model_multimodal_input?: string
  default_model_reasoning?: string

  // New capability-based default models
  default_model_image_analysis?: string
  default_model_audio_gen?: string
  default_model_audio_transcription?: string
  default_model_video_gen?: string
  default_model_video_analysis?: string
  default_model_code_gen?: string

  // raw discovery results
  available_models: Record<string, ModelInfo[]>
  providers: Record<string, ProviderConfig>

  // New: Per-provider config for toggles and API keys
  providers_config?: Record<string, ProviderSettings>

  // LangChain configuration
  langchain?: {
    memory_enabled: boolean
    memory_window: number
    providers_supported: string[]
    version?: string
  }

  // Tool prompt configuration
  tool_prompts?: {
    [tool_name: string]: {
      when_to_use?: string
      how_to_use?: string
      system_prompt_addition?: string
    }
  }

  // Ecosystem prompt configuration
  system_prompt?: string
  ecosystem_prompt?: string

  // ...tidy holes for other fields we don't explicitly use
  [key: string]: any

  local_dev: {
    enabled: boolean
    provider: string
    endpoint: string
  }
}

// the shape you send back for updates:
export type SettingsPayload = Partial<Settings>

// ─── Extended settings with any fetch‐errors ─────────────────────────────────

export interface SettingsWithErrors extends Settings {
  // provider name → discovery error message
  model_errors: Record<string, string>
}

export type SessionStatus = 'active' | 'completed' | 'terminated' | 'transferred' | 'expired' | 'paused'
export type SessionEndReason = 'resolved' | 'user_ended' | 'agent_ended' | 'timeout' | 'max_turns' | 'max_duration' | 'error' | 'transferred' | 'policy_violation' | 'system_shutdown'

export interface Conversation {
  id: number
  slug: string  // URL-safe identifier for external references
  agent_id: number
  title?: string
  status: string
  // Session lifecycle fields
  session_status?: SessionStatus
  ended_at?: string
  ended_reason?: SessionEndReason
  end_summary?: string
  handoff_target_type?: string
  handoff_target_id?: string
  message_count: number
  total_tokens: number
  created_at: string
  updated_at: string
}

export interface Message {
  id: number
  conversation_id: number
  sender: string
  content: string
  content_type: string
  role: string
  tokens_used?: number
  model_used?: string
  provider_used?: string
  response_time_ms?: number
  reasoning?: string
  confidence?: number
  tools_used?: any[]
  created_at: string
}

export interface ConversationAnalytics {
  id: number
  conversation_id: number
  avg_response_time?: number
  user_message_count: number
  agent_message_count: number
  sentiment_score?: number
  topic_keywords: string[]
  complexity_score?: number
  total_tokens: number
  total_cost: number
  summary?: string
  key_insights: string[]
  action_items: string[]
  created_at: string
  updated_at: string
}

export interface ConversationCreateRequest {
  agent_id: number
  title?: string
}

export interface MessageCreateRequest {
  content: string
  content_type?: string
  metadata?: any
}

export interface Ecosystem {
  id: number;
  name: string;
  slug: string;
  description?: string;
  ecosystem_prompt?: string;
  logo_url?: string;
  website_url?: string;
  contact_email?: string;
  settings?: Record<string, any>;
  is_active: boolean;
  primary_agent_id?: number;
  default_embedding_model?: string;
  default_chunk_size?: number;
  default_chunk_overlap?: number;
  default_vector_collection?: string;
}

// ─── OAuth2 ───────────────────────────────────────────────────────────────────

// OAuth2 Client types
export interface OAuth2Client {
  id: number;
  client_id: string;
  name: string;
  redirect_uris: string[];
  scopes: string[];
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface OAuth2ClientCreate {
  client_id: string;
  client_secret: string;
  name: string;
  redirect_uris: string[];
  scopes: string[];
  is_active?: boolean;
}

export interface OAuth2ClientUpdate {
  name?: string;
  redirect_uris?: string[];
  scopes?: string[];
  is_active?: boolean;
}

export interface OAuth2ClientResponse {
  id: number;
  client_id: string;
  name: string;
  redirect_uris: string[];
  scopes: string[];
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

// OAuth2 Authorization types
export interface OAuth2AuthorizationRequest {
  response_type: string;
  client_id: string;
  redirect_uri: string;
  scope: string;
  state?: string;
}

export interface OAuth2TokenRequest {
  grant_type: string;
  code: string;
  redirect_uri: string;
  client_id: string;
  client_secret: string;
}

export interface OAuth2TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  refresh_token?: string;
  scope: string;
}

export interface OAuth2UserInfo {
  sub: string;
  email: string;
  name?: string;
  ecosystem_id?: number;
  ecosystem_name?: string;
}

// OAuth2 Health Check types
export interface OAuth2HealthCheck {
  status: 'healthy' | 'unhealthy';
  timestamp: string;
  checks: {
    oauth2_client?: {
      status: 'healthy' | 'unhealthy';
      client_id?: string;
      name?: string;
      redirect_uris_count?: number;
      scopes?: string[];
      error?: string;
    };
    clients?: {
      status: 'healthy' | 'warning';
      total_clients: number;
      active_clients: number;
    };
    token_generation?: {
      status: 'healthy' | 'unhealthy';
      test_token_length?: number;
      error?: string;
    };
    database?: {
      status: 'healthy' | 'unhealthy';
      error?: string;
    };
  };
  error?: string;
}

// ─── Summaries ────────────────────────────────────────────────────────────────

export interface SummaryRead {
  id: number
  ecosystem_id: number
  subject_type: string
  subject_id: number
  title: string
  summary: string
  key_points: string[]
  sentiment: string
  status: string
  category: string | null
  tags: string[]
  extended_data: Record<string, any>
  confidence: number
  requires_review: boolean
  view_count: number
  helpful_count: number
  unhelpful_count: number
  last_viewed_at: string | null
  created_at: string
  updated_at: string
  expires_at: string | null
  generated_by_agent_id: number | null
  generated_by_user_id: number | null
  generation_method: string
  version: number
}
