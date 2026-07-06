
/**
 * Organizational Structure Types
 *
 * Type definitions for the org structure system including roles, assignments,
 * routing rules, and delegations. Designed to mirror backend Pydantic schemas.
 *
 * @module types/orgStructure
 */

// ============================================================================
// Enums
// ============================================================================

export type OrgRoleScope = 'platform' | 'ecosystem' | 'team'

export type TemporalLayer = 'strategic' | 'tactical' | 'reactive'

export type RoleCategory =
  | 'executive'
  | 'support'
  | 'creative'
  | 'technical'
  | 'social'
  | 'analytics'
  | 'operations'

export type AssignmentType = 'primary' | 'backup' | 'delegate' | 'trainee'

export type DelegationStatus =
  | 'pending'
  | 'accepted'
  | 'in_progress'
  | 'completed'
  | 'failed'
  | 'expired'
  | 'rejected'
  | 'cancelled'

export type RoutingMode =
  | 'priority'
  | 'round_robin'
  | 'least_busy'
  | 'fastest'
  | 'random'
  | 'broadcast'

export type Urgency = 'low' | 'normal' | 'high' | 'critical'

// ============================================================================
// Configuration Types
// ============================================================================

export interface AuthorityConfig {
  can_escalate_to?: string[]
  can_delegate_to?: string[]
  can_create_tasks?: boolean
  can_access_cross_ecosystem?: boolean
  max_concurrent_delegations?: number
}

export interface RoutingConfig {
  handles_inquiry_types?: string[]
  fallback_role?: string
  escalation_role?: string
  auto_route_keywords?: string[]
}

export interface MatchConfig {
  inquiry_types?: string[]
  keywords?: string[]
  source_channels?: string[]
  sentiment?: string[]
  urgency?: Urgency[]
  user_tier?: string[]
  custom_conditions?: Array<{
    field: string
    op: string
    value: any
  }>
}

export interface RoutingBehavior {
  mode?: RoutingMode
  max_queue_depth?: number
  timeout_seconds?: number
  auto_escalate_after_seconds?: number
  require_acknowledgment?: boolean
}

// ============================================================================
// Core Entity Types
// ============================================================================

/**
 * Organizational Role
 *
 * A role template that defines a position in the org structure.
 * Roles can be platform-wide or ecosystem-specific.
 */
export interface OrgRole {
  id: number
  slug: string
  display_name: string
  description?: string
  scope: OrgRoleScope
  temporal_layer: TemporalLayer
  category?: RoleCategory
  authority_config: AuthorityConfig
  routing_config: RoutingConfig
  required_jobs: string[]
  visibility: 'system' | 'ecosystem' | 'public'
  is_system: boolean
  is_active: boolean
  federated: boolean
  federation_config?: Record<string, any>
  owner_ecosystem_id?: number
  created_at: string
  updated_at: string
}

/**
 * Role Installation
 *
 * Represents a role being installed/enabled in a specific ecosystem.
 */
export interface OrgRoleInstall {
  id: number
  ecosystem_id: number
  role_id: number
  role?: OrgRole
  status: 'active' | 'disabled' | 'pending'
  config_overrides?: Record<string, any>
  priority: number
  created_at: string
  updated_at: string
}

/**
 * Role Assignment
 *
 * Binds an agent OR human user to a role within an ecosystem.
 * Supports multiple assignees per role with priority ordering.
 * Polymorphic: exactly one of agent_id or user_id will be set.
 */
export interface OrgRoleAssignment {
  id: number
  // Polymorphic assignee fields (preferred for display)
  assignee_type: 'agent' | 'user'
  assignee_name?: string
  assignee_slug?: string
  assignee_avatar_url?: string
  // Agent-specific fields (for backward compatibility)
  agent_id?: number
  agent_slug?: string
  agent_name?: string
  agent_avatar_url?: string
  // User-specific fields
  user_id?: number
  user_username?: string
  user_display_name?: string
  user_avatar_url?: string
  // Role and ecosystem
  role_install_id: number
  ecosystem_id: number
  priority: number
  assignment_type: AssignmentType
  is_active: boolean
  is_available: boolean
  available_hours?: Record<string, any>
  delegated_by_agent_id?: number
  delegation_expires_at?: string
  delegation_reason?: string
  assignments_handled: number
  avg_response_time_ms?: number
  satisfaction_score?: number
  created_at: string
  updated_at: string
  // Joined data (when expanded)
  agent?: {
    id: number
    slug: string
    name: string
    avatar_url?: string
    public_description?: string
  }
  user?: {
    id: number
    username?: string
    first_name?: string
    last_name?: string
    avatar_url?: string
  }
  role?: OrgRole
}

