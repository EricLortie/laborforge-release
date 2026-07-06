import type { SharedConversationMessage } from '../api'
import type { Message } from '../types/chat'

/**
 * Map public shared-conversation API messages into the Message shape used by GameMessageList / GameMessageBubble.
 */
export function mapSharedApiMessagesToGameMessages(messages: SharedConversationMessage[]): Message[] {
  return messages.map((m) => {
    const role = String(m.role || '').toLowerCase()
    const senderLabel = String(m.sender || '')
    const sender =
      role === 'user'
        ? 'user'
        : role === 'assistant' || senderLabel.toLowerCase() === 'agent'
          ? 'agent'
          : role === 'system' || senderLabel.toLowerCase() === 'system'
            ? 'system'
            : 'agent'

    const toolNames = Array.isArray(m.tools_used) ? m.tools_used.filter(Boolean) : []
    const hasTools =
      Boolean(m.has_tool_usage && toolNames.length) ||
      toolNames.length > 0 ||
      Boolean(m.tool_usage_details && m.tool_usage_details.length > 0)

    const ct = m.content_type ? String(m.content_type).toLowerCase() : 'text'
    const contentType: Message['content_type'] =
      ct === 'text' ||
      ct === 'voice' ||
      ct === 'image' ||
      ct === 'audio' ||
      ct === 'file_upload'
        ? (ct as Message['content_type'])
        : 'text'

    const meta: Record<string, unknown> = {
      ...(m.metadata && typeof m.metadata === 'object' ? m.metadata : {}),
      shared_transcript: true,
      shared_system_note: sender === 'system',
      shared_sender_label: senderLabel,
      shared_role: m.role,
      shared_tool_names: toolNames.length ? toolNames : undefined,
    }

    if (m.artifacts && Array.isArray(m.artifacts) && m.artifacts.length > 0) {
      // Matches the shape that GameMessageBubble's inline-artifact builder
      // pushes into metadata — keeps shared transcripts and live chats using
      // one artifact schema (artifact_id / display_type / relevance_score).
      meta.artifacts = m.artifacts.map((a, idx) => ({
        artifact_id: `shared-artifact-${m.id}-${idx}`,
        display_type: a.type,
        title: '',
        data: a.data,
        relevance_score: 0.8,
        source_type: 'message',
        timestamp: new Date().toISOString(),
      }))
    }

    const base: Message = {
      sender,
      text: String(m.content || ''),
      content_type: contentType,
      timestamp: m.created_at ? new Date(m.created_at) : undefined,
      has_tool_usage: hasTools,
      hasReasoning: Boolean(m.has_reasoning),
      response_type: m.response_type,
      metadata: meta,
    }

    if (m.tool_usage_details && m.tool_usage_details.length > 0) {
      base.tool_usage_details = m.tool_usage_details.map((td) => ({
        tool_name: td.tool_name,
        tool_input: td.tool_input ?? '',
        tool_output: td.tool_output ?? '',
        status: td.status ?? 'completed',
        meta: {},
      }))
    } else if (toolNames.length > 0) {
      base.tool_usage_details = toolNames.map((tool_name) => ({
        tool_name,
        tool_input: '',
        tool_output: '',
        status: 'completed',
        meta: {},
      }))
    }

    return { ...base, id: m.id }
  })
}
