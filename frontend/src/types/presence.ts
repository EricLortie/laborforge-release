/**
 * Presence types — mirror the backend presence payload (modules/services/
 * presence_service.py + the agent-discovery `chat_status` fields). The backend
 * is the authoritative source; the frontend never re-derives these.
 */

/** Agent chat readiness (green/yellow/red), computed server-side. */
export type AgentChatAvailability = 'available' | 'restricted' | 'unavailable'

/** The backend's traffic-light color for `chat_status`. */
export type ChatStatusColor = 'green' | 'yellow' | 'red'

/** Human online state, gated by the user's privacy settings server-side. */
export type HumanPresenceState = 'online' | 'away' | 'offline' | 'hidden'

/** A human's privacy-aware presence row (presence_service.py → HumanPresenceResponse). */
export interface HumanPresence {
  entity_kind: 'human'
  user_id: number
  username?: string | null
  display_name?: string | null
  avatar_url?: string | null
  online_state: HumanPresenceState
  visible: boolean
  last_seen_at?: string | null
  status_reason?: string | null
}

/** An agent's chat-readiness presence row (AgentPresenceStatusResponse). */
export interface AgentPresenceStatus {
  entity_kind: 'agent'
  agent_id: number
  agent_name: string
  agent_slug: string
  ecosystem_id?: number | null
  status: string
  mood?: string | null
  current_activity?: string | null
  current_location?: string | null
  open_to_chat: boolean
  last_seen_at?: string | null
  chat_status: AgentChatAvailability
  chat_status_color: ChatStatusColor
  status_reason?: string | null
  degradation_status: string
  ecosystem_degradation_status: string
  health_reason?: string | null
}

/** Batched human + agent presence (GET /api/presence/ecosystem). */
export interface EcosystemPresenceSnapshot {
  ecosystem_id: number
  config: Record<string, unknown>
  humans: HumanPresence[]
  agents: AgentPresenceStatus[]
}
