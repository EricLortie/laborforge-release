import { api } from '../api'
import type { ChatWindowProps } from '../types/chat'
/**
 * Multi-Agent Routing Utilities
 *
 * This module provides types and utilities for multi-agent conversation routing.
 * Currently serves as documentation for extension points.
 *
 * IMPLEMENTATION STATUS:
 * - Types defined ✓
 * - Routing logic: NOT IMPLEMENTED
 * - Agent selection UI: NOT IMPLEMENTED
 *
 * EXTENSION POINTS:
 *
 * 1. AgentCapability - Define what each agent can do
 * 2. RoutingStrategy - How to select which agent responds
 * 3. MessageRouter - Route messages to appropriate agents
 * 4. ParticipantManager - Track active participants
 */



/**
 * Agent capability for routing decisions.
 * Used by network orchestration to match messages to agents.
 */
export interface AgentCapability {
  agentId: number
  agentName: string
  /** Skills/domains this agent handles */
  capabilities: string[]
  /** Confidence threshold for auto-routing */
  routingConfidence: number
  /** Whether agent can be primary responder */
  canBePrimary: boolean
}

/**
 * Routing decision for a message.
 */
export interface RoutingDecision {
  /** Target agent(s) for this message */
  targetAgentIds: number[]
  /** Routing strategy used */
  strategy: 'explicit' | 'capability-match' | 'round-robin' | 'broadcast'
  /** Confidence in routing decision (0-1) */
  confidence: number
  /** Reason for routing decision */
  reason?: string
}

/**
 * Participant state in a multi-agent conversation.
 */
export interface ParticipantState {
  participantId: number
  participantType: 'user' | 'agent' | 'system'
  name: string
  /** Whether participant is currently active/typing */
  isActive: boolean
  /** Last activity timestamp */
  lastActiveAt: Date
  /** Current focus/state */
  status?: 'idle' | 'typing' | 'thinking' | 'speaking'
}

/**
 * Check if conversation type supports multi-agent routing.
 */
export function isMultiAgentConversation(
  conversationType: ChatWindowProps['conversationType']
): boolean {
  return conversationType !== 'user-agent'
}

/**
 * Get orchestration mode description for UI.
 */
export function getOrchestrationModeDescription(
  mode: ChatWindowProps['orchestrationMode']
): { label: string; description: string } {
  switch (mode) {
    case 'supervised':
      return {
        label: 'Supervised',
        description: 'You select which agent responds to each message',
      }
    case 'network':
      return {
        label: 'Network',
        description: 'Agents self-organize based on their capabilities',
      }
    case 'broadcast':
      return {
        label: 'Broadcast',
        description: 'All agents receive and can respond to messages',
      }
    default:
      return {
        label: 'Default',
        description: 'Standard single-agent conversation',
      }
  }
}

/**
 * STUB: Route a message to appropriate agent(s).
 * This is a placeholder for future implementation.
 *
 * @param message - The message content
 * @param participants - Available participants
 * @param orchestrationMode - How to route
 * @param capabilities - Agent capabilities for matching
 * @returns Routing decision
 */
export function routeMessage(
  _message: string,
  participants: ChatWindowProps['participants'],
  orchestrationMode: ChatWindowProps['orchestrationMode'],
  _capabilities?: AgentCapability[]
): RoutingDecision {
  // Default: route to first agent participant
  const agents = (participants || []).filter((p) => p.type === 'agent')
  const firstAgent = agents[0]

  if (!firstAgent) {
    return {
      targetAgentIds: [],
      strategy: 'explicit',
      confidence: 0,
      reason: 'No agents available',
    }
  }

  // Placeholder logic based on orchestration mode
  switch (orchestrationMode) {
    case 'broadcast':
      return {
        targetAgentIds: agents.map((a) => a.id),
        strategy: 'broadcast',
        confidence: 1,
        reason: 'Broadcasting to all agents',
      }

    case 'network':
      // TODO: Implement capability matching
      return {
        targetAgentIds: [firstAgent.id],
        strategy: 'capability-match',
        confidence: 0.5,
        reason: 'Capability matching not yet implemented',
      }

    case 'supervised':
    default:
      // In supervised mode, user must explicitly select
      return {
        targetAgentIds: [firstAgent.id],
        strategy: 'explicit',
        confidence: 1,
        reason: 'Using first agent (user selection required)',
      }
  }
}

/**
 * Create a multi-agent conversation by hitting POST /api/conversations/multi-agent.
 *
 * Backend supports four conversation_type values: supervised-group, network-group,
 * mixed-group, agent-agent. We map the legacy ChatWindow `orchestrationMode`
 * onto the type the backend expects. The endpoint chooses the system Orchestrator
 * agent automatically when no `orchestrator_agent_id` is supplied.
 */
export type MultiAgentConversationType =
  | 'supervised-group'
  | 'network-group'
  | 'mixed-group'
  | 'agent-agent'

export async function createMultiAgentConversation(
  ecosystemId: number,
  participantIds: number[],
  orchestrationMode: ChatWindowProps['orchestrationMode'],
  options?: {
    title?: string
    objective?: string
    orchestratorAgentId?: number
    maxTurns?: number
    idempotencyKey?: string
    /**
     * Override the derived conversation_type. When unset, derives from
     * orchestrationMode (supervised → supervised-group, network → network-group,
     * broadcast → mixed-group). Pass 'agent-agent' explicitly for two-agent
     * direct conversations.
     */
    conversationType?: MultiAgentConversationType
  },
): Promise<{ conversationId: number; conversationSlug?: string; error?: string }> {
  if (participantIds.length < 2) {
    return { conversationId: 0, error: 'Need at least 2 agents for a multi-agent conversation' }
  }

  const conversationType: MultiAgentConversationType =
    options?.conversationType ??
    (orchestrationMode === 'network'
      ? 'network-group'
      : orchestrationMode === 'broadcast'
        ? 'mixed-group'
        : 'supervised-group')

  try {
    const response = await api.post<{ id: number; slug: string }>(
      '/api/conversations/multi-agent',
      {
        title: options?.title ?? 'Multi-agent conversation',
        conversation_type: conversationType,
        agent_ids: participantIds,
        orchestrator_agent_id: options?.orchestratorAgentId,
        objective: options?.objective,
        orchestration_mode: orchestrationMode ?? 'supervised',
        max_turns: options?.maxTurns,
        idempotency_key: options?.idempotencyKey,
      },
      { headers: { 'X-Ecosystem-ID': String(ecosystemId) } },
    )
    return { conversationId: response.data.id, conversationSlug: response.data.slug }
  } catch (err: any) {
    const detail = err?.response?.data?.detail || err?.message || 'Failed to create multi-agent conversation'
    return { conversationId: 0, error: detail }
  }
}
