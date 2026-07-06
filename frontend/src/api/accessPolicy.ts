import { api } from './index'
/**
 * Access Policy API
 * 
 * Provides CRUD operations for managing access policies on ecosystems, agents, and conversations.
 */



// ============================================================
// TYPES
// ============================================================

export interface ParticipationHumanPolicy {
  self_signup_enabled?: boolean
  invite_required?: boolean
  request_access_enabled?: boolean
  default_role_slug?: string
  require_email_verification?: boolean
  allowed_email_domains?: string[]
  blocked_email_domains?: string[]
  daily_limit?: number
  max_members?: number
}

export interface ParticipationAgentPolicy {
  enabled?: boolean
  mode?: 'invite_only' | 'self_serve_approval' | 'self_serve_auto' | 'hybrid'
  invite_required?: boolean
  default_profile?: string
  default_categories?: string[]
  default_allowed_mcp_servers?: string[]
  default_tool_policy?: {
    mode?: 'inherit' | 'allowlist' | 'denylist'
    allowed_tools?: string[]
    denied_tools?: string[]
  }
  default_rate_limits?: {
    rpm?: number
    rph?: number
    tool_calls_per_minute?: number
  }
  self_serve?: {
    enabled?: boolean
    requires_human_approval?: boolean
    require_verification?: boolean
    daily_limit?: number
    allowed_agent_types?: string[]
    allowed_domains?: string[]
    blocked_domains?: string[]
  }
  limits?: {
    rpm?: number
    rph?: number
    max_concurrent_actions?: number
    tool_calls_per_minute?: number
  }
  review?: {
    auto_approve_rules?: string[]
    risk_scoring_enabled?: boolean
    escalation_behavior?: string
  }
}

export interface ParticipationPolicy {
  human?: ParticipationHumanPolicy
  agents?: ParticipationAgentPolicy
  roles?: {
    default_human_role_slug?: string
    default_invite_role_slug?: string
  }
  public?: {
    listed?: boolean
    indexable?: boolean
    access_level?: string
    allow_anonymous_interaction?: boolean
    join_mode?: 'join' | 'request_access' | 'invite_only' | 'members_only'
    agent_registration_allowed?: boolean
    agent_registration_mode?: 'invite_only' | 'self_serve_approval' | 'self_serve_auto' | 'hybrid'
    agent_self_signup_enabled?: boolean
    agent_registration_requires_approval?: boolean
  }
}

export interface ParticipationState {
  state?: 'join' | 'request_access' | 'invite_only' | 'members_only' | 'already_member'
  cta_label?: string
  requires_authentication?: boolean
  can_join_directly?: boolean
  agent_registration_allowed?: boolean
  agent_registration_mode?: 'invite_only' | 'self_serve_approval' | 'self_serve_auto' | 'hybrid'
  agent_self_signup_enabled?: boolean
  agent_registration_requires_approval?: boolean
}

export interface EcosystemAccessPolicy {
  // Discovery
  listed: boolean;
  indexable: boolean;
  featured: boolean;
  verified: boolean;
  
  // Access
  access_level: 'private' | 'unlisted' | 'read-only' | 'interactive' | 'public' | 'community' | 'template' | 'deprecated';
  access_config: {
    show_agents?: boolean;
    show_activity_metrics?: boolean;
    show_cost_metrics?: boolean;
    show_creation_date?: boolean;
    show_member_count?: boolean;
    anonymize_users?: boolean;
  };
  
  // Interaction
  interaction_policy: {
    default_chat_policy?: 'disabled' | 'members_only' | 'authenticated' | 'rate_limited' | 'open';
    default_fork_policy?: 'disabled' | 'with_attribution' | 'open';
    allow_anonymous?: boolean;
  };
  rate_limits: {
    views_per_hour?: number;
    chats_per_hour?: number;
  };
  fork_policy: 'disabled' | 'with_attribution' | 'open';
  participation_policy?: ParticipationPolicy;
  
  // Legacy/Additional fields
  attribution_required?: boolean;
  commercial_use_allowed?: boolean;
  tags?: string[];
  categories?: string[];
  metrics?: {
    view_count?: number;
    interaction_count?: number;
    fork_count?: number;
  };
}

export interface AgentAccessPolicy {
  // Discovery
  listed: boolean;
  featured: boolean;
  
  // Access
  access_level: 'inherit' | 'private' | 'unlisted' | 'read-only' | 'interactive' | 'public' | 'community';
  access_config: {
    show_capabilities?: boolean;
    show_tools?: boolean;
    show_model_details?: boolean;
    show_performance_metrics?: boolean;
  };
  