/**
 * Routing Rule
 *
 * Defines how inquiries are routed to roles.
 */
export interface OrgRoutingRule {
  id: number
  slug: string
  display_name: string
  description?: string
  ecosystem_id?: number
  match_config: MatchConfig
  target_role_slug: string
  fallback_role_slug?: string
  routing_behavior: RoutingBehavior
  priority: number
  is_active: boolean
  created_at: string
  updated_at: string
}

/**
 * Delegation
 *
 * A task or responsibility delegated between agents via roles.
 */
export interface OrgDelegation {
  id: number
  ecosystem_id: number
  from_agent_id: number
  to_agent_id?: number
  from_role_slug: string
  to_role_slug: string
  delegation_type: 'task' | 'conversation' | 'full_role'
  status: DelegationStatus
  task_description: string
  context?: Record<string, any>
  urgency: Urgency
  expires_at?: string
  accepted_at?: string
  completed_at?: string
  completion_notes?: string
  satisfaction_rating?: number
  created_at: string
  updated_at: string
}

// ============================================================================
// Aggregated/Display Types
// ============================================================================

/**
 * Role with its assignments - used for display
 */
export interface OrgRoleWithAssignments extends OrgRole {
  assignments: OrgRoleAssignment[]
  installed?: boolean
  install_status?: string
}

/**
 * Coverage status for a single role
 */
export interface RoleCoverageEntry {
  role_slug: string
  role_display_name: string
  temporal_layer: TemporalLayer
  scope: OrgRoleScope
  status: 'covered' | 'understaffed' | 'vacant'
  assigned_count: number
  // Primary assignee (could be agent or user)
  primary_assignee?: {
    type: 'agent' | 'user'
    id: number
    slug: string
    name: string
    avatar_url?: string
  }
  // Legacy field for backward compatibility
  primary_agent?: {
    id: number
    slug: string
    name: string
    avatar_url?: string
  }
  backup_count: number
}

export interface OrgCoverageSummary {
  total_roles: number
  filled_count: number
  covered_count: number
  understaffed_count: number
  vacant_count: number
  coverage_percentage: number
  fill_percentage: number
}

/**
 * Full coverage report for an ecosystem
 */
export interface OrgCoverageReport extends OrgCoverageSummary {
  ecosystem_id: number
  ecosystem_slug: string
  roles: RoleCoverageEntry[]
  timestamp: string
}

export interface PublicOrgStructureResponse {
  ecosystem_slug: string
  ecosystem_id: number
  roles: OrgRoleWithAssignments[]
  stats: OrgCoverageSummary
  timestamp: string
}

/**
 * Org chart node for hierarchical display
 */
export interface OrgChartNode {
  role: OrgRole
  // Assignees can be agents or users
  assignees: Array<{
    type: 'agent' | 'user'
    id: number
    slug: string
    name: string
    avatar_url?: string
    assignment_type: AssignmentType
    is_primary: boolean
  }>
  // Legacy field for backward compatibility (agents only)
  agents: Array<{
    id: number
    slug: string
    name: string
    avatar_url?: string
    assignment_type: AssignmentType
    is_primary: boolean
  }>
  children: OrgChartNode[]
  level: number
}

/**
 * Full org chart structure
 */
export interface OrgChart {
  ecosystem_id: number
  ecosystem_slug: string
  root_nodes: OrgChartNode[]
  total_roles: number
  total_agents: number
  timestamp: string
}

/**
 * Work chart entry - task-focused view
 */
export interface WorkChartEntry {
  agent_id: number
  agent_slug: string
  agent_name: string
  agent_avatar_url?: string
  roles: string[]
  active_delegations_from: number
  active_delegations_to: number
  recent_completions: number
  avg_response_time_ms?: number
}

/**
 * Full work chart
 */
export interface WorkChart {
  ecosystem_id: number
  ecosystem_slug: string
  entries: WorkChartEntry[]
  time_window: string
  timestamp: string
}

// ============================================================================
// API Request/Response Types
// ============================================================================

export interface RoutingRequest {
  inquiry_type: string
  description?: string
  urgency?: Urgency
  metadata?: Record<string, any>
  source_channel?: string
}

