import { api } from './index'
/**
 * A2A (Agent-to-Agent) Protocol API Client
 *
 * Client for agent discovery and task execution via A2A protocol.
 * This is the Google/Linux Foundation standard for AI agent interoperability.
 *
 * Replaces the deprecated ADP (Agent Discovery Protocol) client.
 */



// ============================================================================
// TypeScript Types (compatible with existing ADP types)
// ============================================================================

export interface AgentCapabilities {
  tools: string[];
  languages?: string[];
  max_context_length?: number;
}

export interface AgentEndpoints {
  chat?: string;
  invoke?: string;
}

export interface AgentListItem {
  id: string;  // Slug (e.g., "admin-agent")
  name: string;
  slug?: string;  // Same as id
  description?: string;
  capabilities: string[];
  endpoint?: string;
  ecosystem?: string;
  tags?: string[];
  metadata?: {
    agent_id?: number;  // Internal database ID
    activitypub?: {
      actor_uri?: string;
      webfinger?: string;
      inbox_url?: string;
      federation_enabled?: boolean;
    };
    [key: string]: any;
  };
}

export interface A2ASkill {
  id: string;
  name: string;
  description: string;
  tags: string[];
  examples?: string[];
  inputModes?: string[];
  outputModes?: string[];
  metadata?: Record<string, any>;
}

export interface AgentDescriptor {
  id: string;
  name: string;
  slug: string;
  description?: string;
  system_prompt?: string;
  capabilities: AgentCapabilities;
  endpoints?: AgentEndpoints;
  metadata: Record<string, any>;
  ecosystem_id?: number;
}

export interface A2ATaskRequest {
  message: string;
  configuration?: {
    agent?: string;  // Target agent slug
    skill?: string;  // Target skill ID
  };
  metadata?: Record<string, any>;
}

export interface A2ATaskResponse {
  id: string;
  status: string;
  result?: any;
  artifacts?: Array<{
    name: string;
    parts: Array<{
      type: string;
      text?: string;
      data?: string;
    }>;
  }>;
  history?: Array<{
    role: string;
    content: string;
    timestamp?: string;
  }>;
}

export interface AgentResolveResponse {
  resolved: boolean;
  agent?: AgentListItem;
  matches?: AgentListItem[];
}

// ============================================================================
// API Functions
// ============================================================================

/**
 * List skills (agents) available on the platform
 */
export async function listSkills(params?: {
  search?: string;
  tag?: string;
  limit?: number;
}): Promise<{ skills: A2ASkill[]; total: number }> {
  const response = await api.get('/a2a/v1/skills', {
    params: {
      search: params?.search,
      tag: params?.tag,
      limit: params?.limit || 50,
    },
  });
  return response.data;
}

/**
 * Get skill details by ID
 */
export async function getSkill(skillId: string): Promise<{
  skill: A2ASkill;
  invocationUrl: string;
  protocolBinding: string;
}> {
  const response = await api.get(`/a2a/v1/skills/${skillId}`);
  return response.data;
}

/**
 * List agents (backward-compatible alias for listSkills)
 * Maps skills to AgentListItem format
 */
export async function listAgents(params?: {
  search?: string;
  ecosystem?: string;
  limit?: number;
}): Promise<{ agents: AgentListItem[]; total: number }> {
  const { skills, total } = await listSkills({
    search: params?.search,
    limit: params?.limit,
  });

  // Filter by ecosystem if specified
  let filteredSkills = skills;
  if (params?.ecosystem) {
    filteredSkills = skills.filter(
      s => s.metadata?.ecosystem === params.ecosystem
    );
  }

  // Map skills to AgentListItem format
  const agents: AgentListItem[] = filteredSkills.map(skill => ({
    id: skill.id,
    name: skill.name,
    slug: skill.id,
    description: skill.description,
    capabilities: skill.tags,
    tags: skill.tags,
    ecosystem: skill.metadata?.ecosystem,
    metadata: skill.metadata,
  }));

  return { agents, total: agents.length };
}

