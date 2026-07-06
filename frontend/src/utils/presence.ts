/**
 * Presence → GameStatusDot adapters.
 *
 * Maps the backend's authoritative presence signals onto a GameStatusDot
 * `tone` + label. The agent chat status is **consumed from the backend's
 * computed `chat_status` / `chat_status_color`** (see PresenceService) — it is
 * deliberately NOT re-derived client-side from raw policy/health fields, so
 * there is one source of truth.
 */

import type { GameStatusDotTone } from '../components/game/GameStatusDot'
import type {
  AgentChatAvailability,
  ChatStatusColor,
  HumanPresenceState,
} from '../types/presence'

const CHAT_COLOR_TONE: Record<ChatStatusColor, GameStatusDotTone> = {
  green: 'success',
  yellow: 'warning',
  red: 'error',
}

const CHAT_STATUS_TONE: Record<AgentChatAvailability, GameStatusDotTone> = {
  available: 'success',
  restricted: 'warning',
  unavailable: 'error',
}

const CHAT_STATUS_LABEL: Record<AgentChatAvailability, string> = {
  available: 'Good to chat',
  restricted: 'Limited availability',
  unavailable: 'Not available to chat',
}

export interface AgentChatPresenceInput {
  chat_status?: AgentChatAvailability | string | null
  chat_status_color?: ChatStatusColor | string | null
}

/**
 * Resolve an agent's chat-availability dot from the backend payload. Returns
 * `null` when the backend didn't supply `chat_status` (e.g. older cached data),
 * so callers can omit the dot rather than guess.
 */
export function agentChatPresence(
  agent: AgentChatPresenceInput,
): { tone: GameStatusDotTone; label: string } | null {
  const status = agent.chat_status
  if (status !== 'available' && status !== 'restricted' && status !== 'unavailable') {
    return null
  }
  const color = agent.chat_status_color
  const tone =
    color === 'green' || color === 'yellow' || color === 'red'
      ? CHAT_COLOR_TONE[color]
      : CHAT_STATUS_TONE[status]
  return { tone, label: CHAT_STATUS_LABEL[status] }
}

const HUMAN_TONE: Record<HumanPresenceState, GameStatusDotTone> = {
  online: 'success',
  away: 'warning',
  offline: 'neutral',
  hidden: 'neutral',
}

const HUMAN_LABEL: Record<HumanPresenceState, string> = {
  online: 'Online now',
  away: 'Recently active',
  offline: 'Offline',
  hidden: 'Online status hidden',
}

/**
 * Resolve a human's presence dot. Returns `null` for `hidden`/offline-by-privacy
 * so we never render a dot the user opted out of (the backend already hides it;
 * this is belt-and-suspenders).
 */
export function humanPresence(
  state: HumanPresenceState | null | undefined,
): { tone: GameStatusDotTone; label: string } | null {
  if (!state || state === 'hidden') return null
  return { tone: HUMAN_TONE[state], label: HUMAN_LABEL[state] }
}

/**
 * Resolve the dot for the *current user's own* presence. Self-presence is always
 * visible to the user themselves (the server never hides your own state), so this
 * renders online/away/offline — and the label is honest about whether other
 * members can see it, since the privacy opt-out (`show_online_status`) only hides
 * you from others, not from yourself.
 */
export function ownPresence(
  state: HumanPresenceState | null | undefined,
  visibleToOthers: boolean,
): { tone: GameStatusDotTone; label: string } | null {
  const base = humanPresence(state)
  if (!base) return null
  return {
    tone: base.tone,
    label: visibleToOthers ? base.label : `${base.label} · only you can see this`,
  }
}
