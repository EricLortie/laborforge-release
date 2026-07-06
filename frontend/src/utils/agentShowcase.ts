/**
 * Ordering for public agent showcase surfaces (the landing carousel first).
 *
 * Two goals, neither of which excludes anyone:
 * - Ecosystem diversity: round-robin across ecosystems so one prolific
 *   ecosystem cannot monopolize the strip.
 * - Chat-readiness: within each ecosystem, agents a visitor can talk to
 *   right now come first.
 *
 * Deliberately ordering, not filtering — profiles are valuable even when
 * can_chat is false (cards only offer chat when it is actually available).
 */

interface ShowcaseAgent {
  ecosystem_slug?: string | null
  can_chat?: boolean | null
  chat_enabled?: boolean | null
}

function isChatReady(agent: ShowcaseAgent): boolean {
  if (typeof agent.can_chat === 'boolean') return agent.can_chat
  return Boolean(agent.chat_enabled)
}

export function orderAgentsForShowcase<T extends ShowcaseAgent>(agents: T[]): T[] {
  if (!agents?.length) return []

  // Group by ecosystem, preserving the API's popularity order within groups.
  const groups = new Map<string, T[]>()
  for (const agent of agents) {
    const key = agent.ecosystem_slug || ''
    const group = groups.get(key)
    if (group) {
      group.push(agent)
    } else {
      groups.set(key, [agent])
    }
  }

  // Chat-ready agents lead within each ecosystem (stable sort keeps
  // popularity order inside each readiness band).
  for (const group of groups.values()) {
    group.sort((a, b) => Number(isChatReady(b)) - Number(isChatReady(a)))
  }

  // Round-robin across ecosystems, in order of each ecosystem's first
  // (most popular) agent.
  const ordered: T[] = []
  const queues = [...groups.values()]
  while (ordered.length < agents.length) {
    for (const queue of queues) {
      const next = queue.shift()
      if (next) ordered.push(next)
    }
  }

  return ordered
}