  // Interaction
  chat_policy: 'disabled' | 'members_only' | 'authenticated' | 'rate_limited' | 'open';
  chat_rate_limits: {
    per_hour?: number;
    per_day?: number;
  };
  fork_policy: 'disabled' | 'with_attribution' | 'open';
  embed_policy: 'disabled' | 'authenticated' | 'public';
  
  // Additional
  public_description?: string;
  tags?: string[];
  metrics?: {
    view_count?: number;
    chat_count?: number;
    fork_count?: number;
  };
}

export interface ConversationAccessPolicy {
  access_level: 'private' | 'participants' | 'ecosystem' | 'authenticated' | 'public';
  access_config: {
    show_participants?: boolean;
    anonymize_participants?: boolean;
    show_timestamps?: boolean;
  };
}

// ============================================================
// ECOSYSTEM ACCESS POLICY API
// ============================================================

/**
 * Get access policy for an ecosystem
 */
export async function getEcosystemAccessPolicy(
  ecosystemId: number
): Promise<EcosystemAccessPolicy> {
  const response = await api.get(`/api/privacy/ecosystems/${ecosystemId}/settings`);
  return response.data;
}

/**
 * Update access policy for an ecosystem
 */
export async function updateEcosystemAccessPolicy(
  ecosystemId: number,
  policy: Partial<EcosystemAccessPolicy>
): Promise<EcosystemAccessPolicy> {
  const response = await api.put(`/api/privacy/ecosystems/${ecosystemId}/settings`, policy);
  return response.data;
}

// ============================================================
// AGENT ACCESS POLICY API
// ============================================================

/**
 * Get access policy for an agent
 */
export async function getAgentAccessPolicy(
  agentId: number,
  ecosystemId?: number
): Promise<AgentAccessPolicy> {
  const headers: Record<string, string> = {};
  if (ecosystemId) {
    headers['X-Ecosystem-ID'] = ecosystemId.toString();
  }
  const response = await api.get(`/api/privacy/agents/${agentId}/settings`, { headers });
  return response.data;
}

/**
 * Update access policy for an agent
 */
export async function updateAgentAccessPolicy(
  agentId: number,
  policy: Partial<AgentAccessPolicy>,
  ecosystemId?: number
): Promise<AgentAccessPolicy> {
  const headers: Record<string, string> = {};
  if (ecosystemId) {
    headers['X-Ecosystem-ID'] = ecosystemId.toString();
  }
  const response = await api.put(`/api/privacy/agents/${agentId}/settings`, policy, { headers });
  return response.data;
}

// ============================================================
// QUICK ACTIONS
// ============================================================

/**
 * Make an ecosystem public (quick action)
 */
export async function makeEcosystemPublic(ecosystemId: number): Promise<void> {
  await api.post(`/api/privacy/ecosystems/${ecosystemId}/make-public`);
}

/**
 * Make an ecosystem private (quick action)
 */
export async function makeEcosystemPrivate(ecosystemId: number): Promise<void> {
  await api.post(`/api/privacy/ecosystems/${ecosystemId}/make-private`);
}

/**
 * Enable public chat for an agent (quick action)
 */
export async function enableAgentChat(agentId: number, rateLimitPerHour: number = 10): Promise<void> {
  await api.post(`/api/privacy/agents/${agentId}/enable-chat`, null, {
    params: { rate_limit_per_hour: rateLimitPerHour }
  });
}

// ============================================================
// ACCESS LEVEL DESCRIPTIONS
// ============================================================

export const ACCESS_LEVEL_DESCRIPTIONS: Record<string, string> = {
  private: 'Private - only members can access',
  unlisted: 'Unlisted - accessible via direct link only',
  'read-only': 'Read-only - public viewing, no interaction',
  interactive: 'Interactive - public with rate-limited interaction',
  public: 'Public - full public access with rate limits',
  community: 'Community - open engagement features',
  template: 'Template - optimized for cloning/forking',
  deprecated: 'Deprecated - hidden from new users',
  inherit: 'Inherit from ecosystem settings'
};

export const CHAT_POLICY_DESCRIPTIONS: Record<string, string> = {
  disabled: 'Chat disabled - no one can chat with this agent',
  members_only: 'Members only - only ecosystem members can chat',
  authenticated: 'Authenticated - any logged-in user can chat',
  rate_limited: 'Rate limited - public with hourly/daily limits',
  open: 'Open - anyone can chat without limits'
};

export const FORK_POLICY_DESCRIPTIONS: Record<string, string> = {
  disabled: 'Forking disabled',
  with_attribution: 'Forking allowed with attribution required',
  open: 'Open forking - no restrictions'
};

export const EMBED_POLICY_DESCRIPTIONS: Record<string, string> = {
  disabled: 'Embedding disabled',
  authenticated: 'Authenticated embedding - requires login',
  public: 'Public embedding - anyone can embed'
};
