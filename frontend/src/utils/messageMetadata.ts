/**
 * Typed accessors for message_metadata blobs.
 *
 * The conversation-system audit found that every message renderer
 * (GameMessageBubble, MessageRenderer, AgentMessageBubble,
 * ConversationViewerPage's inline renderer) reaches directly into
 * `message.metadata.x` for ~13 distinct keys (routed_agent, attachments,
 * images, files, artifacts, contextual_artifacts, video_id, video_url,
 * video_status, thumbnail_url, tool_usage_details, error_type,
 * error_detail, etc.). Each renderer reads the raw shape independently,
 * so any backend rename silently breaks a subset of UIs.
 *
 * These helpers consolidate the metadata reach-ins. New code reads
 * metadata through the named accessors; existing code can migrate one
 * key at a time. The accessors are intentionally permissive (return
 * the value if it looks right, undefined otherwise) — they encode the
 * "best-effort" semantics renderers already have, but in one place.
 */

// The shape of `message.metadata` that the API returns. Keys here are
// all optional because the backend only sets the ones relevant to the
// turn (a voice message has is_voice_message; a text reply doesn't).
// Adding a new metadata key means adding it here AND in the accessor
// below; the typecheck enforces the discipline.
export interface MessageMetadata {
  // Routing — multi-agent turns name the routed agent so the bubble
  // can show "Routed to Harmonizer" instead of the orchestrator's name.
  routed_agent?: {
    agent_id?: number
    agent_name?: string
    agent_slug?: string
  }

  // Inbound media. `attachments` is the canonical key; `images` /
  // `files` are legacy variants kept for compat with older rows.
  attachments?: MessageAttachment[] | MessageAttachment
  images?: MessageAttachment[] | MessageAttachment
  files?: MessageAttachment[] | MessageAttachment

  // Generated artifacts (tool outputs, structured content). Two keys
  // because some tools emit `artifacts` and some emit
  // `contextual_artifacts` — renderers display both.
  artifacts?: unknown[] | unknown
  contextual_artifacts?: unknown[] | unknown

  // Video generation results.
  video_id?: string
  video_url?: string
  thumbnail_url?: string
  video_status?: 'pending' | 'processing' | 'ready' | 'failed' | string

  // Tool execution details.
  tool_usage_details?: unknown[]

  // Error markers (set by graph_executor on failure persistence).
  error?: boolean
  error_type?: string
  error_detail?: string

  // Modality discriminators.
  is_voice_message?: boolean
  modality?: 'text' | 'voice' | string

  // Streaming / placeholder flags used by live chat surfaces.
  placeholder?: boolean
  streaming?: boolean
  toolExecuting?: boolean

  // Shared transcript flags from utils/sharedConversationMapping.ts.
  shared_transcript?: boolean
  shared_sender_label?: string
  shared_tool_names?: string[]
  shared_system_note?: boolean

  // Failure-intercept marker (set by the model-layer before_insert
  // hook in modules/models/__init__.py:_register_message_failure_tagging).
  // Renderers should check this and skip such messages — the public
  // and auth APIs already filter them, but defense-in-depth at the
  // render layer prevents debris from leaking through any future
  // endpoint that forgot to filter.
  failure_intercepted?: boolean
  failure_class?: string
}

export interface MessageAttachment {
  url?: string
  name?: string
  filename?: string
  content_type?: string
  mime_type?: string
  size?: number
}

interface MessageLike {
  metadata?: Record<string, unknown> | null
  message_metadata?: Record<string, unknown> | null
}

/**
 * Read message_metadata from either of the two field names the codebase
 * uses (`metadata` on the API serializer, `message_metadata` on the ORM
 * model). Returns the typed view.
 */
export function getMetadata(message: MessageLike | null | undefined): MessageMetadata {
  if (!message) return {}
  const raw = (message.metadata ?? message.message_metadata) as MessageMetadata | null | undefined
  return raw && typeof raw === 'object' ? raw : {}
}

/**
 * Coerce a possibly-array, possibly-singleton attachment shape to a
 * flat array. Renderers used to do this inline four different ways.
 */
export function normalizeAttachments(
  value: MessageAttachment[] | MessageAttachment | undefined,
): MessageAttachment[] {
  if (!value) return []
  return Array.isArray(value) ? value : [value]
}

/**
 * Combined attachments view: looks at `attachments`, `images`, and
 * `files` keys (legacy variants) and returns one flat list.
 */
export function getAttachments(message: MessageLike | null | undefined): MessageAttachment[] {
  const md = getMetadata(message)
  return [
    ...normalizeAttachments(md.attachments),
    ...normalizeAttachments(md.images),
    ...normalizeAttachments(md.files),
  ]
}

/**
 * Combined artifacts view (`artifacts` + `contextual_artifacts`).
 */
export function getArtifacts(message: MessageLike | null | undefined): unknown[] {
  const md = getMetadata(message)
  const out: unknown[] = []
  if (Array.isArray(md.artifacts)) out.push(...md.artifacts)
  else if (md.artifacts !== undefined) out.push(md.artifacts)
  if (Array.isArray(md.contextual_artifacts)) out.push(...md.contextual_artifacts)
  else if (md.contextual_artifacts !== undefined) out.push(md.contextual_artifacts)
  return out
}

/**
 * Routed-agent label. Multi-agent turns mark the routed agent so the
 * bubble can show its name; falls back to undefined if no routing
 * decision exists (single-agent turn).
 */
export function getRoutedAgentLabel(
  message: MessageLike | null | undefined,
): string | undefined {
  const md = getMetadata(message)
  return md.routed_agent?.agent_name
}

/**
 * Whether this message is a video-generation result the renderer
 * should mount a video player for.
 */
export function getVideoPayload(
  message: MessageLike | null | undefined,
): { videoId?: string; videoUrl?: string; thumbnailUrl?: string; status?: string } | undefined {
  const md = getMetadata(message)
  if (!md.video_id && !md.video_url) return undefined
  return {
    videoId: md.video_id,
    videoUrl: md.video_url,
    thumbnailUrl: md.thumbnail_url,
    status: md.video_status,
  }
}

/**
 * True iff this message is a failure-intercept marker (debris) that
 * renderers should skip even if it sneaks past the API filters.
 */
export function isFailureIntercepted(message: MessageLike | null | undefined): boolean {
  return Boolean(getMetadata(message).failure_intercepted)
}

/**
 * Voice-modality check. Both message_metadata.is_voice_message and
 * message_metadata.modality === 'voice' are set by different paths;
 * this hides that.
 */
export function isVoiceMessage(message: MessageLike | null | undefined): boolean {
  const md = getMetadata(message)
  return Boolean(md.is_voice_message) || md.modality === 'voice'
}