/**
 * Get agent descriptor (backward-compatible)
 */
export async function getAgent(
  agentSlug: string,
  _ecosystem?: string  // Ignored - skills are platform-wide
): Promise<AgentDescriptor> {
  const { skill } = await getSkill(agentSlug);

  return {
    id: skill.id,
    name: skill.name,
    slug: skill.id,
    description: skill.description,
    capabilities: {
      tools: skill.tags,
    },
    metadata: skill.metadata || {},
    ecosystem_id: skill.metadata?.agent_id,
  };
}

/**
 * Send a task to an agent via JSON-RPC
 */
export async function sendTask(
  request: A2ATaskRequest
): Promise<A2ATaskResponse> {
  const response = await api.post('/a2a/v1/', {
    jsonrpc: '2.0',
    method: 'SendMessage',
    params: {
      message: request.message,
      configuration: request.configuration,
      metadata: request.metadata,
    },
    id: `task-${Date.now()}`,
  });

  // Extract result from JSON-RPC response
  if (response.data.error) {
    throw new Error(response.data.error.message);
  }
  return response.data.result;
}

/**
 * Get task status and history
 */
export async function getTask(taskId: string): Promise<A2ATaskResponse> {
  const response = await api.post('/a2a/v1/', {
    jsonrpc: '2.0',
    method: 'GetTask',
    params: { id: taskId },
    id: `get-${taskId}`,
  });

  if (response.data.error) {
    throw new Error(response.data.error.message);
  }
  return response.data.result;
}

/**
 * Cancel a running task
 */
export async function cancelTask(taskId: string): Promise<{ cancelled: boolean }> {
  const response = await api.post('/a2a/v1/', {
    jsonrpc: '2.0',
    method: 'CancelTask',
    params: { id: taskId },
    id: `cancel-${taskId}`,
  });

  if (response.data.error) {
    throw new Error(response.data.error.message);
  }
  return response.data.result;
}

/**
 * Resolve an @mention to an agent
 */
export async function resolveMention(
  mention: string,
  ecosystem?: string
): Promise<AgentResolveResponse> {
  // Remove @ prefix if present
  const cleanMention = mention.startsWith('@') ? mention.slice(1) : mention;

  // Search for agents matching the mention
  const { agents } = await listAgents({
    search: cleanMention,
    ecosystem,
    limit: 10,
  });

  if (agents.length === 0) {
    return { resolved: false };
  }

  // Exact match takes priority
  const exactMatch = agents.find(
    a => a.id.toLowerCase() === cleanMention.toLowerCase() ||
         a.name.toLowerCase() === cleanMention.toLowerCase()
  );

  if (exactMatch) {
    return { resolved: true, agent: exactMatch };
  }

  // Return partial matches
  return { resolved: false, matches: agents };
}

/**
 * Search agents (alias for listAgents with search)
 */
export async function searchAgents(
  query: string,
  ecosystem?: string
): Promise<AgentListItem[]> {
  const { agents } = await listAgents({
    search: query,
    ecosystem,
  });
  return agents;
}

/**
 * Get the A2A Agent Card
 */
export async function getAgentCard(): Promise<Record<string, any>> {
  const response = await api.get('/.well-known/agent.json');
  return response.data;
}

/**
 * Get A2A protocol health status
 */
export async function getA2AHealth(): Promise<{
  status: string;
  protocol: string;
  version: string;
  capabilities: Record<string, boolean>;
}> {
  const response = await api.get('/a2a/v1/health');
  return response.data;
}

// Re-export all types and functions for compatibility
export default {
  listAgents,
  getAgent,
  searchAgents,
  resolveMention,
  listSkills,
  getSkill,
  sendTask,
  getTask,
  cancelTask,
  getAgentCard,
  getA2AHealth,
};