export interface RoutingResult {
  target_agent?: {
    id: number
    slug: string
    name: string
    avatar_url?: string
  }
  target_role: string
  target_role_display_name: string
  routing_path: string[]
  fallback_agents: Array<{
    id: number
    slug: string
    name: string
  }>
  confidence: number
  matched_rules: string[]
}

export interface DelegationCreateRequest {
  target_role: string
  task_description: string
  delegation_type?: 'task' | 'conversation' | 'full_role'
  urgency?: Urgency
  context?: Record<string, any>
  expires_in_hours?: number
}

export interface EscalationRequest {
  reason: string
  context: Record<string, any>
  severity?: Urgency
  target_level?: 'next' | 'admin' | 'human'
}

// ============================================================================
// Component Props Types
// ============================================================================

/**
 * Configuration for org structure components
 */
export interface OrgStructureConfig {
  /** Display mode - view only or with management capabilities */
  mode: 'view' | 'manage'
  /** Scope of data to show */
  scope: 'ecosystem' | 'platform' | 'all'
  /** Whether to show coverage metrics */
  showCoverage?: boolean
  /** Whether to show active delegations */
  showDelegations?: boolean
  /** Whether to show routing rules */
  showRouting?: boolean
  /** Whether to show the visual org chart */
  showOrgChart?: boolean
  /** Filter by temporal layer */
  temporalLayerFilter?: TemporalLayer[]
  /** Filter by role category */
  categoryFilter?: RoleCategory[]
  /** Maximum number of items to show (for compact displays) */
  maxItems?: number
  /** Custom empty state message */
  emptyMessage?: string
}

/**
 * Props for the main org structure display component
 */
export interface OrgStructureDisplayProps {
  /** Ecosystem slug for data fetching */
  ecosystemSlug: string
  /** Optional ecosystem ID (if already known) */
  ecosystemId?: number
  /** Component configuration */
  config?: Partial<OrgStructureConfig>
  /** Whether to show a loading state */
  loading?: boolean
  /** Error to display */
  error?: Error | string | null
  /** Callback when a role is clicked */
  onRoleClick?: (role: OrgRole) => void
  /** Callback when an agent is clicked */
  onAgentClick?: (agentSlug: string) => void
  /** Custom className */
  className?: string
}

// ============================================================================
// Utility Types
// ============================================================================

/**
 * Grouped roles by temporal layer
 */
export type RolesByTemporalLayer = {
  [K in TemporalLayer]: OrgRoleWithAssignments[]
}

/**
 * Grouped roles by category
 */
export type RolesByCategory = {
  [K in RoleCategory]?: OrgRoleWithAssignments[]
}

/**
 * Helper to check if a role has any active assignments
 */
export function hasActiveAssignments(role: OrgRoleWithAssignments): boolean {
  return role.assignments.some(a => a.is_active)
}

/**
 * Helper to get the primary agent for a role (legacy, use getPrimaryAssignee instead)
 */
export function getPrimaryAgent(role: OrgRoleWithAssignments): OrgRoleAssignment['agent'] | undefined {
  const primary = role.assignments.find(a => a.is_active && a.assignment_type === 'primary' && a.assignee_type === 'agent')
  return primary?.agent
}

/**
 * Helper to get the primary assignee (agent or user) for a role
 */
export function getPrimaryAssignee(role: OrgRoleWithAssignments): {
  type: 'agent' | 'user'
  id?: number
  slug?: string
  name?: string
  avatar_url?: string
} | undefined {
  const primary = role.assignments.find(a => a.is_active && a.assignment_type === 'primary')
  if (!primary) return undefined
  return {
    type: primary.assignee_type,
    id: primary.agent_id ?? primary.user_id,
    slug: primary.assignee_slug,
    name: primary.assignee_name,
    avatar_url: primary.assignee_avatar_url,
  }
}

/**
 * Helper to group roles by temporal layer
 */
export function groupRolesByTemporalLayer(roles: OrgRoleWithAssignments[]): RolesByTemporalLayer {
  return {
    strategic: roles.filter(r => r.temporal_layer === 'strategic'),
    tactical: roles.filter(r => r.temporal_layer === 'tactical'),
    reactive: roles.filter(r => r.temporal_layer === 'reactive'),
  }
}

/**
 * Temporal layer display info
 */
