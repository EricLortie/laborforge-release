import { api } from './index'
/**
 * Chat Slash-Command Catalog API Client
 *
 * Backs the `/` autocomplete in GameChatInput. Items are skills, workflows,
 * MCP tools, memory ops, and built-in chat controls — merged and ranked
 * server-side, scoped to the conversation's ecosystem.
 */

export type CommandKind = 'skill' | 'workflow' | 'tool' | 'memory' | 'control'

export interface CommandCatalogItem {
  kind: CommandKind
  ref: string
  id?: number | null
  name: string
  description?: string | null
  icon?: string | null
  category?: string | null
  tags: string[]
  params_schema?: Record<string, any> | null
  source: string
}

export interface CommandCatalogResponse {
  items: CommandCatalogItem[]
  total: number
  query?: string | null
}

/** What the client embeds in message_metadata.commands[]. */
export interface MessageCommandRef {
  kind: CommandKind
  ref: string
  id?: number | null
  params?: Record<string, any>
  label?: string | null
  source?: string | null
}

export async function searchChatCommands(
  conversationSlug: string,
  query?: string,
  limit = 50,
): Promise<CommandCatalogResponse> {
  const { data } = await api.get<CommandCatalogResponse>(
    `/api/conversations/${conversationSlug}/commands`,
    {
      params: { q: query || undefined, limit },
    },
  )
  return data
}