export const TEMPORAL_LAYER_INFO: Record<TemporalLayer, { label: string; description: string; color: string }> = {
  strategic: {
    label: 'Strategic',
    description: 'Long-horizon decisions, partnerships, policy',
    color: 'var(--game-warning)',
  },
  tactical: {
    label: 'Tactical',
    description: 'Medium-horizon coordination, project management',
    color: 'var(--game-primary)',
  },
  reactive: {
    label: 'Reactive',
    description: 'Immediate response, support, real-time',
    color: 'var(--game-success)',
  },
}

/**
 * Role category display info
 */
export const ROLE_CATEGORY_INFO: Record<RoleCategory, { label: string; icon: string }> = {
  executive: { label: 'Executive', icon: 'BusinessCenter' },
  support: { label: 'Support', icon: 'SupportAgent' },
  creative: { label: 'Creative', icon: 'Palette' },
  technical: { label: 'Technical', icon: 'Code' },
  social: { label: 'Social', icon: 'Groups' },
  analytics: { label: 'Analytics', icon: 'Analytics' },
  operations: { label: 'Operations', icon: 'Settings' },
}

// ============================================================================
// Team Types
// ============================================================================

export type TeamType = 'team' | 'department'

export type TeamMembershipRole = 'lead' | 'member' | 'observer'

/**
 * Team member response
 */
export interface TeamMember {
  id: number
  team_id: number
  agent_id?: number
  user_id?: number
  member_type: 'agent' | 'user'
  member_name?: string
  member_slug?: string
  membership_role: TeamMembershipRole
  is_active: boolean
  joined_at: string
}

/**
 * Team response
 */
export interface Team {
  id: number
  slug: string
  display_name: string
  description?: string
  team_type: TeamType
  ecosystem_id: number
  parent_team_id?: number
  parent_team_slug?: string
  authority_config: Record<string, any>
  settings: Record<string, any>
  is_active: boolean
  member_count: number
  created_at: string
  updated_at: string
}

/**
 * Team with members
 */
export interface TeamWithMembers extends Team {
  members: TeamMember[]
  lead?: TeamMember
}

/**
 * Team hierarchy node
 */
export interface TeamHierarchyNode {
  id: number
  slug: string
  display_name: string
  team_type: TeamType
  member_count: number
  lead_agent_slug?: string
  children: TeamHierarchyNode[]
}

/**
 * Full team hierarchy
 */
export interface TeamHierarchy {
  ecosystem_id: number
  ecosystem_slug: string
  teams: TeamHierarchyNode[]
  total_teams: number
  total_departments: number
}

/**
 * Team create request
 */
export interface TeamCreateRequest {
  slug: string
  display_name: string
  description?: string
  team_type?: TeamType
  parent_team_slug?: string
  authority_config?: Record<string, any>
  settings?: Record<string, any>
}

/**
 * Team update request
 */
export interface TeamUpdateRequest {
  display_name?: string
  description?: string
  team_type?: TeamType
  parent_team_slug?: string
  authority_config?: Record<string, any>
  settings?: Record<string, any>
  is_active?: boolean
}

/**
 * Team membership create request
 */
export interface TeamMembershipCreateRequest {
  agent_slug?: string
  user_email?: string
  membership_role?: TeamMembershipRole
}

/**
 * Team membership update request
 */
export interface TeamMembershipUpdateRequest {
  membership_role?: TeamMembershipRole
  is_active?: boolean
}

/**
 * Delegation with expanded data for display
 */
export interface OrgDelegationWithDetails extends OrgDelegation {
  from_agent?: {
    id: number
    slug: string
    name: string
    avatar_url?: string
  }
  to_agent?: {
    id: number
    slug: string
    name: string
    avatar_url?: string
  }
  from_role_display_name?: string
  to_role_display_name?: string
}

/**
 * Routing rule create request
 */
export interface RoutingRuleCreateRequest {
  slug: string
  display_name: string
  description?: string
  match_config: MatchConfig
  target_role_slug: string
  fallback_role_slug?: string
  routing_behavior?: RoutingBehavior
  priority?: number
  is_active?: boolean
}

/**
 * Routing rule update request
 */
export interface RoutingRuleUpdateRequest {
  display_name?: string
  description?: string
  match_config?: MatchConfig
  target_role_slug?: string
  fallback_role_slug?: string
  routing_behavior?: RoutingBehavior
  priority?: number
  is_active?: boolean
}
